import hmac
import logging
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import Settings, load_settings
from .db import Base, make_engine
from .deps import CSRF_COOKIE, CSRF_EXEMPT, CSRF_HEADER
from .routers import audit, auth, invoices, simulator, webhooks
from .security import LoginLimiter
from .seed import seed_demo

log = logging.getLogger("paymatch")

DESCRIPTION = """
USDC 收款入帳與對帳 API。鏈上轉帳事件（來自 base-usdc-indexer 的簽章 webhook）會自動對應到請款單，
只入帳一次，reorg 時回滾。錯誤一律回傳 `{"error": {"code", "message"}}`，不含 SQL 或堆疊資訊。
"""


def _error_body(detail) -> dict:
    if isinstance(detail, dict) and "code" in detail:
        return {"error": detail}
    if detail == "There was an error parsing the body":  # FastAPI's message for invalid JSON
        return {"error": {"code": "invalid_json", "message": "請求內容不是有效的 JSON，請確認使用 UTF-8 編碼"}}
    return {"error": {"code": "http_error", "message": str(detail)}}


def _message(err: dict) -> str:
    """Chinese messages for pydantic's built-in checks; our own validators already raise Chinese."""
    ctx = err.get("ctx") or {}
    match err.get("type"):
        case "value_error":
            return str(err.get("msg", "")).removeprefix("Value error, ")
        case "missing":
            return "必填"
        case "extra_forbidden":
            return "不允許的欄位"
        case "less_than_equal":
            return f"不可大於 {ctx.get('le')}"
        case "greater_than_equal":
            return f"不可小於 {ctx.get('ge')}"
        case "string_too_long":
            return f"長度不可超過 {ctx.get('max_length')} 字"
        case "string_too_short":
            return "不可為空"
        case "int_parsing" | "int_type" | "int_from_float":
            return "需為整數"
        case "string_type":
            return "需為字串"
        case "literal_error" | "enum":
            return "不是允許的值"
        case "model_attributes_type" | "dict_type" | "json_invalid":
            return "請求內容需為 JSON 物件"
        case _:
            return "格式錯誤"


def _field_errors(exc: RequestValidationError) -> dict[str, str]:
    fields: dict[str, str] = {}
    for err in exc.errors():
        loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
        fields.setdefault(".".join(loc) or "body", _message(err))
    return fields


def create_app(settings: Settings | None = None) -> FastAPI:
    if settings is None:
        load_dotenv()
        settings = load_settings()

    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)  # MVP: no migrations yet (see README limitations)
    Session = sessionmaker(engine, expire_on_commit=False)
    if settings.seed_demo:
        with Session() as db:
            seed_demo(db)

    docs = settings.enable_docs
    app = FastAPI(
        title="PayMatch API",
        description=DESCRIPTION,
        version="0.1.0",
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.state.settings = settings
    app.state.sessionmaker = Session
    app.state.login_limiter = LoginLimiter(limit=5)  # per account and IP
    app.state.ip_limiter = LoginLimiter(limit=20)  # per IP, across accounts

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_request: Request, exc: StarletteHTTPException):
        return JSONResponse(_error_body(exc.detail), status_code=exc.status_code)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_request: Request, exc: RequestValidationError):
        if any(err.get("type") == "json_invalid" for err in exc.errors()):
            return JSONResponse(_error_body("There was an error parsing the body"), status_code=400)
        body = {"code": "validation_error", "message": "輸入資料有誤", "fields": _field_errors(exc)}
        return JSONResponse({"error": body}, status_code=400)

    @app.exception_handler(Exception)
    async def _unexpected(_request: Request, exc: Exception):
        log.exception("unhandled error", exc_info=exc)
        return JSONResponse(
            {"error": {"code": "internal_error", "message": "伺服器發生錯誤"}}, status_code=500
        )

    @app.middleware("http")
    async def _csrf(request: Request, call_next):
        path = request.url.path
        if request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith("/api/") and path not in CSRF_EXEMPT:
            cookie = request.cookies.get(CSRF_COOKIE, "")
            header = request.headers.get(CSRF_HEADER, "")
            if not cookie or not hmac.compare_digest(cookie.encode(), header.encode()):
                return JSONResponse(
                    {"error": {"code": "csrf_failed", "message": "請求來源驗證失敗，請重新整理頁面後再試"}},
                    status_code=403,
                )
        return await call_next(request)

    # Registered after _csrf, so it wraps it: a CSRF rejection still gets the security headers.
    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
            # Swagger UI loads from a CDN, so the strict policy applies to the app pages only.
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
            )
        return response

    app.include_router(auth.router)
    app.include_router(invoices.router)
    app.include_router(audit.router)
    app.include_router(webhooks.router)
    if settings.enable_simulator:
        app.include_router(simulator.router)

    @app.get("/api/config", tags=["系統"], summary="前端需要的公開設定")
    def public_config():
        return {"simulatorEnabled": settings.enable_simulator, "chainId": settings.chain_id}

    @app.get("/api/health", tags=["系統"])
    def health():
        return {"ok": True}

    if settings.frontend_dist and Path(settings.frontend_dist, "index.html").is_file():
        dist = Path(settings.frontend_dist).resolve()

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith(("api/", "webhooks/")):
                raise HTTPException(status_code=404, detail={"code": "not_found", "message": "找不到資源"})
            candidate = (dist / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(dist):
                return FileResponse(candidate)
            return FileResponse(dist / "index.html")

    return app
