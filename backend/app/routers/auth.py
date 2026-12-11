from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..audit import client_ip, record
from ..db import get_db
from ..deps import CSRF_COOKIE, SESSION_COOKIE, current_merchant, set_csrf_cookie
from ..models import AuditLog, AuthSession, Merchant
from ..schemas import LoginIn, PasswordChangeIn
from ..security import (
    DUMMY_PASSWORD_HASH,
    hash_password,
    new_session_token,
    password_problem,
    token_hash,
    verify_password,
)
from ..serializers import merchant_out
from ..timeutil import iso, utcnow

router = APIRouter(prefix="/api/auth", tags=["登入"])

TOO_MANY = {"code": "too_many_attempts", "message": "登入失敗次數過多，請 15 分鐘後再試"}


def _security_notice(db: Session, merchant_id: int) -> dict | None:
    """Failed logins and lockouts on this account since its previous successful login."""
    since = db.scalar(
        select(func.max(AuditLog.created_at)).where(
            AuditLog.merchant_id == merchant_id, AuditLog.action == "login.success"
        )
    )
    query = select(AuditLog).where(
        AuditLog.merchant_id == merchant_id, AuditLog.action.in_(("login.failed", "login.locked"))
    )
    if since is not None:
        query = query.where(AuditLog.created_at > since)
    rows = db.scalars(query.order_by(AuditLog.id)).all()
    failed = [r for r in rows if r.action == "login.failed"]
    if not failed:
        return None
    return {
        "failedAttempts": len(failed),
        "locked": any(r.action == "login.locked" for r in rows),
        "lastFailedAt": iso(failed[-1].created_at),
        "lastFailedIp": failed[-1].ip,
    }


@router.post("/login", summary="以 Email 與密碼登入，取得 httpOnly session cookie")
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    settings = request.app.state.settings
    limiter, ip_limiter = request.app.state.login_limiter, request.app.state.ip_limiter
    email = data.email.strip().lower()
    ip = client_ip(request)
    key = f"{email}|{ip}"
    if limiter.blocked(key) or ip_limiter.blocked(ip):
        raise HTTPException(status_code=429, detail=TOO_MANY)

    merchant = db.scalar(select(Merchant).where(Merchant.email == email))
    # Verify against a dummy hash when the email is unknown so timing does not reveal accounts.
    ok = verify_password(data.password, merchant.password_hash if merchant else DUMMY_PASSWORD_HASH)
    if merchant is None or not ok:
        limiter.fail(key)
        ip_limiter.fail(ip)
        if merchant is None:
            # The attempted address is not stored: it may be someone's real email.
            record(db, "login.failed", ip=ip, detail="不存在的帳號", commit=True)
        else:
            record(db, "login.failed", merchant_id=merchant.id, ip=ip, detail="密碼錯誤")
            if limiter.blocked(key):
                record(db, "login.locked", merchant_id=merchant.id, ip=ip, detail="連續失敗 5 次，暫停 15 分鐘")
            db.commit()
        raise HTTPException(status_code=401, detail={"code": "bad_credentials", "message": "Email 或密碼錯誤"})
    limiter.reset(key)

    notice = _security_notice(db, merchant.id)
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
    record(db, "login.success", merchant_id=merchant.id, ip=ip)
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
    set_csrf_cookie(response, settings)
    return {**merchant_out(merchant), "securityNotice": notice}


@router.post("/logout", summary="登出並撤銷 session", status_code=204)
def logout(request: Request, db: Session = Depends(get_db)):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        session = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash(token)))
        if session is not None:
            record(db, "logout", merchant_id=session.merchant_id, ip=client_ip(request))
            db.delete(session)
        db.commit()
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")
    return response


@router.get("/me", summary="目前登入的商家")
def me(request: Request, response: Response, merchant: Merchant = Depends(current_merchant)):
    if not request.cookies.get(CSRF_COOKIE):  # e.g. a session from before the CSRF cookie existed
        set_csrf_cookie(response, request.app.state.settings)
    return merchant_out(merchant)


@router.post("/password", summary="變更密碼（成功後登出其他裝置）", status_code=204)
def change_password(
    data: PasswordChangeIn,
    request: Request,
    merchant: Merchant = Depends(current_merchant),
    db: Session = Depends(get_db),
):
    limiter = request.app.state.login_limiter
    ip = client_ip(request)
    key = f"pw|{merchant.id}"
    if limiter.blocked(key):
        raise HTTPException(status_code=429, detail=TOO_MANY)
    if not verify_password(data.currentPassword, merchant.password_hash):
        limiter.fail(key)
        record(db, "password.failed", merchant_id=merchant.id, ip=ip, detail="目前密碼錯誤", commit=True)
        raise HTTPException(
            status_code=400,
            detail={"code": "validation_error", "message": "輸入資料有誤", "fields": {"currentPassword": "目前密碼錯誤"}},
        )
    problem = password_problem(data.newPassword, merchant.email)
    if problem is None and data.newPassword == data.currentPassword:
        problem = "新密碼不可與目前密碼相同"
    if problem:
        raise HTTPException(
            status_code=400,
            detail={"code": "validation_error", "message": "輸入資料有誤", "fields": {"newPassword": problem}},
        )

    limiter.reset(key)
    merchant.password_hash = hash_password(data.newPassword)
    current = token_hash(request.cookies.get(SESSION_COOKIE, ""))
    revoked = db.execute(
        delete(AuthSession).where(AuthSession.merchant_id == merchant.id, AuthSession.token_hash != current)
    ).rowcount
    record(db, "password.changed", merchant_id=merchant.id, ip=ip, detail=f"已登出其他 {revoked} 個裝置")
    db.commit()
    return Response(status_code=204)
