#!/usr/bin/env python3
"""Load test for the card holder, notice and evidence endpoints.

Runs a set of concurrent clients over the endpoints added after the guard:
card list, notice list, notice create, merchant block, evidence pack and the
card holder sign in page. Prints requests per second, p50 and p99.

    python3 scripts/load_new.py --base-url http://127.0.0.1:8000 --concurrency 40 --seconds 15
"""
from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import statistics
import sys
import time
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx

from app.db import get_session_factory
from app.models import ApiKey, CardToken
from app.security import create_api_key
from app.timeutil import utcnow


def prepare() -> list[str]:
    with get_session_factory()() as db:
        for index in range(4):
            token = f"tok_loadnew_{index:02d}"
            if db.query(CardToken).filter(CardToken.token == token).first() is None:
                db.add(CardToken(token=token, last4=f"{8100 + index:04d}", status="active", customer_id="load"))
        db.query(ApiKey).filter(ApiKey.label == "load-new").delete(synchronize_session=False)
        db.commit()
        keys = [create_api_key(db, f"load-new-{index}") for index in range(24)]
    return keys


async def worker(index: int, keys: list[str], base: str, deadline: float, latencies: list[float], statuses: dict) -> None:
    headers = {"X-API-Key": keys[index % len(keys)]}
    token = f"tok_loadnew_{index % 4:02d}"
    async with httpx.AsyncClient(base_url=base, timeout=30.0, headers=headers) as client:
        step = 0
        while time.perf_counter() < deadline:
            kind = index % 6
            started = time.perf_counter()
            try:
                if kind == 0:
                    answer = await client.get("/v1/cards?limit=20")
                elif kind == 1:
                    answer = await client.get("/v1/notices?limit=20")
                elif kind == 2:
                    due = (utcnow() + timedelta(hours=48)).isoformat()
                    answer = await client.post(
                        "/v1/notices",
                        json={
                            "card_token": token,
                            "merchant_id": "MRCH-LOADNEW",
                            "merchant_name": "Load New Shop",
                            "amount": 100_000,
                            "due_at": due,
                        },
                    )
                elif kind == 3:
                    answer = await client.post(
                        f"/v1/cards/{token}/merchants/MRCH-LOADNEW-{index}/block",
                        json={"reason": "load"},
                    )
                elif kind == 4:
                    answer = await client.get("/evidence/export.json")
                else:
                    answer = await client.get("/mycard")
                key = answer.status_code
                statuses[key] = statuses.get(key, 0) + 1
            except Exception:
                statuses["error"] = statuses.get("error", 0) + 1
            latencies.append((time.perf_counter() - started) * 1000)
            step += 1


async def run(base: str, concurrency: int, seconds: int) -> int:
    keys = prepare()
    latencies: list[float] = []
    statuses: dict = {}
    deadline = time.perf_counter() + seconds
    await asyncio.gather(
        *[asyncio.create_task(worker(i, keys, base, deadline, latencies, statuses)) for i in range(concurrency)]
    )
    latencies.sort()
    count = len(latencies)
    p50 = statistics.median(latencies) if latencies else 0
    p99 = latencies[min(count - 1, int(count * 0.99))] if latencies else 0
    print(f"concurrency          {concurrency}")
    print(f"duration seconds     {seconds}")
    print(f"requests             {count}")
    print(f"requests per second  {count / seconds:.1f}")
    print(f"p50 latency ms       {p50:.2f}")
    print(f"p99 latency ms       {p99:.2f}")
    print(f"max latency ms       {latencies[-1]:.2f}" if latencies else "no requests")
    print(f"status codes         {statuses}")
    # 429 is the rate limiter doing its job: one key allows 100 calls a minute.
    bad = statuses.get("error", 0) + sum(v for k, v in statuses.items() if isinstance(k, int) and k >= 500)
    return 1 if bad else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Load test the new endpoints")
    parser.add_argument("--base-url", default=os.environ.get("CARDWATCH_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--concurrency", type=int, default=40)
    parser.add_argument("--seconds", type=int, default=15)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.base_url, args.concurrency, args.seconds)))


if __name__ == "__main__":
    main()
