from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base
from .timeutil import utcnow

OPEN_STATUSES = ("pending", "partial")


class Merchant(Base):
    __tablename__ = "merchants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    receive_address: Mapped[str] = mapped_column(String(42), unique=True)


class AuthSession(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # only the hash is stored
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (Index("ix_invoices_match", "merchant_id", "payer_address", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    merchant_id: Mapped[int] = mapped_column(ForeignKey("merchants.id"), index=True)
    payer_address: Mapped[str] = mapped_column(String(42))
    amount: Mapped[int] = mapped_column(BigInteger)  # USDC base units
    paid: Mapped[int] = mapped_column(BigInteger, default=0)  # sum of ledger entries, kept in step
    status: Mapped[str] = mapped_column(String(16), default="pending")
    memo: Mapped[str] = mapped_column(String(200), default="")
    due_at: Mapped[datetime] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ChainEvent(Base):
    """Every webhook event we accepted, once. event_id UNIQUE is the idempotency guard."""

    __tablename__ = "chain_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[str] = mapped_column(String(300), unique=True)
    type: Mapped[str] = mapped_column(String(32))
    transfer_key: Mapped[str] = mapped_column(String(200), index=True)  # chain:tx:log:block
    tx_hash: Mapped[str] = mapped_column(String(66))
    block_number: Mapped[int] = mapped_column(BigInteger)
    from_address: Mapped[str] = mapped_column(String(42))
    to_address: Mapped[str] = mapped_column(String(42), index=True)
    value: Mapped[str] = mapped_column(String(80))  # raw base units as sent; uint256 can exceed BIGINT
    outcome: Mapped[str] = mapped_column(String(16))  # credited | unmatched | reverted | ignored
    note: Mapped[str] = mapped_column(String(200), default="")
    invoice_id: Mapped[str | None] = mapped_column(ForeignKey("invoices.id"), index=True, nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class LedgerEntry(Base):
    """Append-only. One credit and at most one reversal per on-chain transfer."""

    __tablename__ = "ledger_entries"
    __table_args__ = (UniqueConstraint("transfer_key", "kind", name="uq_ledger_transfer_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    transfer_key: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(10))  # credit | reversal
    amount: Mapped[int] = mapped_column(BigInteger)  # signed base units
    event_id: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class InvoiceHistory(Base):
    """Audit trail: every status change and why."""

    __tablename__ = "invoice_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[str] = mapped_column(ForeignKey("invoices.id"), index=True)
    from_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    to_status: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(200))
    event_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AuditLog(Base):
    """Security-relevant actions in one place: logins, password changes, money moved by hand,
    rejected webhooks. Each row is also written as one JSON line to the `paymatch.audit` logger,
    so a log shipper can forward it to a central store."""

    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_merchant_time", "merchant_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    merchant_id: Mapped[int | None] = mapped_column(
        ForeignKey("merchants.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(40))
    ip: Mapped[str] = mapped_column(String(64), default="-")
    detail: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
