"""Create the schema and import the published data.

Used by `make seed`, by the container entrypoint and by the Vercel cold
start. No customers, disputes or names are created here.
"""
from __future__ import annotations

import argparse

from sqlalchemy import inspect

from .data import ensure_sandbox, load_all
from .db import Base, get_engine, get_session_factory

# Tables whose rows come only from data/*.csv and can be built again.
REFERENCE_TABLES = {"cases", "complaint_stat"}


def ensure_schema() -> None:
    """Create missing tables and add missing nullable columns.

    A hosted database keeps its rows between deploys, so a new column on an
    existing table needs an ALTER TABLE. Alembic does this on an install;
    this keeps a serverless host in step on cold start.
    """
    engine = get_engine()
    tables = set(inspect(engine).get_table_names())
    wanted = set(Base.metadata.tables.keys())
    if not wanted.issubset(tables):
        Base.metadata.create_all(engine)
        tables = set(inspect(engine).get_table_names())
    inspector = inspect(engine)
    for name, table in Base.metadata.tables.items():
        if name not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(name)}
        missing_required = [
            column.name
            for column in table.columns
            if column.name not in existing and not column.nullable and not column.primary_key
        ]
        if missing_required and name in REFERENCE_TABLES:
            # These two tables only hold rows loaded from data/*.csv. A table
            # with another shape cannot serve them, so build it again and let
            # seed() fill it from the files.
            print(f"schema: rebuilding {name}, missing columns {missing_required}")
            table.drop(engine)
            table.create(engine)
            inspector = inspect(engine)
            continue
        for column in table.columns:
            if column.name in existing or not column.nullable:
                continue
            type_sql = column.type.compile(engine.dialect)
            print(f"schema: adding {name}.{column.name}")
            with engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE {name} ADD COLUMN {column.name} {type_sql}")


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
