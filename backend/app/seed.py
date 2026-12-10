"""Demo data. Fictional merchants, reserved .test emails and made-up addresses only."""

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Invoice, InvoiceHistory, Merchant
from .money import parse_usdc
from .security import hash_password
from .timeutil import utcnow

DEMO_MERCHANTS = [
    {
        "name": "小安設計工作室",
        "email": "demo@paymatch.test",
        "password": "Demo1234!",
        "receive_address": "0xa11ce00000000000000000000000000000000001",
        "invoices": [
            ("0xc0ffee0000000000000000000000000000000001", "1200", "官網改版第一期", 14),
            ("0xbeef000000000000000000000000000000000002", "350.5", "Logo 設計", 7),
        ],
    },
    {
        "name": "別家工作室",
        "email": "other@paymatch.test",
        "password": "Other1234!",
        "receive_address": "0xb0b0000000000000000000000000000000000002",
        "invoices": [("0xdead000000000000000000000000000000000003", "800", "B 商家的請款單", 10)],
    },
]


def seed_demo(db: Session) -> None:
    if db.scalar(select(Merchant.id).limit(1)) is not None:
        return
    now = utcnow()
    for spec in DEMO_MERCHANTS:
        merchant = Merchant(
            name=spec["name"],
            email=spec["email"],
            password_hash=hash_password(spec["password"]),
            receive_address=spec["receive_address"],
        )
        db.add(merchant)
        db.flush()
        for payer, amount, memo, days in spec["invoices"]:
            inv = Invoice(
                merchant_id=merchant.id,
                payer_address=payer,
                amount=parse_usdc(amount),
                paid=0,
                status="pending",
                memo=memo,
                due_at=now + timedelta(days=days),
                created_at=now,
            )
            db.add(inv)
            db.flush()
            db.add(InvoiceHistory(invoice_id=inv.id, to_status="pending", reason="建立請款單", created_at=now))
    db.commit()
