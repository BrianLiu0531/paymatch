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


# ---- Password policy -----------------------------------------------------------------------
# Length and a blocklist rather than composition rules (NIST SP 800-63B).

PASSWORD_MIN, PASSWORD_MAX = 10, 128
COMMON_PASSWORDS = frozenset(
    """
    password password1 password123 passw0rd 1234567890 12345678910 123456789 0987654321 qwertyuiop
    qwerty123 qwerty1234 1q2w3e4r5t 1qaz2wsx3edc iloveyou123 abc1234567 abcd123456 admin12345
    administrator welcome123 letmein123 changeme123 football123 baseball123 sunshine123 princess123
    dragon1234 monkey1234 aa12345678 a123456789 zxcvbnm123 asdfghjkl1 11111111111 00000000000
    paymatch123 paymatch2026 usdc123456
    """.split()
)


def password_problem(password: str, email: str) -> str | None:
    """Why this password is not allowed, or None if it is."""
    if len(password) < PASSWORD_MIN:
        return f"密碼至少需要 {PASSWORD_MIN} 個字元"
    if len(password) > PASSWORD_MAX:
        return f"密碼不可超過 {PASSWORD_MAX} 個字元"
    lower = password.lower()
    if lower in COMMON_PASSWORDS:
        return "這個密碼太常見，請換一個"
    if len(set(password)) < 4:
        return "密碼重複的字元太多，請換一個"
    local = email.split("@")[0].lower()
    if len(local) >= 3 and local in lower:
        return "密碼不可包含 Email 的帳號名稱"
    return None
