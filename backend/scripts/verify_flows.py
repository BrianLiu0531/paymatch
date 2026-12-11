"""Run every case in TESTING.md against a running server (default http://127.0.0.1:8000) and print results.

    python scripts/verify_flows.py

Needs ENABLE_SIMULATOR=true and SEED_DEMO=true. Creates a few invoices; run it on a demo database only.
The brute-force case locks nobody@paymatch.test for 15 minutes from your IP.
"""

import hashlib
import hmac
import json
import secrets
import sys
import time

import httpx

B = __import__("os").environ.get("PAYMATCH_URL", "http://127.0.0.1:8000")
sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent))
from send_webhook import load_secret  # noqa: E402

SECRET = load_secret().encode()
PAYER_FRESH = "0x" + secrets.token_hex(20)
out = []


def rec(case, got):
    out.append((case, got))
    print(f"{case}\t{got}")


def signed(client, events, secret=SECRET, ts=None, body=None):
    body = body if body is not None else json.dumps({"events": events}).encode()
    ts = str(int(time.time()) if ts is None else ts)
    sig = "sha256=" + hmac.new(secret, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return client.post(f"{B}/webhooks/indexer", content=body,
                       headers={"Content-Type": "application/json", "X-Indexer-Timestamp": ts, "X-Indexer-Signature": sig})


def ev(units, sender, receiver="0xa11ce00000000000000000000000000000000001", etype="transfer.confirmed", tx=None, bh=None):
    tx = tx or "0x" + secrets.token_hex(32)
    bh = bh or "0x" + secrets.token_hex(32)
    return {"eventId": f"{etype}:84532:{tx}:0:{bh}", "type": etype, "chainId": 84532, "txHash": tx, "logIndex": 0,
            "blockNumber": 1, "blockHash": bh, "from": sender, "to": receiver, "value": str(units)}


def login(c, email, pw):
    r = c.post(f"{B}/api/auth/login", json={"email": email, "password": pw})
    if r.status_code == 200:
        c.headers["X-CSRF-Token"] = c.cookies.get("pm_csrf")  # echo the CSRF cookie, as the frontend does
    return r


a = httpx.Client()
r = login(a, "demo@paymatch.test", "Demo1234!"); rec("N1 login A", r.status_code)
r = a.post(f"{B}/api/invoices", json={"payerAddress": PAYER_FRESH, "amount": "500", "dueInDays": 14, "memo": "測試流程"})
inv = r.json()["id"]; rec("N2 create invoice", f"{r.status_code} status={r.json()['status']} amount={r.json()['amount']}")
sim = lambda s: a.post(f"{B}/api/dev/simulate", json={"invoiceId": inv, "scenario": s}).json()
x = sim("pay_partial"); rec("N3 pay_partial", f"{x['response']['status']} {x['invoice']['status']} paid={x['invoice']['paid']}")
x = sim("pay_full"); rec("N4 pay_full", f"{x['response']['status']} {x['invoice']['status']} remaining={x['invoice']['remaining']}")
d = a.get(f"{B}/api/invoices/{inv}").json(); rec("N5 history", " -> ".join(h["toStatus"] for h in d["history"]))

x = sim("replay"); rec("E1 replay", f"{x['response']['status']} {x['response']['body']['results'][0]['outcome']} paid={x['invoice']['paid']}")
x = sim("reorg"); rec("E2 reorg", f"{x['response']['status']} {x['invoice']['status']} paid={x['invoice']['paid']}")
x = sim("overpay"); rec("E3 overpay", f"{x['response']['status']} {x['invoice']['status']} paid={x['invoice']['paid']}")
x = sim("unknown_payer"); rec("E4 unknown payer", f"{x['response']['status']} {x['response']['body']['results'][0]['outcome']}")
u = a.get(f"{B}/api/unmatched").json()["events"]; rec("E4 unmatched list has it", any(e["from"] == x["sent"]["event"]["from"] for e in u))
# validation
for name, body in [
    ("E5 bad address", {"payerAddress": "abc", "amount": "1", "dueInDays": 7}),
    ("E6 7 decimals", {"payerAddress": PAYER_FRESH, "amount": "1.1234567", "dueInDays": 7}),
    ("E7 zero amount", {"payerAddress": PAYER_FRESH, "amount": "0", "dueInDays": 7}),
    ("E8 sci notation", {"payerAddress": PAYER_FRESH, "amount": "1e3", "dueInDays": 7}),
    ("E9 own address", {"payerAddress": "0xa11ce00000000000000000000000000000000001", "amount": "1", "dueInDays": 7}),
]:
    r = a.post(f"{B}/api/invoices", json=body); rec(name, f"{r.status_code} {json.dumps(r.json()['error'].get('fields'), ensure_ascii=False)}")
x = a.post(f"{B}/api/dev/simulate", json={"invoiceId": inv, "scenario": "replay"})
fresh = a.post(f"{B}/api/invoices", json={"payerAddress": "0x" + secrets.token_hex(20), "amount": "1", "dueInDays": 7}).json()["id"]
r = a.post(f"{B}/api/dev/simulate", json={"invoiceId": fresh, "scenario": "reorg"}); rec("E10 reorg with nothing credited", f"{r.status_code} {r.json()['error']['message']}")
r = a.get(f"{B}/api/invoices/not-a-uuid"); rec("E11 nonexistent invoice", r.status_code)

# security
r = signed(a, [ev(10**6, PAYER_FRESH)], secret=b"wrong-secret-" + b"z" * 32); rec("S1 wrong secret", f"{r.status_code} {r.json()['error']['message']}")
body = json.dumps({"events": [ev(10**6, PAYER_FRESH)]}).encode(); ts = str(int(time.time()))
sig = "sha256=" + hmac.new(SECRET, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
r = a.post(f"{B}/webhooks/indexer", content=body.replace(b'"value": "1000000"', b'"value": "999000000"'),
           headers={"X-Indexer-Timestamp": ts, "X-Indexer-Signature": sig}); rec("S2 tampered body", f"{r.status_code} {r.json()['error']['message']}")
r = signed(a, [ev(10**6, PAYER_FRESH)], ts=int(time.time()) - 600); rec("S3 stale timestamp", f"{r.status_code} {r.json()['error']['message']}")
r = a.post(f"{B}/webhooks/indexer", json={"events": [ev(10**6, PAYER_FRESH)]}); rec("S4 no signature", f"{r.status_code} {r.json()['error']['message']}")
e1 = ev(10**6, PAYER_FRESH); r1 = signed(a, [e1]); r2 = signed(a, [e1])
rec("S5 same event twice", f"{r1.json()['results'][0]['outcome']} / {r2.json()['results'][0]['outcome']}")
bad = ev(1, PAYER_FRESH); bad["from"] = "0x123'; DROP TABLE invoices;--"
r = signed(a, [bad]); rec("S6 injection in event", f"{r.status_code} {r.text}")
r = a.get(f"{B}/api/invoices", params={"status": "paid' OR '1'='1"}); rec("S7 injection in filter", f"{r.status_code} {r.json()['error']['message']}")
r = a.post(f"{B}/webhooks/indexer", content=b"x" * (300 * 1024), headers={"X-Indexer-Timestamp": "1", "X-Indexer-Signature": "x"}); rec("S8 oversized body", r.status_code)

bc = httpx.Client(); login(bc, "other@paymatch.test", "Other1234!")
theirs = bc.get(f"{B}/api/invoices").json()["invoices"][0]["id"]
r = a.get(f"{B}/api/invoices/{theirs}"); rec("S9 IDOR read B invoice as A", f"{r.status_code} {r.json()['error']['message']}")
r = a.post(f"{B}/api/dev/simulate", json={"invoiceId": theirs, "scenario": "pay_full"}); rec("S10 IDOR simulate on B invoice", r.status_code)
rec("S11 B id absent from A list", theirs not in a.get(f"{B}/api/invoices").text)

anon = httpx.Client()
rec("S12 no login", anon.get(f"{B}/api/invoices").status_code)
codes = [login(anon, "nobody@paymatch.test", "wrong").status_code for _ in range(6)]; rec("S13 brute force 6 tries", codes)
r = login(httpx.Client(), "demo@paymatch.test", "Demo1234!"); rec("S14 cookie flags", r.headers["set-cookie"])
c2 = httpx.Client(); login(c2, "demo@paymatch.test", "Demo1234!"); tok = c2.cookies.get("pm_session")
c2.post(f"{B}/api/auth/logout"); c3 = httpx.Client(cookies={"pm_session": tok})
rec("S15 reuse token after logout", c3.get(f"{B}/api/auth/me").status_code)
h = anon.get(f"{B}/").headers
rec("S16 headers", {k: h.get(k) for k in ["content-security-policy", "x-frame-options", "x-content-type-options"]})
x = a.post(f"{B}/api/dev/simulate", json={"invoiceId": fresh, "scenario": "pay_full"}).json()
rec("S17 signature in sim response", x["sent"]["headers"]["X-Indexer-Signature"])
r = a.get(f"{B}/api/config"); rec("S18 config", r.json())
nocsrf = httpx.Client(); login(nocsrf, "demo@paymatch.test", "Demo1234!"); del nocsrf.headers["X-CSRF-Token"]
r = nocsrf.post(f"{B}/api/invoices", json={"payerAddress": PAYER_FRESH, "amount": "1", "dueInDays": 7})
rec("S19 write without CSRF token", f"{r.status_code} {r.json()['error']['code']}")
r = a.post(f"{B}/api/auth/password", json={"currentPassword": "Demo1234!", "newPassword": "password123"})
rec("S20 weak new password", f"{r.status_code} {r.json()['error']['fields']}")
rec("S21 audit log", [e["action"] for e in a.get(f"{B}/api/audit").json()["entries"][:3]])
