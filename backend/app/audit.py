import json
import logging

from fastapi import Request
from sqlalchemy.orm import Session

from .models import AuditLog
from .timeutil import iso, utcnow

log = logging.getLogger("paymatch.audit")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "-"


def record(
    db: Session,
    action: str,
    *,
    merchant_id: int | None = None,
    ip: str = "-",
    detail: str = "",
    commit: bool = False,
) -> None:
    """Add an audit row and emit it as one JSON line. `commit=True` for failures that are about to
    raise: the request's own transaction is not committed then, but the attempt must still be kept."""
    now = utcnow()
    db.add(AuditLog(merchant_id=merchant_id, action=action, ip=ip[:64], detail=detail[:200], created_at=now))
    log.info(
        json.dumps(
            {"at": iso(now), "action": action, "merchantId": merchant_id, "ip": ip, "detail": detail},
            ensure_ascii=False,
        )
    )
    if commit:
        db.commit()
