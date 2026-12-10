import hashlib
import hmac
import secrets
import threading
import time
from collections import deque

# ---- Passwords: scrypt from the standard library -------------------------------------------

_SCRYPT = {"n": 2**14, "r": 8, "p": 1, "dklen": 32}


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT)
    return f"scrypt${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored.split("$")
    except ValueError:
        return False
    if scheme != "scrypt":
        return False
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), **_SCRYPT)
    return hmac.compare_digest(digest.hex(), digest_hex)


# A real hash to compare against when the email is unknown, so both paths cost the same.
DUMMY_PASSWORD_HASH = hash_password(secrets.token_hex(16))


# ---- Session tokens: random, only the SHA-256 is stored ------------------------------------


def new_session_token() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    return token, token_hash(token)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---- Login throttling ----------------------------------------------------------------------


class LoginLimiter:
    """At most `limit` failed logins per key in `window` seconds. In-memory: one process only."""

    def __init__(self, limit: int = 5, window: float = 15 * 60):
        self.limit, self.window = limit, window
        self._fails: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        fails = self._fails.setdefault(key, deque())
        while fails and now - fails[0] > self.window:
            fails.popleft()
        return fails

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key, time.monotonic())) >= self.limit

    def fail(self, key: str) -> None:
        with self._lock:
            self._recent(key, time.monotonic()).append(time.monotonic())

    def reset(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)


# ---- Webhook signatures: same scheme as base-usdc-indexer ----------------------------------
#   X-Indexer-Timestamp: unix seconds
#   X-Indexer-Signature: sha256=hex(HMAC-SHA256(secret, timestamp + "." + body))


class SignatureError(Exception):
    def __init__(self, reason: str, message: str):
        super().__init__(reason)
        self.reason, self.message = reason, message


def sign(secret: bytes, timestamp: str, body: bytes) -> str:
    mac = hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def verify_signature(
    secret: bytes, timestamp: str | None, signature: str | None, body: bytes, now: float, tolerance: int
) -> None:
    if not timestamp or not signature:
        raise SignatureError("missing", "缺少簽章標頭")
    if not timestamp.isdigit() or len(timestamp) > 12:
        raise SignatureError("bad_timestamp", "時間戳記格式錯誤")
    if abs(now - int(timestamp)) > tolerance:
        raise SignatureError("stale", "時間戳記超出允許範圍，視為重放攻擊而拒絕")
    expected = sign(secret, timestamp, body)
    if not hmac.compare_digest(expected.encode(), signature.encode()):
        raise SignatureError("mismatch", "簽章不符，事件來源無法驗證")
