from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..audit import client_ip, record
from ..db import get_db
from ..deps import current_merchant, owned_invoice
from ..models import ChainEvent, Invoice, InvoiceHistory, Merchant
from ..money import parse_usdc
from ..reconcile import AssignError, assign_unmatched, expire_overdue
from ..schemas import AssignIn, InvoiceCreate
from ..serializers import event_out, history_out, invoice_out
from ..timeutil import utcnow

router = APIRouter(prefix="/api", tags=["請款單"])

StatusFilter = Literal["pending", "partial", "paid", "overpaid", "expired"]


@router.get("/invoices", summary="列出自己的請款單")
def list_invoices(
    status: StatusFilter | None = Query(default=None),
    merchant: Merchant = Depends(current_merchant),
    db: Session = Depends(get_db),
):
    expire_overdue(db, merchant.id, utcnow())
    db.commit()
    query = select(Invoice).where(Invoice.merchant_id == merchant.id)
    if status:
        query = query.where(Invoice.status == status)
    rows = db.scalars(query.order_by(Invoice.created_at.desc(), Invoice.id).limit(200)).all()
    return {"invoices": [invoice_out(i) for i in rows]}


@router.post("/invoices", summary="建立請款單", status_code=201)
def create_invoice(
    data: InvoiceCreate,
    request: Request,
    merchant: Merchant = Depends(current_merchant),
    db: Session = Depends(get_db),
):
    if data.payerAddress == merchant.receive_address:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "validation_error",
                "message": "輸入資料有誤",
                "fields": {"payerAddress": "付款地址不可與自己的收款地址相同"},
            },
        )
    now = utcnow()
    inv = Invoice(
        merchant_id=merchant.id,
        payer_address=data.payerAddress,
        amount=parse_usdc(data.amount),
        paid=0,
        status="pending",
        memo=data.memo,
        due_at=now + timedelta(days=data.dueInDays),
        created_at=now,
    )
    db.add(inv)
    db.flush()
    db.add(
        InvoiceHistory(
            invoice_id=inv.id, from_status=None, to_status="pending", reason="建立請款單", created_at=now
        )
    )
    record(db, "invoice.created", merchant_id=merchant.id, ip=client_ip(request), detail=f"{data.amount} USDC")
    db.commit()
    return invoice_out(inv)


@router.get("/invoices/{invoice_id}", summary="請款單詳情：狀態歷程與鏈上事件")
def get_invoice(invoice_id: str, merchant: Merchant = Depends(current_merchant), db: Session = Depends(get_db)):
    expire_overdue(db, merchant.id, utcnow())
    db.commit()
    inv = owned_invoice(db, merchant, invoice_id)
    history = db.scalars(
        select(InvoiceHistory).where(InvoiceHistory.invoice_id == inv.id).order_by(InvoiceHistory.id)
    ).all()
    events = db.scalars(
        select(ChainEvent).where(ChainEvent.invoice_id == inv.id).order_by(ChainEvent.id)
    ).all()
    return {
        "invoice": invoice_out(inv),
        "history": [history_out(h) for h in history],
        "events": [event_out(e) for e in events],
    }


@router.get("/unmatched", summary="打到自己收款地址、但沒對上任何請款單的轉帳")
def unmatched(merchant: Merchant = Depends(current_merchant), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ChainEvent)
        .where(ChainEvent.to_address == merchant.receive_address, ChainEvent.outcome == "unmatched")
        .order_by(ChainEvent.id.desc())
        .limit(200)
    ).all()
    return {"events": [event_out(e) for e in rows]}


@router.post("/unmatched/{event_id}/assign", summary="把一筆未對應款項手動指派到自己的請款單")
def assign(
    event_id: int,
    data: AssignIn,
    request: Request,
    merchant: Merchant = Depends(current_merchant),
    db: Session = Depends(get_db),
):
    try:
        inv = assign_unmatched(db, merchant, event_id, data.invoiceId, utcnow())
    except AssignError as e:
        db.rollback()
        code = "not_found" if e.status == 404 else "conflict"
        raise HTTPException(status_code=e.status, detail={"code": code, "message": e.message})
    record(
        db,
        "unmatched.assigned",
        merchant_id=merchant.id,
        ip=client_ip(request),
        detail=f"款項 #{event_id} 指派到請款單 {inv.id[:8]}",
    )
    db.commit()
    return invoice_out(inv)
