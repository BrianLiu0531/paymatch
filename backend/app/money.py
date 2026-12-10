"""USDC amounts are integers in base units (6 decimals). Floats never touch money."""

import re
from decimal import Decimal

DECIMALS = 6
UNIT = 10**DECIMALS
MAX_INVOICE_AMOUNT = 1_000_000 * UNIT

_AMOUNT_RE = re.compile(r"^\d{1,7}(\.\d{1,6})?$")


def parse_usdc(text: str) -> int:
    """'100.5' -> 100_500_000. Rejects more than 6 decimals, signs, exponents and zero."""
    text = text.strip()
    if not _AMOUNT_RE.fullmatch(text):
        raise ValueError("金額格式錯誤：請輸入正數，最多 6 位小數")
    units = int(Decimal(text) * UNIT)  # exact: Decimal arithmetic, at most 6 decimals
    if units <= 0:
        raise ValueError("金額必須大於 0")
    if units > MAX_INVOICE_AMOUNT:
        raise ValueError("單張請款單金額上限為 1,000,000 USDC")
    return units


def format_usdc(units: int) -> str:
    """100_500_000 -> '100.50' (at least 2 decimals, trailing zeros trimmed beyond that)."""
    sign = "-" if units < 0 else ""
    whole, frac = divmod(abs(units), UNIT)
    frac_text = f"{frac:06d}".rstrip("0").ljust(2, "0")
    return f"{sign}{whole}.{frac_text}"
