from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_merchant
from ..models import AuditLog, Merchant
from ..timeutil import iso

router = APIRouter(prefix="/api", tags=["安全紀錄"])


@router.get("/audit", summary="自己帳號的安全紀錄（最近 100 筆）")
def my_audit_log(merchant: Merchant = Depends(current_merchant), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(AuditLog)
        .where(AuditLog.merchant_id == merchant.id)
        .order_by(AuditLog.id.desc())
        .limit(100)
    ).all()
    return {
        "entries": [
            {"id": r.id, "action": r.action, "ip": r.ip, "detail": r.detail, "at": iso(r.created_at)} for r in rows
        ]
    }
