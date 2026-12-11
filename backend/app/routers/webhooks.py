import logging
import time

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..audit import record
from ..config import Settings
from ..db import get_db
from ..reconcile import process_event
from ..schemas import WebhookBatch
from ..security import SignatureError, verify_signature
from ..timeutil import utcnow

log = logging.getLogger("paymatch.webhook")
router = APIRouter(tags=["鏈上事件 Webhook"])

MAX_BODY_BYTES = 256 * 1024


def _error(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def ingest(
    db: Session,
    settings: Settings,
    body: bytes,
    timestamp: str | None,
    signature: str | None,
    ip: str = "-",
) -> tuple[int, dict]:
    """Verify, parse and apply one webhook batch. Shared by the endpoint and the simulator,
    so the simulator exercises exactly the same checks a real indexer delivery goes through."""
    try:
        verify_signature(
            settings.webhook_secret.encode(),
            timestamp,
            signature,
            body,
            now=time.time(),
            tolerance=settings.webhook_tolerance_seconds,
        )
    except SignatureError as e:
        log.warning("webhook rejected: %s", e.reason)  # never log the body or the secret
        record(db, "webhook.rejected", ip=ip, detail=e.reason, commit=True)
        return 401, _error("invalid_signature", e.message)

    try:
        batch = WebhookBatch.model_validate_json(body)
    except ValidationError:
        return 400, _error("invalid_payload", "事件格式錯誤")

    now = utcnow()
    try:
        results = [process_event(db, ev, settings.chain_id, now) for ev in batch.events]
        db.commit()
    except Exception:
        db.rollback()
        log.exception("webhook batch failed")
        # The indexer retries a non-2xx batch; already-applied events are deduplicated by event_id.
        return 500, _error("internal_error", "處理事件時發生錯誤，請稍後重送")
    return 200, {"results": results}


@router.post(
    "/webhooks/indexer",
    summary="接收 base-usdc-indexer 的 transfer.confirmed / transfer.reverted 事件",
    description="標頭：X-Indexer-Timestamp（Unix 秒）、X-Indexer-Signature（sha256=HMAC-SHA256(secret, timestamp + '.' + body)）。"
    "同一 eventId 重送只會處理一次。",
)
async def indexer_webhook(request: Request, db: Session = Depends(get_db)):
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > MAX_BODY_BYTES:
        return JSONResponse(_error("payload_too_large", "事件內容過大"), status_code=413)
    body = bytearray()
    async for chunk in request.stream():  # stop early: no Content-Length does not mean unlimited
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            return JSONResponse(_error("payload_too_large", "事件內容過大"), status_code=413)
    body = bytes(body)

    status, payload = await run_in_threadpool(
        ingest,
        db,
        request.app.state.settings,
        body,
        request.headers.get("x-indexer-timestamp"),
        request.headers.get("x-indexer-signature"),
        request.client.host if request.client else "-",
    )
    return JSONResponse(payload, status_code=status)
