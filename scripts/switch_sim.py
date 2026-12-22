#!/usr/bin/env python3
"""A card switch simulator for the CardWatch ISO 8583 profile.

It builds a 0100 authorisation request, sends it to the live or local
CardWatch endpoint, reads the 0110 answer and prints the decision.

Examples:
    python3 scripts/switch_sim.py --key cw_live_xxx --token tok_sandbox_4242 \
        --merchant MRCH-STREAM --amount 2500 --mit MIT
    python3 scripts/switch_sim.py --key cw_live_xxx --token tok_sandbox_1881 \
        --merchant MRCH-WEB --amount 2500 --mit CIT --entry ecom --three-ds ""

The message uses the field map in app/iso8583.py. A switch that speaks a
different dialect maps its fields there once.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import iso8583  # noqa: E402

ENTRY_CODES = {"ecom": "051", "contactless": "071", "chip": "012", "token": "791"}


def build(token: str, merchant: str, amount_kobo: int, mit: str, entry: str, three_ds: str, stan: str) -> bytes:
    now = datetime.now(timezone.utc)
    fields = {
        2: token,
        3: "000000",
        4: str(amount_kobo),
        7: now.strftime("%m%d%H%M%S"),
        11: stan[-6:].rjust(6, "0"),
        22: ENTRY_CODES.get(entry, "051"),
        42: merchant,
        48: f"MIT={mit.upper()};3DS={three_ds.upper()}",
        49: "566",
    }
    return iso8583.encode(fields, mti="0100")


def main() -> int:
    parser = argparse.ArgumentParser(description="Send one ISO 8583 charge to CardWatch.")
    parser.add_argument("--key", required=True, help="CardWatch API key")
    parser.add_argument("--url", default="https://cardwatch-ng.vercel.app", help="Base URL")
    parser.add_argument("--token", default="tok_sandbox_4242")
    parser.add_argument("--merchant", default="MRCH-STREAM")
    parser.add_argument("--amount", type=float, default=2500, help="amount in naira")
    parser.add_argument("--mit", default="MIT", choices=["MIT", "CIT"])
    parser.add_argument("--entry", default="ecom", choices=sorted(ENTRY_CODES))
    parser.add_argument("--three-ds", default="Y", help="Y, N, U or empty")
    parser.add_argument("--stan", default="000001")
    args = parser.parse_args()

    raw = build(args.token, args.merchant, int(round(args.amount * 100)), args.mit, args.entry, args.three_ds, args.stan)
    body = json.dumps({"message_hex": raw.hex()}).encode()
    request = urllib.request.Request(
        args.url.rstrip("/") + "/v1/iso8583",
        data=body,
        headers={"content-type": "application/json", "X-API-Key": args.key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as answer:
            payload = json.loads(answer.read().decode())
    except urllib.error.HTTPError as error:
        print(error.read().decode(), file=sys.stderr)
        return 1
    reply = iso8583.decode(bytes.fromhex(payload["response_hex"]))
    print("decision      :", payload["decision"])
    print("response code :", payload["response_code"], "reason:", ", ".join(payload["reason_codes"]) or "none")
    print("reply MTI     :", reply[0], "fields:", reply[1])
    return 0 if payload["decision"] == "APPROVE" else 2


if __name__ == "__main__":
    raise SystemExit(main())
