import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .money import parse_usdc

ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
HASH_PATTERN = r"^0x[0-9a-fA-F]{64}$"
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")


def normalize_address(value: str) -> str:
    value = value.strip()
    if not ADDRESS_RE.fullmatch(value):
        raise ValueError("錢包地址格式錯誤：需為 0x 開頭的 40 位十六進位字元")
    return value.lower()


# ---- Webhook: the exact shape base-usdc-indexer sends -------------------------------------


class ChainEventIn(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="ignore")

    eventId: str = Field(min_length=1, max_length=300)
    type: str = Field(min_length=1, max_length=32)  # unknown types are ignored, not rejected
    chainId: int = Field(ge=1)
    txHash: str = Field(pattern=HASH_PATTERN)
    logIndex: int = Field(ge=0, le=1_000_000)
    blockNumber: int = Field(ge=0)
    blockHash: str = Field(pattern=HASH_PATTERN)
    from_: str = Field(alias="from")
    to: str
    value: str = Field(pattern=r"^\d{1,78}$")  # uint256 as a decimal string

    _addresses = field_validator("from_", "to")(normalize_address)


class WebhookBatch(BaseModel):
    events: list[ChainEventIn] = Field(min_length=1, max_length=100)


# ---- Merchant API --------------------------------------------------------------------------


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class InvoiceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payerAddress: str
    amount: str = Field(max_length=20)
    dueInDays: int = Field(ge=1, le=90)
    memo: str = Field(default="", max_length=200)

    _payer = field_validator("payerAddress")(normalize_address)

    @field_validator("amount")
    @classmethod
    def _amount(cls, value: str) -> str:
        parse_usdc(value)  # raises a ValueError with a user-facing message
        return value.strip()

    @field_validator("memo")
    @classmethod
    def _memo(cls, value: str) -> str:
        value = value.strip()
        if _CONTROL_RE.search(value):
            raise ValueError("備註不可包含控制字元")
        return value


Scenario = Literal[
    "pay_full", "pay_partial", "overpay", "replay", "forged", "stale", "reorg", "unknown_payer"
]


class AssignIn(BaseModel):
    invoiceId: str = Field(max_length=36)


class SimulateIn(BaseModel):
    invoiceId: str = Field(max_length=36)
    scenario: Scenario


class PasswordChangeIn(BaseModel):
    currentPassword: str = Field(min_length=1, max_length=200)
    newPassword: str = Field(min_length=1, max_length=200)
