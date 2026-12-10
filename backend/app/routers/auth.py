from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import SESSION_COOKIE, current_merchant
from ..models import AuthSession, Merchant
from ..schemas import LoginIn
from ..security import DUMMY_PASSWORD_HASH, new_session_token, token_hash, verify_password
from ..serializers import merchant_out
from ..timeutil import utcnow

router = APIRouter(prefix="/api/auth", tags=["登入"])


@router.post("/login", summary="以 Email 與密碼登入，取得 httpOnly session cookie")
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = request.app.state.settings
    limiter, ip_limiter = request.app.state.login_limiter, request.app.state.ip_limiter
    email = data.email.strip().lower()
    ip = request.client.host if request.client else "-"
    key = f"{email}|{ip}"
    if limiter.blocked(key) or ip_limiter.blocked(ip):
        raise HTTPException(
            status_code=429, detail={"code": "too_many_attempts", "message": "登入失敗次數過多，請 15 分鐘後再試"}
        )

    merchant = db.scalar(select(Merchant).where(Merchant.email == email))
    # Verify against a dummy hash when the email is unknown so timing does not reveal accounts.
    ok = verify_password(data.password, merchant.password_hash if merchant else DUMMY_PASSWORD_HASH)
    if merchant is None or not ok:
        limiter.fail(key)
        ip_limiter.fail(ip)
        raise HTTPException(status_code=401, detail={"code": "bad_credentials", "message": "Email 或密碼錯誤"})
    limiter.reset(key)

    now = utcnow()
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    token, hashed = new_session_token()
    db.add(
        AuthSession(
            token_hash=hashed,
            merchant_id=merchant.id,
            expires_at=now + timedelta(hours=settings.session_hours),
        )
    )
    db.commit()
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_hours * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return merchant_out(merchant)


@router.post("/logout", summary="登出並撤銷 session", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(token)))
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@router.get("/me", summary="目前登入的商家")
def me(merchant: Merchant = Depends(current_merchant)):
    return merchant_out(merchant)
