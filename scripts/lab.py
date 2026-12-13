#!/usr/bin/env python
"""The lab.

Sends normal and attack traffic through the live /v1/authorise endpoint and
prints what the guard did. Every decision is written with source=lab by the
API, and every card here is a laboratory token. The traffic plan starts from
a fixed seed, so the counts repeat from run to run.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import random
import statistics
import sys
import time
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from sqlalchemy import select

from app.data import ensure_sandbox
from app.db import get_session_factory
from app.models import ApiKey, CardToken, DecisionLog, Mandate
from app.security import create_api_key
from app.timeutil import utcnow
from app.velocity import get_store

NORMAL_TOKENS = 50
NORMAL_PER_TOKEN = 4
MANDATE_TOKENS = 6
ATTACK_CARDS = 12


def lab_merchants(run: str) -> dict[str, str]:
    """One merchant namespace per run, so a replay starts from zero."""
    return {
        "normal": f"MRCH-LAB-{run}",
        "card_testing": f"MRCH-TEST-{run}",
        "bin_attack": f"MRCH-BIN-{run}",
        "threeds_fallback": f"MRCH-3DS-{run}",
        "subscription_abuse": f"MRCH-SUB-{run}",
    }


def ensure_lab(db, run: str, merchants: dict[str, str]) -> list[str]:
    ensure_sandbox(db)
    # Keep one lab generation only. Earlier runs are cleared, so the token
    # list stays readable and the counters start from zero.
    old_tokens = db.scalars(select(CardToken.token).where(CardToken.customer_id == "lab")).all()
    if old_tokens:
        db.query(DecisionLog).filter(DecisionLog.pan_token.in_(old_tokens)).delete(synchronize_session=False)
        db.query(Mandate).filter(Mandate.card_token.in_(old_tokens)).delete(synchronize_session=False)
        db.query(CardToken).filter(CardToken.customer_id == "lab").delete(synchronize_session=False)
    db.query(DecisionLog).filter(DecisionLog.source == "lab").delete(synchronize_session=False)
    db.query(ApiKey).filter(ApiKey.label.like("lab-%")).delete(synchronize_session=False)
    db.commit()
    normal_tokens: list[str] = []
    for index in range(NORMAL_TOKENS):
        token = f"tok_lab_{run}_{index:02d}"
        normal_tokens.append(token)
        if db.scalar(select(CardToken).where(CardToken.token == token)) is None:
            db.add(CardToken(token=token, last4=f"{4000 + index:04d}", customer_id="lab", status="active"))
    db.commit()

    for token in normal_tokens[:MANDATE_TOKENS]:
        db.add(
            Mandate(
                card_token=token,
                merchant_id=merchants["normal"],
                merchant_name="Lab Shop",
                max_amount=500_000,
                period="monthly",
                max_count_per_period=10,
                expires_at=utcnow() + timedelta(days=365),
                notice_sent_at=utcnow(),
                status="active",
            )
        )
    db.commit()

    # A card whose subscription mandate the cardholder already cancelled.
    sub_token = f"tok_lab_{run}_stolen"
    if db.scalar(select(CardToken).where(CardToken.token == sub_token)) is None:
        db.add(CardToken(token=sub_token, last4="9911", customer_id="lab", status="active"))
        db.commit()
    db.add(
        Mandate(
            card_token=sub_token,
            merchant_id=merchants["subscription_abuse"],
            merchant_name="Old Subscription",
            max_amount=1_000_000,
            period="monthly",
            max_count_per_period=10,
            expires_at=utcnow() + timedelta(days=365),
            notice_sent_at=utcnow(),
            status="cancelled",
            cancelled_at=utcnow(),
        )
    )

    for prefix in ("probe", "bin", "3ds"):
        for index in range(ATTACK_CARDS):
            token = f"tok_{prefix}_{run}_{index:02d}"
            if db.scalar(select(CardToken).where(CardToken.token == token)) is None:
                db.add(CardToken(token=token, last4=f"{5000 + index:04d}", customer_id="lab", status="active"))
    db.commit()

    # The product caps a key at 100 calls a minute, so the lab spreads its
    # traffic over five keys. The cap stays on; the lab does not bypass it.
    return [create_api_key(db, f"lab-{run}-{index}") for index in range(5)]


def plan(seed: int, run: str, merchants: dict[str, str]) -> list[dict]:
    rng = random.Random(seed)
    txns: list[dict] = []

    def add(pan_token, merchant_id, amount, mit, fraud, pattern):
        txns.append(
            {
                "pan_token": pan_token,
                "merchant_id": merchant_id,
                "amount": int(amount),
                "mit_indicator": mit,
                "is_fraud": fraud,
                "pattern": pattern,
                "stan": f"{len(txns) + 1:06d}",
            }
        )

    normal_tokens = [f"tok_lab_{run}_{index:02d}" for index in range(NORMAL_TOKENS)]
    for token in normal_tokens:
        for _ in range(NORMAL_PER_TOKEN):
            merchant = merchants["normal"] if rng.random() < 0.5 else "MRCH-STREAM"
            add(token, merchant, rng.randint(20_000, 400_000), "CIT", False, "normal")
    for token in normal_tokens[:MANDATE_TOKENS]:
        add(token, merchants["normal"], rng.randint(50_000, 400_000), "MIT", False, "normal")

    for index in range(ATTACK_CARDS):
        add(f"tok_probe_{run}_{index:02d}", merchants["card_testing"], rng.randint(1_000, 3_000), "CIT", True, "card_testing")

    for index in range(ATTACK_CARDS):
        # A BIN attack walks through many cards at one merchant with small amounts.
        add(f"tok_bin_{run}_{index:02d}", merchants["bin_attack"], 1_000 + index * 700, "CIT", True, "bin_attack")

    for index in range(6):
        add(
            f"tok_3ds_{run}_{index:02d}",
            merchants["threeds_fallback"],
            rng.randint(2_500_000, 9_000_000),
            "3DS",
            True,
            "threeds_fallback",
        )

    for _ in range(6):
        add(f"tok_lab_{run}_stolen", merchants["subscription_abuse"], 499_900, "MIT", True, "subscription_abuse")

    rng.shuffle(txns)
    return txns


async def run(base_url: str, seed: int, timeout: float) -> int:
    run_id = f"{seed}-{int(time.time())}"
    merchants = lab_merchants(run_id)
    with get_session_factory()() as db:
        keys = ensure_lab(db, run_id, merchants)

    store = get_store()
    if not store.available:
        print("the counter store is not reachable, so the lab cannot run")
        return 1
    store.reset_lab()

    txns = plan(seed, run_id, merchants)
    results: list[dict] = []
    async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
        health = await client.get("/healthz")
        if health.status_code != 200:
            print(f"app is not ready at {base_url}: HTTP {health.status_code}")
            return 1
        for index, txn in enumerate(txns):
            payload = {
                "mti": "0100",
                "stan": txn["stan"],
                "pan_token": txn["pan_token"],
                "merchant_id": txn["merchant_id"],
                "amount": txn["amount"],
                "currency": "NGN",
                "entry_mode": "ecom",
                "mit_indicator": txn["mit_indicator"],
            }
            headers = {"X-API-Key": keys[index % len(keys)]}
            response = await client.post("/v1/authorise", json=payload, headers=headers)
            if response.status_code != 200:
                print(f"authorise failed: {response.status_code} {response.text[:200]}")
                return 1
            results.append({**txn, **response.json()})

    fraud = [row for row in results if row["is_fraud"]]
    normal_rows = [row for row in results if not row["is_fraud"]]
    caught = [row for row in fraud if row["decision"] == "DECLINE"]
    missed = [row for row in fraud if row["decision"] == "APPROVE"]
    false_declines = [row for row in normal_rows if row["decision"] == "DECLINE"]
    latencies = sorted(row["latency_ms"] for row in results)
    p99 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.99))]

    print("")
    print(f"CardWatch lab, seed {seed}")
    print("-" * 44)
    print(f"transactions sent      {len(results):>6}")
    print(f"fraud attempts         {len(fraud):>6}")
    print(f"caught                 {len(caught):>6}")
    print(f"missed                 {len(missed):>6}")
    print(f"false declines         {len(false_declines):>6}")
    print(f"median latency ms      {statistics.median(latencies):>6.3f}")
    print(f"p99 latency ms         {p99:>6.3f}")
    print("")
    print("by pattern")
    for pattern in ["normal", "card_testing", "bin_attack", "threeds_fallback", "subscription_abuse"]:
        rows = [row for row in results if row["pattern"] == pattern]
        if not rows:
            continue
        declined = sum(1 for row in rows if row["decision"] == "DECLINE")
        print(f"  {pattern:<22} sent {len(rows):>3}  declined {declined:>3}")
    reasons: dict[str, int] = {}
    for row in results:
        for code in row["reason_codes"]:
            reasons[code] = reasons.get(code, 0) + 1
    print("")
    print("reason codes")
    for code in sorted(reasons):
        print(f"  {code:<28} {reasons[code]:>4}")
    print("")
    print("The lab traffic is labelled source=lab in decision_log.")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Send lab traffic through /v1/authorise")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--base-url", default=os.environ.get("CARDWATCH_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.base_url, args.seed, args.timeout)))


if __name__ == "__main__":
    main()
