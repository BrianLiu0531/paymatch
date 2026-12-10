import re

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuthSession, Invoice, Merchant
from .security import token_hash
from .timeutil import utcnow

SESSION_COOKIE = "pm_session"
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def current_merchant(request: Request, db: Session = Depends(get_db)) -> Merchant:
    token = request.cookies.get(SESSION_COOKIE)
    if token and len(token) <= 100:
        session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash(token)))
        if session is not None and session.expires_at > utcnow():
            merchant = db.get(Merchant, session.merchant_id)
            if merchant is not None:
                return merchant
    raise HTTPException(status_code=401, detail={"code": "unauthenticated", "message": "請先登入"})


def owned_invoice(db: Session, merchant: Merchant, invoice_id: str) -> Invoice:
    """Another merchant's invoice and a missing one answer the same 404: no existence leak."""
    inv = db.get(Invoice, invoice_id) if _UUID_RE.fullmatch(invoice_id) else None
    if inv is None or inv.merchant_id != merchant.id:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "找不到這張請款單"})
    return inv
