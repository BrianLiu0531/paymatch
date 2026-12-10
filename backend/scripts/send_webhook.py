"""Act as an external system against a running PayMatch: the indexer, or an attacker.

Legitimate indexer deliveries (signed with WEBHOOK_SECRET):
    python scripts/send_webhook.py pay --payer 0xc0ffee0000000000000000000000000000000001 --amount 600
    python scripts/send_webhook.py pay --payer 0x... --amount 600 --repeat 2        # retry: credited once
    python scripts/send_webhook.py revert --tx 0x... --block-hash 0x... --payer 0x... --amount 600

Attacks (expect 401):
    python scripts/send_webhook.py pay --payer 0x... --amount 600 --wrong-secret   # forged
    python scripts/send_webhook.py pay --payer 0x... --amount 600 --stale          # replayed 10 min later
    python scripts/send_webhook.py pay --payer 0x... --amount 1 --tamper 999       # signed 1, sent 999

Reads WEBHOOK_SECRET from the environment or backend/.env. Standard library only.
"""

import argparse
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from decimal import Decimal
from pathlib import Path

MERCHANT_A = "0xa11ce00000000000000000000000000000000001"


def load_secret() -> str:
    if os.environ.get("WEBHOOK_SECRET"):
        return os.environ["WEBHOOK_SECRET"]
    env = Path(__file__).resolve().parent.parent / ".env"
    for line in env.read_text(encoding="utf-8").splitlines() if env.exists() else []:
        if line.startswith("WEBHOOK_SECRET="):
            return line.split("=", 1)[1].strip()
    raise SystemExit("WEBHOOK_SECRET not found in the environment or backend/.env")


def units(amount: str) -> str:
    return str(int(Decimal(amount) * 10**6))


def build_event(kind: str, chain_id: int, tx: str, block_hash: str, sender: str, receiver: str, value: str) -> dict:
    return {
        "eventId": f"{kind}:{chain_id}:{tx}:0:{block_hash}",
        "type": kind,
        "chainId": chain_id,
        "txHash": tx,
        "logIndex": 0,
        "blockNumber": 20_000_000,
        "blockHash": block_hash,
        "from": sender,
        "to": receiver,
        "value": value,
    }


def post(url: str, body: bytes, timestamp: str, signature: str) -> None:
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Indexer-Timestamp": timestamp,
            "X-Indexer-Signature": signature,
        },
    )
    try:
        with urllib.request.urlopen(req) as res:
            print(res.status, res.read().decode())
    except urllib.error.HTTPError as e:
        print(e.code, e.read().decode())


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("action", choices=["pay", "revert"], help="pay = transfer.confirmed, revert = transfer.reverted")
    p.add_argument("--url", default="http://127.0.0.1:8000/webhooks/indexer")
    p.add_argument("--payer", required=True, help="sender address (the invoice's payer)")
    p.add_argument("--to", default=MERCHANT_A, help="merchant receive address (default: demo merchant A)")
    p.add_argument("--amount", required=True, help="USDC, e.g. 600 or 12.5")
    p.add_argument("--chain-id", type=int, default=84532)
    p.add_argument("--tx", help="revert: the txHash printed when the payment was sent")
    p.add_argument("--block-hash", help="revert: the blockHash printed when the payment was sent")
    p.add_argument("--repeat", type=int, default=1, help="send the identical event N times")
    p.add_argument("--wrong-secret", action="store_true", help="attack: sign with a random secret")
    p.add_argument("--stale", action="store_true", help="attack: timestamp 10 minutes in the past")
    p.add_argument("--tamper", metavar="AMOUNT", help="attack: sign the event, then change its amount")
    args = p.parse_args()

    if args.action == "revert":
        if not (args.tx and args.block_hash):
            sys.exit("revert needs --tx and --block-hash of the payment to undo")
        event = build_event("transfer.reverted", args.chain_id, args.tx, args.block_hash,
                            args.payer, args.to, units(args.amount))
    else:
        event = build_event("transfer.confirmed", args.chain_id, "0x" + secrets.token_hex(32),
                            "0x" + secrets.token_hex(32), args.payer, args.to, units(args.amount))
        print(f"txHash={event['txHash']}\nblockHash={event['blockHash']}   (keep these to revert it)")

    body = json.dumps({"events": [event]}).encode()
    secret = secrets.token_bytes(32) if args.wrong_secret else load_secret().encode()

    for _ in range(args.repeat):
        ts = str(int(time.time()) - (600 if args.stale else 0))
        sig = "sha256=" + hmac.new(secret, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
        sent = body
        if args.tamper:
            sent = body.replace(f'"value": "{event["value"]}"'.encode(), f'"value": "{units(args.tamper)}"'.encode())
        post(args.url, sent, ts, sig)


if __name__ == "__main__":
    main()
