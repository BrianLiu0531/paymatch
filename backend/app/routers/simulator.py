"""Development-only simulator. Mounted only when ENABLE_SIMULATOR=true.

It builds indexer-shaped events and pushes them through the same `ingest` path as the real
webhook. The signing secret stays on the server: the browser only names a scenario.
"""

import json
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_merchant, owned_invoice
from ..models import ChainEvent, Invoice, LedgerEntry, Merchant
from ..money import UNIT
from ..schemas import SimulateIn
from ..security import sign
from ..serializers import invoice_out
from .webhooks import ingest

router = APIRouter(prefix="/api/dev", tags=["模擬器（僅開發模式）"])


def _hex(nbytes: int) -> str:
    return "0x" + secrets.token_hex(nbytes)


def _new_transfer(chain_id: int, sender: str, receiver: str, units: int) -> dict:
    tx, block_hash, log_index = _hex(32), _hex(32), 0
    return {
        "eventId": f"transfer.confirmed:{chain_id}:{tx}:{log_index}:{block_hash}",
        "type": "transfer.confirmed",
        "chainId": chain_id,
        "txHash": tx,
        "logIndex": log_index,
        "blockNumber": 20_000_000 + secrets.randbelow(1_000_000),
        "blockHash": block_hash,
        "from": sender,
        "to": receiver,
        "value": str(units),
    }


def _from_stored(row: ChainEvent, event_type: str) -> dict:
    chain_id, tx, log_index, block_hash = row.transfer_key.split(":")
    return {
        "eventId": f"{event_type}:{chain_id}:{tx}:{log_index}:{block_hash}",
        "type": event_type,
        "chainId": int(chain_id),
        "txHash": tx,
        "logIndex": int(log_index),
        "blockNumber": row.block_number,
        "blockHash": block_hash,
        "from": row.from_address,
        "to": row.to_address,
        "value": row.value,
    }


def _last_credited(db: Session, inv: Invoice, unreverted_only: bool) -> ChainEvent | None:
    rows = db.scalars(
        select(ChainEvent)
        .where(ChainEvent.invoice_id == inv.id, ChainEvent.outcome == "credited")
        .order_by(ChainEvent.id.desc())
    ).all()
    for row in rows:
        if not unreverted_only:
            return row
        reversed_already = db.scalar(
            select(LedgerEntry.id).where(
                LedgerEntry.transfer_key == row.transfer_key, LedgerEntry.kind == "reversal"
            )
        )
        if reversed_already is None:
            return row
    return None


def _conflict(message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": "nothing_to_do", "message": message})


@router.post("/simulate", summary="以伺服器端簽章送出一個模擬的鏈上事件")
def simulate(
    data: SimulateIn,
    request: Request,
    merchant: Merchant = Depends(current_merchant),
    db: Session = Depends(get_db),
):
    settings = request.app.state.settings
    inv = owned_invoice(db, merchant, data.invoiceId)
    remaining = max(0, inv.amount - inv.paid)
    secret = settings.webhook_secret.encode()
    timestamp = int(time.time())
    scenario = data.scenario

    if scenario == "pay_full":
        event = _new_transfer(settings.chain_id, inv.payer_address, merchant.receive_address, remaining or UNIT)
    elif scenario == "pay_partial":
        event = _new_transfer(
            settings.chain_id, inv.payer_address, merchant.receive_address, max(1, (remaining or UNIT) // 2)
        )
    elif scenario == "overpay":
        event = _new_transfer(settings.chain_id, inv.payer_address, merchant.receive_address, remaining + 5 * UNIT)
    elif scenario == "unknown_payer":
        event = _new_transfer(settings.chain_id, _hex(20), merchant.receive_address, 10 * UNIT)
    elif scenario == "forged":
        event = _new_transfer(settings.chain_id, inv.payer_address, merchant.receive_address, remaining or UNIT)
        secret = secrets.token_bytes(32)  # an attacker without the real secret
    elif scenario == "stale":
        event = _new_transfer(settings.chain_id, inv.payer_address, merchant.receive_address, remaining or UNIT)
        timestamp -= 10 * 60  # a captured request replayed ten minutes later
    elif scenario == "replay":
        last = _last_credited(db, inv, unreverted_only=False)
        if last is None:
            raise _conflict("這張請款單還沒有已入帳的事件可以重送")
        event = _from_stored(last, "transfer.confirmed")
    else:  # reorg
        last = _last_credited(db, inv, unreverted_only=True)
        if last is None:
            raise _conflict("這張請款單沒有可回滾的入帳")
        event = _from_stored(last, "transfer.reverted")

    body = json.dumps({"events": [event]}, separators=(",", ":")).encode()
    signature = sign(secret, str(timestamp), body)
    status, payload = ingest(db, settings, body, str(timestamp), signature, "simulator")

    db.expire_all()
    inv = owned_invoice(db, merchant, data.invoiceId)
    return {
        "scenario": scenario,
        "sent": {
            "headers": {
                "X-Indexer-Timestamp": str(timestamp),
                "X-Indexer-Signature": signature[:23] + "…",
            },
            "event": event,
        },
        "response": {"status": status, "body": payload},
        "invoice": invoice_out(inv),
    }
