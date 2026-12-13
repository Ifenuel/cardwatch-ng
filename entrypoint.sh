#!/bin/sh
set -e

echo "waiting for database"
python - <<'PY'
import time
from sqlalchemy import create_engine, text
from app.config import get_settings

url = get_settings().database_url
for attempt in range(40):
    try:
        engine = create_engine(url)
        with engine.connect() as conn:
            conn.execute(text("select 1"))
        print("database is up")
        break
    except Exception as exc:
        print("waiting:", type(exc).__name__)
        time.sleep(2)
else:
    raise SystemExit("database did not come up")
PY

alembic upgrade head
python -m app.seed
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
