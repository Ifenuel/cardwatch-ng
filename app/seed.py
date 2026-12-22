"""Create the schema and import the published data.

Used by `make seed`, by the container entrypoint and by the Vercel cold
start. No customers, disputes or names are created here.
"""
from __future__ import annotations

import argparse

from sqlalchemy import inspect

from .data import ensure_sandbox, load_all
from .db import Base, get_engine, get_session_factory


def ensure_schema() -> None:
    tables = set(inspect(get_engine()).get_table_names())
    wanted = set(Base.metadata.tables.keys())
    if not wanted.issubset(tables):
        Base.metadata.create_all(get_engine())


def seed() -> tuple[int, int]:
    ensure_schema()
    with get_session_factory()() as db:
        stats, cases = load_all(db)
        ensure_sandbox(db)
    return stats, cases


def main() -> None:
    parser = argparse.ArgumentParser(description="Create the schema and import data/")
    parser.parse_args()
    stats, cases = seed()
    print(f"imported {stats} complaint rows and {cases} cases")


if __name__ == "__main__":
    main()
