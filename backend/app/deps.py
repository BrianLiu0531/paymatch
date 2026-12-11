import re
import secrets

from fastapi import Depends, HTTPException, Request, Response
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


# ---- CSRF: double-submit cookie ------------------------------------------------------------
# The session cookie is httpOnly. Next to it sits a readable random token; every state-changing
# /api request must echo it in X-CSRF-Token. Another site can make the browser send cookies, but
# cannot read this one, so it cannot forge the header.

CSRF_COOKIE = "pm_csrf"
CSRF_HEADER = "x-csrf-token"
CSRF_EXEMPT = frozenset({"/api/auth/login"})  # no session yet; login is throttled instead


def set_csrf_cookie(response: Response, settings) -> None:
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(32),
        max_age=settings.session_hours * 3600,
        httponly=False,  # the page must read it to send it back
        samesite="strict",
        secure=settings.cookie_secure,
        path="/",
    )
