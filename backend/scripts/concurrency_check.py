"""Fire webhooks in parallel at a running server and check that no money is lost or double counted.

    python scripts/concurrency_check.py            # PAYMATCH_URL defaults to http://127.0.0.1:8000

Meant for PostgreSQL (docker compose), where requests really run in parallel. Needs SEED_DEMO=true.
Exits 1 if any check fails.

1. Same event sent 20 times at once        -> credited exactly once.
2. 20 different 1 USDC transfers at once,
   same payer, two open 10 USDC invoices    -> both end at exactly 10 paid, nothing unmatched, no overpaid.
"""

import hashlib
import hmac
import json
import os
import secrets
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from send_webhook import build_event, load_secret  # noqa: E402

B = os.environ.get("PAYMATCH_URL", "http://127.0.0.1:8000")
SECRET = load_secret().encode()
RECEIVER = "0xa11ce00000000000000000000000000000000001"
CHAIN_ID = int(os.environ.get("CHAIN_ID", "84532"))
USDC = 10**6
failures = []


def check(name, ok, detail):
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if not ok:
        failures.append(name)


def send(event):
    body = json.dumps({"events": [event]}).encode()
    ts = str(int(time.time()))
    sig = "sha256=" + hmac.new(SECRET, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    r = httpx.post(
        f"{B}/webhooks/indexer",
        content=body,
        headers={"Content-Type": "application/json", "X-Indexer-Timestamp": ts, "X-Indexer-Signature": sig},
        timeout=30,
    )
    return r.status_code


def transfer(payer, units):
    return build_event(
        "transfer.confirmed", CHAIN_ID, "0x" + secrets.token_hex(32), "0x" + secrets.token_hex(32), payer, RECEIVER, str(units)
    )


def main():
    c = httpx.Client(base_url=B, timeout=30)
    r = c.post("/api/auth/login", json={"email": "demo@paymatch.test", "password": "Demo1234!"})
    r.raise_for_status()
    c.headers["X-CSRF-Token"] = c.cookies.get("pm_csrf")

    def new_invoice(payer, amount):
        r = c.post("/api/invoices", json={"payerAddress": payer, "amount": amount, "dueInDays": 7, "memo": "concurrency"})
        r.raise_for_status()
        return r.json()["id"]

    def paid(inv_id):
        return c.get(f"/api/invoices/{inv_id}").json()["invoice"]

    # 1. duplicate delivery
    payer = "0x" + secrets.token_hex(20)
    inv = new_invoice(payer, "100")
    event = transfer(payer, 5 * USDC)
    with ThreadPoolExecutor(20) as pool:
        codes = list(pool.map(lambda _: send(event), range(20)))
    got = paid(inv)
    check("same event x20", got["paid"] == "5.00" and set(codes) == {200}, f"paid={got['paid']} codes={sorted(set(codes))}")

    # 2. many transfers racing over two FIFO invoices
    payer = "0x" + secrets.token_hex(20)
    first, second = new_invoice(payer, "10"), new_invoice(payer, "10")
    events = [transfer(payer, USDC) for _ in range(20)]
    with ThreadPoolExecutor(20) as pool:
        codes = list(pool.map(send, events))
    a, b = paid(first), paid(second)
    unmatched = [e for e in c.get("/api/unmatched").json()["events"] if e["from"] == payer]
    check(
        "20 transfers over 2 invoices",
        a["paid"] == "10.00" and b["paid"] == "10.00" and a["status"] == b["status"] == "paid" and not unmatched,
        f"first={a['paid']}/{a['status']} second={b['paid']}/{b['status']} unmatched={len(unmatched)} codes={sorted(set(codes))}",
    )

    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
