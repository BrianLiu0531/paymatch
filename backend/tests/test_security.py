"""The security controls listed in the proposal, each with a test that attacks it."""

import time

from fastapi.testclient import TestClient

from app.main import create_app
from conftest import create_invoice, deliver, invoice, login, make_settings, transfer

USDC = 10**6


# ---- Forged and replayed webhooks ----------------------------------------------------------


def test_wrong_secret_is_rejected_and_changes_nothing(client):
    login(client)
    inv = create_invoice(client, amount="100")

    r = deliver(client, transfer(100 * USDC), secret="attacker-guess-" + "y" * 32)

    assert r.status_code == 401
    assert r.json()["error"]["code"] == "invalid_signature"
    assert invoice(client, inv["id"])["invoice"]["status"] == "pending"


def test_missing_signature_is_rejected(client):
    r = client.post("/webhooks/indexer", json={"events": [transfer(USDC)]})
    assert r.status_code == 401


def test_stale_timestamp_is_rejected_even_with_valid_signature(client):
    r = deliver(client, transfer(USDC), timestamp=int(time.time()) - 600)
    assert r.status_code == 401
    assert "重放" in r.json()["error"]["message"]


def test_tampered_body_is_rejected(client):
    login(client)
    inv = create_invoice(client, amount="100")
    ts = str(int(time.time()))
    import json

    from app.security import sign
    from conftest import SECRET

    original = json.dumps({"events": [transfer(1 * USDC)]}).encode()
    signature = sign(SECRET.encode(), ts, original)
    tampered = original.replace(b'"value": "1000000"', b'"value": "100000000"')
    r = client.post(
        "/webhooks/indexer",
        content=tampered,
        headers={"X-Indexer-Timestamp": ts, "X-Indexer-Signature": signature},
    )
    assert r.status_code == 401
    assert invoice(client, inv["id"])["invoice"]["paid"] == "0.00"


def test_malformed_event_is_400_without_internals(client):
    bad = transfer(USDC)
    bad["from"] = "0x123'; DROP TABLE invoices;--"
    r = deliver(client, bad)
    assert r.status_code == 400
    assert "Traceback" not in r.text and "SELECT" not in r.text


# ---- Access control (IDOR) -----------------------------------------------------------------


def test_cannot_read_another_merchants_invoice(client):
    login(client, "other@paymatch.test", "Other1234!")
    theirs = client.get("/api/invoices").json()["invoices"][0]["id"]
    client.post("/api/auth/logout")

    login(client)
    r = client.get(f"/api/invoices/{theirs}")
    assert r.status_code == 404  # same answer as a missing invoice
    assert theirs not in client.get("/api/invoices").text


def test_cannot_simulate_on_another_merchants_invoice(client):
    login(client, "other@paymatch.test", "Other1234!")
    theirs = client.get("/api/invoices").json()["invoices"][0]["id"]
    client.post("/api/auth/logout")

    login(client)
    r = client.post("/api/dev/simulate", json={"invoiceId": theirs, "scenario": "pay_full"})
    assert r.status_code == 404


def test_api_requires_login(client):
    assert client.get("/api/invoices").status_code == 401
    assert client.post("/api/invoices", json={}).status_code in (401, 403)  # 403: no CSRF token


def test_logout_revokes_the_session(client):
    login(client)
    token = client.cookies.get("pm_session")
    client.post("/api/auth/logout")
    client.cookies.set("pm_session", token)
    assert client.get("/api/auth/me").status_code == 401


# ---- Login -----------------------------------------------------------------------------------


def test_session_cookie_is_httponly(client):
    r = login(client)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie


def test_login_is_throttled_per_ip_across_accounts(client):
    """Guessing one password across many accounts is stopped too."""
    for i in range(20):
        r = client.post("/api/auth/login", json={"email": f"user{i}@paymatch.test", "password": "Spring2026!"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": "demo@paymatch.test", "password": "Demo1234!"})
    assert r.status_code == 429


def test_docs_can_be_turned_off(tmp_path):
    with TestClient(create_app(make_settings(tmp_path, enable_docs=False))) as c:
        assert c.get("/docs").status_code == 404
        assert c.get("/openapi.json").status_code == 404


def test_login_is_throttled_after_five_failures(client):
    for _ in range(5):
        r = client.post("/api/auth/login", json={"email": "demo@paymatch.test", "password": "wrong"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", json={"email": "demo@paymatch.test", "password": "Demo1234!"})
    assert r.status_code == 429


# ---- Input validation ------------------------------------------------------------------------


def test_invoice_input_is_validated(client):
    login(client)
    cases = [
        ({"payerAddress": "not-an-address", "amount": "1", "dueInDays": 7}, "payerAddress"),
        ({"payerAddress": "0x" + "1" * 40, "amount": "1.1234567", "dueInDays": 7}, "amount"),
        ({"payerAddress": "0x" + "1" * 40, "amount": "0", "dueInDays": 7}, "amount"),
        ({"payerAddress": "0x" + "1" * 40, "amount": "-5", "dueInDays": 7}, "amount"),
        ({"payerAddress": "0x" + "1" * 40, "amount": "1e3", "dueInDays": 7}, "amount"),
        ({"payerAddress": "0x" + "1" * 40, "amount": "1", "dueInDays": 0}, "dueInDays"),
        ({"payerAddress": "0x" + "1" * 40, "amount": "1", "dueInDays": 7, "memo": "a\x00b"}, "memo"),
        ({"payerAddress": "0xa11ce00000000000000000000000000000000001", "amount": "1", "dueInDays": 7}, "payerAddress"),
    ]
    for body, field in cases:
        r = client.post("/api/invoices", json=body)
        assert r.status_code == 400, body
        assert field in r.json()["error"]["fields"], (body, r.json())


def test_direct_api_calls_get_server_side_validation_in_chinese(client):
    """A client that skips the frontend still hits every rule, with readable messages."""
    login(client)
    r = client.post(
        "/api/invoices",
        json={"payerAddress": "<script>", "amount": "-1", "dueInDays": 999, "admin": True},
    )
    fields = r.json()["error"]["fields"]
    assert r.status_code == 400
    assert set(fields) == {"payerAddress", "amount", "dueInDays", "admin"}
    assert fields["dueInDays"] == "不可大於 90" and fields["admin"] == "不允許的欄位"

    broken = client.post("/api/invoices", content=b"{not json", headers={"Content-Type": "application/json"})
    assert broken.status_code == 400
    assert broken.json()["error"]["code"] == "invalid_json"


def test_status_filter_rejects_unknown_values(client):
    login(client)
    r = client.get("/api/invoices", params={"status": "paid' OR '1'='1"})
    assert r.status_code == 400


# ---- Simulator exposure ------------------------------------------------------------------------


def test_simulator_is_absent_unless_enabled(tmp_path):
    with TestClient(create_app(make_settings(tmp_path, enable_simulator=False))) as c:
        login(c)
        inv = c.get("/api/invoices").json()["invoices"][0]["id"]
        r = c.post("/api/dev/simulate", json={"invoiceId": inv, "scenario": "pay_full"})
        assert r.status_code == 404
        assert c.get("/api/config").json()["simulatorEnabled"] is False
