import json
import secrets
import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.security import sign

SECRET = "test-secret-" + "x" * 32
MERCHANT_A = "0xa11ce00000000000000000000000000000000001"
PAYER = "0x1234567890abcdef1234567890abcdef12345678"


def make_settings(tmp_path, **overrides) -> Settings:
    values = dict(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        webhook_secret=SECRET,
        enable_simulator=True,
        seed_demo=True,
    )
    values.update(overrides)
    return Settings(**values)


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(make_settings(tmp_path))) as c:
        yield c


def login(client, email="demo@paymatch.test", password="Demo1234!"):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = client.cookies["pm_csrf"]  # what the frontend sends back
    return r


def create_invoice(client, amount="100", payer=PAYER, days=7, memo="測試"):
    r = client.post(
        "/api/invoices", json={"payerAddress": payer, "amount": amount, "dueInDays": days, "memo": memo}
    )
    assert r.status_code == 201, r.text
    return r.json()


def transfer(units: int, sender=PAYER, receiver=MERCHANT_A, event_type="transfer.confirmed", base=None):
    """An indexer-shaped event. Pass `base` to reuse a transfer's identity (for replays and reorgs)."""
    if base is None:
        tx, block_hash = "0x" + secrets.token_hex(32), "0x" + secrets.token_hex(32)
    else:
        tx, block_hash = base["txHash"], base["blockHash"]
    return {
        "eventId": f"{event_type}:84532:{tx}:0:{block_hash}",
        "type": event_type,
        "chainId": 84532,
        "txHash": tx,
        "logIndex": 0,
        "blockNumber": 123,
        "blockHash": block_hash,
        "from": sender,
        "to": receiver,
        "value": str(units),
    }


def deliver(client, *events, secret=SECRET, timestamp=None, signature=None):
    body = json.dumps({"events": list(events)}).encode()
    ts = str(int(time.time()) if timestamp is None else timestamp)
    sig = signature if signature is not None else sign(secret.encode(), ts, body)
    return client.post(
        "/webhooks/indexer",
        content=body,
        headers={"Content-Type": "application/json", "X-Indexer-Timestamp": ts, "X-Indexer-Signature": sig},
    )


def invoice(client, invoice_id):
    r = client.get(f"/api/invoices/{invoice_id}")
    assert r.status_code == 200, r.text
    return r.json()
