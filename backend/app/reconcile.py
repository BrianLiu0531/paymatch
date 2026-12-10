"""Matching on-chain transfers to invoices. Every state change goes through here.

Rules:
- A `transfer.confirmed` is credited to the oldest open invoice (pending/partial) of the same
  merchant whose payer address sent it. Overdue invoices are expired first and never credited.
- No open invoice -> the transfer is kept as "unmatched" for the merchant to review.
- A `transfer.reverted` (reorg) undoes exactly the credit of that transfer, once.
- Idempotency is enforced by the database, not by "check then insert":
  UNIQUE(chain_events.event_id) and UNIQUE(ledger_entries.transfer_key, kind).
- Concurrency: every credit or reversal first locks the merchant row (SELECT ... FOR UPDATE), so
  changes to one merchant's invoices are serialized. Locking only the invoice is not enough on
  PostgreSQL: "LIMIT 1 FOR UPDATE" can return no row when the row it waited for stopped matching,
  instead of moving on to the next open invoice. Invoice reads after the lock use populate_existing
  so a row loaded earlier in the session is refreshed, not reused with stale amounts.
- Unknown event types are recorded and ignored, never rejected: a 4xx would make the indexer
  retry the whole batch forever and block every event behind it.
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .models import OPEN_STATUSES, ChainEvent, Invoice, InvoiceHistory, LedgerEntry, Merchant
from .money import format_usdc
from .schemas import ChainEventIn

SUPPORTED_TYPES = ("transfer.confirmed", "transfer.reverted")

MAX_TRANSFER_UNITS = 10**15  # 1e9 USDC; anything above is treated as bogus input


def transfer_key(ev: ChainEventIn) -> str:
    return f"{ev.chainId}:{ev.txHash.lower()}:{ev.logIndex}:{ev.blockHash.lower()}"


def status_for(inv: Invoice) -> str:
    if inv.paid <= 0:
        return "pending"
    if inv.paid < inv.amount:
        return "partial"
    if inv.paid == inv.amount:
        return "paid"
    return "overpaid"


def transition(
    db: Session, inv: Invoice, new: str, reason: str, now: datetime, event_id: str | None = None
) -> None:
    db.add(
        InvoiceHistory(
            invoice_id=inv.id,
            from_status=inv.status,
            to_status=new,
            reason=reason,
            event_id=event_id,
            created_at=now,
        )
    )
    inv.status = new


def lock_merchant(db: Session, merchant_id: int) -> None:
    db.execute(select(Merchant.id).where(Merchant.id == merchant_id).with_for_update())


def expire_overdue(db: Session, merchant_id: int, now: datetime) -> None:
    overdue = db.scalars(
        select(Invoice)
        .where(
            Invoice.merchant_id == merchant_id,
            Invoice.status.in_(OPEN_STATUSES),
            Invoice.due_at <= now,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for inv in overdue:
        transition(db, inv, "expired", "超過付款期限仍未付清", now)


def process_event(db: Session, ev: ChainEventIn, chain_id: int, now: datetime) -> dict:
    key = transfer_key(ev)
    row = ChainEvent(
        event_id=ev.eventId,
        type=ev.type,
        transfer_key=key,
        tx_hash=ev.txHash.lower(),
        block_number=ev.blockNumber,
        from_address=ev.from_,
        to_address=ev.to,
        value=ev.value,
        outcome="received",
        received_at=now,
    )
    try:
        with db.begin_nested():
            db.add(row)
    except IntegrityError:
        return {"eventId": ev.eventId, "outcome": "duplicate", "message": "此事件已處理過，不重複入帳"}

    if ev.type not in SUPPORTED_TYPES:
        _finish(row, "ignored", f"不支援的事件類型 {ev.type}")
    elif ev.chainId != chain_id:
        _finish(row, "ignored", f"不支援的鏈 ID {ev.chainId}")
    elif ev.type == "transfer.confirmed":
        _credit(db, row, ev, key, now)
    else:
        _revert(db, row, key, now)
    db.flush()

    result = {"eventId": ev.eventId, "outcome": row.outcome, "message": row.note}
    if row.invoice_id:
        result["invoiceId"] = row.invoice_id
    return result


def _finish(row: ChainEvent, outcome: str, note: str, invoice_id: str | None = None) -> None:
    row.outcome, row.note, row.invoice_id = outcome, note[:200], invoice_id


def _credit(db: Session, row: ChainEvent, ev: ChainEventIn, key: str, now: datetime) -> None:
    value = int(ev.value)
    if value <= 0 or value > MAX_TRANSFER_UNITS:
        return _finish(row, "ignored", "金額為零或超出合理範圍，不入帳")

    merchant = db.scalar(select(Merchant).where(Merchant.receive_address == row.to_address))
    if merchant is None:
        return _finish(row, "ignored", "收款地址不屬於任何商家")

    lock_merchant(db, merchant.id)
    expire_overdue(db, merchant.id, now)
    inv = db.scalars(
        select(Invoice)
        .where(
            Invoice.merchant_id == merchant.id,
            Invoice.payer_address == row.from_address,
            Invoice.status.in_(OPEN_STATUSES),
        )
        .order_by(Invoice.created_at, Invoice.id)
        .limit(1)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if inv is None:
        return _finish(row, "unmatched", "此付款地址沒有未結請款單（可能已付清、已逾期或尚未建立）")

    note = f"入帳 {format_usdc(value)} USDC"
    if not apply_credit(db, inv, key, value, ev.eventId, note, now):
        return _finish(row, "ignored", "此筆鏈上轉帳已入帳過")
    _finish(row, "credited", note, inv.id)


def apply_credit(
    db: Session, inv: Invoice, key: str, value: int, event_id: str, note: str, now: datetime
) -> bool:
    """Credit one transfer to a locked invoice. False if this transfer was already credited."""
    try:
        with db.begin_nested():
            db.add(
                LedgerEntry(
                    invoice_id=inv.id,
                    transfer_key=key,
                    kind="credit",
                    amount=value,
                    event_id=event_id,
                    created_at=now,
                )
            )
    except IntegrityError:
        return False
    inv.paid += value
    new = status_for(inv)
    if new in OPEN_STATUSES and inv.due_at <= now:
        new = "expired"  # a late, manually assigned payment that still falls short stays expired
    transition(db, inv, new, note, now, event_id)
    return True


class AssignError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def assign_unmatched(db: Session, merchant: Merchant, event_row_id: int, invoice_id: str, now: datetime) -> Invoice:
    """Merchant decides which invoice an unmatched transfer pays (e.g. a late payment, a new wallet)."""
    lock_merchant(db, merchant.id)
    row = db.scalars(
        select(ChainEvent).where(ChainEvent.id == event_row_id).execution_options(populate_existing=True)
    ).first()
    if row is None or row.to_address != merchant.receive_address or row.type != "transfer.confirmed":
        raise AssignError(404, "找不到這筆款項")
    if row.outcome != "unmatched":
        raise AssignError(409, "這筆款項已處理過（已入帳或已被回滾）")

    inv = db.scalars(
        select(Invoice).where(Invoice.id == invoice_id).with_for_update().execution_options(populate_existing=True)
    ).first()
    if inv is None or inv.merchant_id != merchant.id:
        raise AssignError(404, "找不到這張請款單")
    if inv.status not in (*OPEN_STATUSES, "expired"):
        raise AssignError(409, "只能指派到待付款、部分付款或逾期的請款單")

    value = int(row.value)
    note = f"手動指派：入帳 {format_usdc(value)} USDC"
    if not apply_credit(db, inv, row.transfer_key, value, row.event_id, note, now):
        raise AssignError(409, "此筆鏈上轉帳已入帳過")
    _finish(row, "credited", note, inv.id)
    return inv


def _revert(db: Session, row: ChainEvent, key: str, now: datetime) -> None:
    credit = db.scalar(
        select(LedgerEntry).where(LedgerEntry.transfer_key == key, LedgerEntry.kind == "credit")
    )
    if credit is None:
        original = db.scalar(
            select(ChainEvent).where(
                ChainEvent.transfer_key == key, ChainEvent.type == "transfer.confirmed"
            )
        )
        if original is not None and original.outcome == "unmatched":
            # Lock like a credit would, so a concurrent manual assignment cannot slip in between.
            owner = db.scalar(select(Merchant.id).where(Merchant.receive_address == original.to_address))
            if owner is not None:
                lock_merchant(db, owner)
            db.refresh(original)
            if original.outcome == "unmatched":
                # The transfer no longer exists on chain: take it off the unmatched list for good.
                _finish(original, "reverted", "已被 reorg 回滾，無需處理")
                return _finish(row, "reverted", "原轉帳未入帳任何請款單，已自未對應款項移除")
            credit = db.scalar(
                select(LedgerEntry).where(LedgerEntry.transfer_key == key, LedgerEntry.kind == "credit")
            )
        if credit is None:
            return _finish(row, "reverted", "原轉帳未入帳任何請款單，僅記錄回滾")

    lock_merchant(db, db.scalar(select(Invoice.merchant_id).where(Invoice.id == credit.invoice_id)))
    try:
        with db.begin_nested():
            db.add(
                LedgerEntry(
                    invoice_id=credit.invoice_id,
                    transfer_key=key,
                    kind="reversal",
                    amount=-credit.amount,
                    event_id=row.event_id,
                    created_at=now,
                )
            )
    except IntegrityError:
        return _finish(row, "ignored", "此筆轉帳已回滾過")

    inv = db.scalars(
        select(Invoice)
        .where(Invoice.id == credit.invoice_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()
    inv.paid -= credit.amount
    new = status_for(inv)
    if new in OPEN_STATUSES and inv.due_at <= now:
        new = "expired"
    note = f"reorg 回滾 {format_usdc(credit.amount)} USDC"
    transition(db, inv, new, note, now, row.event_id)
    _finish(row, "reverted", note, inv.id)
