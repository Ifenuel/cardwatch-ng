#!/usr/bin/env python
"""Concurrent load test for /v1/authorise.

500 concurrent clients, cardholder initiated charges, for the requested
number of seconds. Prints requests per second and the 50th and 99th
percentile response time as measured by the client.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
from sqlalchemy import select

from app.db import get_session_factory
from app.models import ApiKey, CardToken
from app.security import create_api_key


def ensure_tokens(db) -> None:
    db.query(ApiKey).filter(ApiKey.label.like("load-%")).delete(synchronize_session=False)
    db.commit()
    for index in range(40):
        token = f"tok_load_{index:02d}"
        if db.scalar(select(CardToken).where(CardToken.token == token)) is None:
            db.add(CardToken(token=token, last4=f"{7000 + index:04d}", customer_id="lab", status="active"))
    db.commit()


async def worker(client, keys, key_index, token, stan_start, deadline, latencies, statuses):
    stan = stan_start
    key = keys[key_index % len(keys)]
    headers = {"X-API-Key": key}
    while time.perf_counter() < deadline:
        payload = {
            "mti": "0100",
            "stan": f"{stan % 1_000_000:06d}",
            "pan_token": token,
            "merchant_id": "MRCH-LOAD",
            "amount": 150_000,
            "currency": "NGN",
            "entry_mode": "ecom",
            "mit_indicator": "CIT",
        }
        started = time.perf_counter()
        try:
            response = await client.post("/v1/authorise", json=payload, headers=headers)
            statuses[response.status_code] = statuses.get(response.status_code, 0) + 1
        except Exception:
            statuses["error"] = statuses.get("error", 0) + 1
        latencies.append((time.perf_counter() - started) * 1000)
        stan += 1


async def run(base_url: str, concurrency: int, seconds: int) -> int:
    with get_session_factory()() as db:
        ensure_tokens(db)
        # A key allows 100 calls a minute. The load run uses one key per
        # two and a half clients and leaves the limiter in place.
        keys = [create_api_key(db, f"load-{index}") for index in range(200)]
    tokens = [f"tok_load_{index % 40:02d}" for index in range(concurrency)]
    limits = httpx.Limits(max_connections=concurrency + 50, max_keepalive_connections=concurrency + 50)
    latencies: list[float] = []
    statuses: dict = {}
    deadline = time.perf_counter() + seconds

    async with httpx.AsyncClient(base_url=base_url, timeout=30.0, limits=limits) as client:
        tasks = [
            asyncio.create_task(
                worker(client, keys, index, tokens[index], index * 1000, deadline, latencies, statuses)
            )
            for index in range(concurrency)
        ]
        await asyncio.gather(*tasks)

    elapsed = seconds
    latencies.sort()
    p50 = statistics.median(latencies) if latencies else 0
    p99 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.99))] if latencies else 0
    print(f"concurrency          {concurrency}")
    print(f"duration seconds     {elapsed}")
    print(f"requests             {len(latencies)}")
    print(f"requests per second  {len(latencies) / elapsed:.1f}")
    print(f"p50 latency ms       {p50:.2f}")
    print(f"p99 latency ms       {p99:.2f}")
    print(f"max latency ms       {latencies[-1]:.2f}" if latencies else "no requests")
    print(f"status codes         {statuses}")
    errors = statuses.get("error", 0) + statuses.get(429, 0) + statuses.get(500, 0)
    return 1 if errors else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Load test the authorisation endpoint")
    parser.add_argument("--base-url", default=os.environ.get("CARDWATCH_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--concurrency", type=int, default=500)
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()
    raise SystemExit(asyncio.run(run(args.base_url, args.concurrency, args.seconds)))


if __name__ == "__main__":
    main()
