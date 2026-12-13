# Runbook

## Run it locally

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=sqlite:///./cardwatch.db
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 3000
```

Set `SECRET_KEY` in the environment first; see `.env.example`. Open `/desk`. The API is
under `/v1`. `REDIS_URL=memory://` uses an in-process counter store; point it at Redis
when one is running for the real path.

With Docker, run `docker compose up --build`. That starts Postgres, Redis and the app.

## Environment

| Variable | Needed | Default |
| --- | --- | --- |
| `SECRET_KEY` | yes | none. The app refuses to start without it in production. |
| `DATABASE_URL` | no | SQLite in the working directory, or `/tmp/cardwatch.db` on Vercel |
| `REDIS_URL` | no | in-process store |
| `SEED_ON_START` | no | on when no `DATABASE_URL` is set |

## Deploy

The app runs as one Vercel project. `index.html` is served on `/`; every other path goes
to `api/index.py`, which is the FastAPI app.

1. Push to `main`. Vercel builds the project from the branch.
2. The Python builder installs `requirements.txt` from the repository root and from
   `api/`. Both must list the same pins.
3. When `DATABASE_URL` is not set the function uses SQLite in `/tmp` and seeds it from
   `data/cases.csv` and `data/bank-redress.csv` on the first request.

All of these paths must answer 200 after a deploy: `/`, `/desk`, `/guard`, `/cards`,
`/sandbox` and `/dispute/NG-001`. A 500 with `No module named` in the function log means
the dependency list did not install; check `api/requirements.txt` exists and is in sync
with `requirements.txt`.
