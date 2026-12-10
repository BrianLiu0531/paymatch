"""Manual assignment of unmatched payments, and how it interacts with reorgs."""

from datetime import timedelta

from app.models import Invoice
from app.timeutil import utcnow
from conftest import create_invoice, deliver, invoice, login, transfer

USDC = 10**6
STRANGER = "0x9999999999999999999999999999999999999999"


def unmatched_events(client):
    return client.get("/api/unmatched").json()["events"]


def assign(client, event_row_id, invoice_id):
    return client.post(f"/api/unmatched/{event_row_id}/assign", json={"invoiceId": invoice_id})


def test_payment_from_a_new_wallet_can_be_assigned(client):
    login(client)
    inv = create_invoice(client, amount="50")
    deliver(client, transfer(50 * USDC, sender=STRANGER))  # customer paid from another wallet
    [event] = unmatched_events(client)

    r = assign(client, event["id"], inv["id"])

    assert r.status_code == 200
    assert r.json()["status"] == "paid"
    assert unmatched_events(client) == []
    history = invoice(client, inv["id"])["history"]
    assert history[-1]["reason"].startswith("手動指派")


def test_late_payment_to_expired_invoice_can_be_assigned(client):
    login(client)
    inv = create_invoice(client, amount="100")
    with client.app.state.sessionmaker() as db:
        db.get(Invoice, inv["id"]).due_at = utcnow() - timedelta(minutes=1)
        db.commit()
    deliver(client, transfer(100 * USDC))  # arrives after the due date: unmatched
    [event] = unmatched_events(client)

    r = assign(client, event["id"], inv["id"])

    assert r.status_code == 200
    assert r.json()["status"] == "paid"


def test_partial_assignment_to_expired_invoice_stays_expired(client):
    login(client)
    inv = create_invoice(client, amount="100")
    with client.app.state.sessionmaker() as db:
        db.get(Invoice, inv["id"]).due_at = utcnow() - timedelta(minutes=1)
        db.commit()
    deliver(client, transfer(40 * USDC))
    [event] = unmatched_events(client)

    r = assign(client, event["id"], inv["id"])

    assert r.json()["status"] == "expired"
    assert r.json()["paid"] == "40.00"


def test_same_payment_cannot_be_assigned_twice(client):
    login(client)
    first = create_invoice(client, amount="10")
    second = create_invoice(client, amount="10", payer="0x" + "2" * 40)
    deliver(client, transfer(10 * USDC, sender=STRANGER))
    [event] = unmatched_events(client)

    assert assign(client, event["id"], first["id"]).status_code == 200
    r = assign(client, event["id"], second["id"])

    assert r.status_code == 409
    assert invoice(client, second["id"])["invoice"]["paid"] == "0.00"


def test_cannot_assign_to_a_settled_invoice(client):
    login(client)
    inv = create_invoice(client, amount="10")
    deliver(client, transfer(10 * USDC))  # paid
    deliver(client, transfer(5 * USDC, sender=STRANGER))
    [event] = unmatched_events(client)

    assert assign(client, event["id"], inv["id"]).status_code == 409


def test_cannot_assign_across_merchants(client):
    login(client, "other@paymatch.test", "Other1234!")
    theirs = client.get("/api/invoices").json()["invoices"][0]["id"]
    deliver(client, transfer(5 * USDC, sender=STRANGER, receiver="0xb0b0000000000000000000000000000000000002"))
    [their_event] = unmatched_events(client)
    client.post("/api/auth/logout")

    login(client)
    mine = create_invoice(client, amount="5")
    deliver(client, transfer(5 * USDC, sender=STRANGER))
    [my_event] = unmatched_events(client)

    assert assign(client, my_event["id"], theirs).status_code == 404  # their invoice
    assert assign(client, their_event["id"], mine["id"]).status_code == 404  # their payment


def test_reorged_unmatched_payment_leaves_the_list_and_cannot_be_assigned(client):
    login(client)
    inv = create_invoice(client, amount="5")
    paid = transfer(5 * USDC, sender=STRANGER)
    deliver(client, paid)
    [event] = unmatched_events(client)

    deliver(client, transfer(5 * USDC, sender=STRANGER, event_type="transfer.reverted", base=paid))

    assert unmatched_events(client) == []
    assert assign(client, event["id"], inv["id"]).status_code == 409


def test_reorg_after_manual_assignment_reverts_it(client):
    login(client)
    inv = create_invoice(client, amount="5")
    paid = transfer(5 * USDC, sender=STRANGER)
    deliver(client, paid)
    [event] = unmatched_events(client)
    assign(client, event["id"], inv["id"])

    deliver(client, transfer(5 * USDC, sender=STRANGER, event_type="transfer.reverted", base=paid))

    detail = invoice(client, inv["id"])["invoice"]
    assert detail["status"] == "pending"
    assert detail["paid"] == "0.00"


def test_overpaid_amount_is_reported(client):
    login(client)
    inv = create_invoice(client, amount="100")
    deliver(client, transfer(105 * USDC))
    detail = invoice(client, inv["id"])["invoice"]
    assert detail["overpaid"] == "5.00"
    assert detail["remaining"] == "0.00"


