"""Core flow: invoice -> signed event -> matched credit -> status. Normal and failure paths."""

from datetime import timedelta

from app.models import Invoice
from app.timeutil import utcnow
from conftest import PAYER, create_invoice, deliver, invoice, login, transfer

USDC = 10**6


def test_exact_payment_marks_invoice_paid(client):
    login(client)
    inv = create_invoice(client, amount="100")

    r = deliver(client, transfer(100 * USDC))

    assert r.status_code == 200
    assert r.json()["results"][0]["outcome"] == "credited"
    detail = invoice(client, inv["id"])
    assert detail["invoice"]["status"] == "paid"
    assert detail["invoice"]["paid"] == "100.00"
    assert [h["toStatus"] for h in detail["history"]] == ["pending", "paid"]


def test_same_event_twice_is_credited_once(client):
    login(client)
    inv = create_invoice(client, amount="100")
    ev = transfer(40 * USDC)

    first = deliver(client, ev)
    second = deliver(client, ev)

    assert first.json()["results"][0]["outcome"] == "credited"
    assert second.status_code == 200  # 2xx so the indexer stops retrying
    assert second.json()["results"][0]["outcome"] == "duplicate"
    assert invoice(client, inv["id"])["invoice"]["paid"] == "40.00"


def test_partial_then_top_up(client):
    login(client)
    inv = create_invoice(client, amount="100")

    deliver(client, transfer(30 * USDC))
    assert invoice(client, inv["id"])["invoice"]["status"] == "partial"
    deliver(client, transfer(70 * USDC))

    detail = invoice(client, inv["id"])["invoice"]
    assert detail["status"] == "paid"
    assert detail["remaining"] == "0.00"


def test_overpayment_is_flagged(client):
    login(client)
    inv = create_invoice(client, amount="100")

    deliver(client, transfer(105 * USDC))

    assert invoice(client, inv["id"])["invoice"]["status"] == "overpaid"


def test_reorg_reverts_the_credit_once(client):
    login(client)
    inv = create_invoice(client, amount="100")
    paid = transfer(100 * USDC)
    deliver(client, paid)
    revert = transfer(100 * USDC, event_type="transfer.reverted", base=paid)

    deliver(client, revert)
    deliver(client, revert)  # duplicate reorg notice

    detail = invoice(client, inv["id"])
    assert detail["invoice"]["status"] == "pending"
    assert detail["invoice"]["paid"] == "0.00"
    assert [h["toStatus"] for h in detail["history"]] == ["pending", "paid", "pending"]


def test_oldest_open_invoice_is_paid_first(client):
    login(client)
    older = create_invoice(client, amount="10")
    newer = create_invoice(client, amount="10")

    deliver(client, transfer(10 * USDC))

    assert invoice(client, older["id"])["invoice"]["status"] == "paid"
    assert invoice(client, newer["id"])["invoice"]["status"] == "pending"


def test_payment_without_open_invoice_is_unmatched(client):
    login(client)
    stranger = "0x9999999999999999999999999999999999999999"

    r = deliver(client, transfer(5 * USDC, sender=stranger))

    assert r.json()["results"][0]["outcome"] == "unmatched"
    unmatched = client.get("/api/unmatched").json()["events"]
    assert [e["from"] for e in unmatched] == [stranger]


def test_late_payment_to_expired_invoice_is_not_credited(client):
    login(client)
    inv = create_invoice(client, amount="100")
    with client.app.state.sessionmaker() as db:  # move the due date into the past
        row = db.get(Invoice, inv["id"])
        row.due_at = utcnow() - timedelta(minutes=1)
        db.commit()

    r = deliver(client, transfer(100 * USDC))

    assert r.json()["results"][0]["outcome"] == "unmatched"
    assert invoice(client, inv["id"])["invoice"]["status"] == "expired"


def test_payment_to_unknown_receiver_is_ignored(client):
    login(client)
    create_invoice(client, amount="100")

    r = deliver(client, transfer(100 * USDC, receiver="0x0000000000000000000000000000000000000bad"))

    assert r.json()["results"][0]["outcome"] == "ignored"


def test_float_amounts_are_exact(client):
    login(client)
    inv = create_invoice(client, amount="0.3")

    deliver(client, transfer(100_000), transfer(200_000))  # 0.1 + 0.2 in base units

    assert invoice(client, inv["id"])["invoice"]["status"] == "paid"


def test_unknown_event_type_does_not_block_the_batch(client):
    """A 4xx would make the indexer retry this batch forever; the payment beside it must land."""
    login(client)
    inv = create_invoice(client, amount="10")
    future = transfer(USDC)
    future["type"] = "transfer.pending"
    future["eventId"] = "transfer.pending:" + future["eventId"].split(":", 1)[1]

    r = deliver(client, future, transfer(10 * USDC))

    assert r.status_code == 200
    assert [x["outcome"] for x in r.json()["results"]] == ["ignored", "credited"]
    assert invoice(client, inv["id"])["invoice"]["status"] == "paid"


def test_credit_uses_fresh_amounts_not_a_stale_session_copy(client):
    """A session that loaded the invoice earlier must not overwrite a newer committed amount."""
    from app.models import Invoice
    from app.reconcile import process_event
    from app.schemas import ChainEventIn
    from app.timeutil import utcnow

    login(client)
    inv = create_invoice(client, amount="100")
    Session = client.app.state.sessionmaker
    # expire_on_commit=False keeps the loaded values after the read transaction ends, so the
    # session still holds paid == 0 when the next transfer is processed in a new transaction.
    with Session(expire_on_commit=False) as stale:
        cached = stale.get(Invoice, inv["id"])  # kept referenced: the identity map is weak
        stale.commit()
        assert cached.paid == 0
        deliver(client, transfer(30 * USDC))  # committed elsewhere: paid = 30
        process_event(stale, ChainEventIn.model_validate(transfer(20 * USDC)), 84532, utcnow())
        stale.commit()
    with Session() as other:
        assert other.get(Invoice, inv["id"]).paid == 50 * USDC


def test_payer_address_case_does_not_matter(client):
    login(client)
    inv = create_invoice(client, amount="1", payer=PAYER.upper().replace("0X", "0x"))

    deliver(client, transfer(USDC, sender=PAYER))

    assert invoice(client, inv["id"])["invoice"]["status"] == "paid"
