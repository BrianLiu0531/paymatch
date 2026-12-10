import os
from dataclasses import dataclass


def _bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    database_url: str
    webhook_secret: str
    enable_simulator: bool = False
    seed_demo: bool = False
    enable_docs: bool = True
    cookie_secure: bool = False
    chain_id: int = 84532  # Base Sepolia
    webhook_tolerance_seconds: int = 300
    session_hours: int = 12
    frontend_dist: str | None = None


def load_settings() -> Settings:
    secret = os.environ.get("WEBHOOK_SECRET", "")
    if len(secret) < 32:
        # Refuse to start with a missing or guessable secret instead of running with a default.
        raise RuntimeError("WEBHOOK_SECRET must be set to at least 32 characters (see .env.example)")
    return Settings(
        database_url=os.environ.get("DATABASE_URL", "sqlite:///./paymatch.db"),
        webhook_secret=secret,
        enable_simulator=_bool("ENABLE_SIMULATOR"),
        seed_demo=_bool("SEED_DEMO"),
        enable_docs=_bool("ENABLE_DOCS", True),
        cookie_secure=_bool("COOKIE_SECURE"),
        chain_id=int(os.environ.get("CHAIN_ID", "84532")),
        frontend_dist=os.environ.get("FRONTEND_DIST") or None,
    )
