"""The simulator drives the real webhook path; each scenario shows the expected server answer."""

from conftest import create_invoice, login


def simulate(client, invoice_id, scenario):
    r = client.post("/api/dev/simulate", json={"invoiceId": invoice_id, "scenario": scenario})
    assert r.status_code in (200, 409), r.text
    return r.json()


def test_scenarios_end_to_end(client):
    login(client)
    inv = create_invoice(client, amount="100")["id"]

    assert simulate(client, inv, "replay")["error"]["code"] == "nothing_to_do"

    partial = simulate(client, inv, "pay_partial")
    assert partial["response"]["status"] == 200
    assert partial["invoice"]["status"] == "partial"

    replay = simulate(client, inv, "replay")
    assert replay["response"]["body"]["results"][0]["outcome"] == "duplicate"
    assert replay["invoice"]["paid"] == partial["invoice"]["paid"]

    assert simulate(client, inv, "forged")["response"]["status"] == 401
    assert simulate(client, inv, "stale")["response"]["status"] == 401

    full = simulate(client, inv, "pay_full")
    assert full["invoice"]["status"] == "paid"

    reorg = simulate(client, inv, "reorg")
    assert reorg["response"]["body"]["results"][0]["outcome"] == "reverted"
    assert reorg["invoice"]["status"] == "partial"

    over = simulate(client, inv, "overpay")
    assert over["invoice"]["status"] == "overpaid"

    stranger = simulate(client, inv, "unknown_payer")
    assert stranger["response"]["body"]["results"][0]["outcome"] == "unmatched"


def test_signature_is_not_returned_in_full(client):
    login(client)
    inv = create_invoice(client)["id"]
    sent = simulate(client, inv, "pay_full")["sent"]["headers"]["X-Indexer-Signature"]
    assert sent.endswith("…") and len(sent) < 30
