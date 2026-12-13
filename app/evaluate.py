"""Run the lab over a fixed seed and print measured results.

The numbers here are the ones quoted in the README. They come from the
same rule engine and the same detector the app uses, not from a mock.
The only change is that the replay happens in one process, so the latency
line measures the time from insert to stored alert on this machine.
"""
from __future__ import annotations

import argparse
import statistics
import time

from sqlalchemy import delete, select

from . import simulator
from .db import get_session_factory
from .detector import THRESHOLD, rule_table
from .models import Alert, CardAuthorisation


def clear_lab_rows(db) -> int:
    """Remove earlier lab traffic. Seed rows are kept."""
    lab_ids = select(CardAuthorisation.id).where(CardAuthorisation.scenario != "seed")
    db.execute(delete(Alert).where(Alert.auth_id.in_(lab_ids)))
    result = db.execute(delete(CardAuthorisation).where(CardAuthorisation.scenario != "seed"))
    db.commit()
    return result.rowcount or 0


def run(seed: int, normal_count: int) -> dict:
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        removed = clear_lab_rows(db)
        if removed:
            print(f"cleared {removed} rows from an earlier replay")
        txns = simulator.build(seed=seed, normal_count=normal_count)

        latencies: list[float] = []
        caught = missed = false_alarms = legit = 0
        rule_hits: dict[str, int] = {}
        by_scenario: dict[str, dict[str, int]] = {}

        stream = simulator.write(db, txns)
        while True:
            started = time.perf_counter()
            try:
                record = next(stream)
            except StopIteration:
                break
            elapsed = time.perf_counter() - started

            if record.flagged:
                latencies.append(elapsed)
                for code in record.reason_codes or []:
                    rule_hits[code] = rule_hits.get(code, 0) + 1

            if record.is_fraud:
                caught += int(record.flagged)
                missed += int(not record.flagged)
                bucket = by_scenario.setdefault(record.scenario, {"total": 0, "caught": 0})
                bucket["total"] += 1
                bucket["caught"] += int(record.flagged)
            else:
                legit += 1
                false_alarms += int(record.flagged)

        attempts = caught + missed
        return {
            "seed": seed,
            "total": len(txns),
            "attempts": attempts,
            "caught": caught,
            "missed": missed,
            "legit": legit,
            "false_alarms": false_alarms,
            "false_alarm_rate": false_alarms / legit * 100 if legit else 0.0,
            "precision": caught / (caught + false_alarms) * 100 if caught + false_alarms else 0.0,
            "recall": caught / attempts * 100 if attempts else 0.0,
            "median_seconds": statistics.median(latencies) if latencies else 0.0,
            "rule_hits": rule_hits,
            "by_scenario": by_scenario,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure the detector on a seeded replay")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--normal-count", type=int, default=480)
    args = parser.parse_args()

    results = run(args.seed, args.normal_count)

    print("")
    print(f"CardWatch evaluation, seed {results['seed']}, threshold {THRESHOLD}")
    print("-" * 52)
    print(f"Total transactions     {results['total']:>8,}")
    print(f"Fraud attempts         {results['attempts']:>8,}")
    print(f"Caught                 {results['caught']:>8,}")
    print(f"Missed                 {results['missed']:>8,}")
    print(f"False alarms           {results['false_alarms']:>8,}")
    print(f"False alarm rate       {results['false_alarm_rate']:>7.2f}%")
    print(f"Precision              {results['precision']:>7.2f}%")
    print(f"Recall                 {results['recall']:>7.2f}%")
    print(f"Median seconds to flag {results['median_seconds']:>8.4f}")
    print("")
    print("Caught by attack pattern")
    for scenario in sorted(results["by_scenario"]):
        bucket = results["by_scenario"][scenario]
        print(f"  {scenario:<22} {bucket['caught']:>3} of {bucket['total']:>3}")
    print("")
    print("Alerts by reason code")
    for code, weight, _ in rule_table():
        hits = results["rule_hits"].get(code, 0)
        if hits:
            print(f"  {code:<32} {hits:>4}   weight {weight}")


if __name__ == "__main__":
    main()
