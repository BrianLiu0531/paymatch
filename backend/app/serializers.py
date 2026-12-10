from .models import ChainEvent, Invoice, InvoiceHistory, Merchant
from .money import format_usdc
from .timeutil import iso


def merchant_out(m: Merchant) -> dict:
    return {"id": m.id, "name": m.name, "email": m.email, "receiveAddress": m.receive_address}


def invoice_out(inv: Invoice) -> dict:
    return {
        "id": inv.id,
        "payerAddress": inv.payer_address,
        "amount": format_usdc(inv.amount),
        "paid": format_usdc(inv.paid),
        "remaining": format_usdc(max(0, inv.amount - inv.paid)),
        "overpaid": format_usdc(max(0, inv.paid - inv.amount)),
        "amountUnits": str(inv.amount),
        "paidUnits": str(inv.paid),
        "status": inv.status,
        "memo": inv.memo,
        "dueAt": iso(inv.due_at),
        "createdAt": iso(inv.created_at),
    }


def history_out(h: InvoiceHistory) -> dict:
    return {
        "id": h.id,
        "fromStatus": h.from_status,
        "toStatus": h.to_status,
        "reason": h.reason,
        "eventId": h.event_id,
        "at": iso(h.created_at),
    }


def event_out(e: ChainEvent) -> dict:
    value = int(e.value) if len(e.value) <= 30 else None
    return {
        "id": e.id,
        "eventId": e.event_id,
        "type": e.type,
        "outcome": e.outcome,
        "note": e.note,
        "txHash": e.tx_hash,
        "blockNumber": e.block_number,
        "from": e.from_address,
        "to": e.to_address,
        "value": format_usdc(value) if value is not None else e.value,
        "invoiceId": e.invoice_id,
        "receivedAt": iso(e.received_at),
    }
