# Installing this inside a bank

The service is built to sit in the bank's own network, on the bank's own PostgreSQL, next to
its card switch. Nothing calls out to the public internet, and no customer data leaves.

## What the bank needs

- A Linux host or container runtime, Python 3.11 or later.
- PostgreSQL 14 or later, reachable from the host.
- One address inside the bank's network, for example `cardwatch.internal`.
- A secret key: `SECRET_KEY`, 32 random bytes in hex.

## Install, in four steps

```
python3 -m venv /opt/cardwatch && . /opt/cardwatch/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql://user:pass@host:5432/cardwatch
export SECRET_KEY=$(python3 -c "import secrets;print(secrets.token_hex(32))")
python -m app.setup --bank "Example Microfinance Bank" --email ops@example.ng
```

`app.setup` creates the schema, then creates the bank and its first officer. It asks for the
password, and it refuses a weak one. Run it once.

## Sign in

Open the address and sign in with that officer's email and password. Every screen stays shut
until someone signs in, and the sign out button sits in the top bar.

A bank install is closed by itself: `APP_ENV=production` turns the sign in on. The public
demo is the exception, and it says so with `PUBLIC_DEMO=1`.

## Run it

```
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 4
```

Every officer signs in with that address. The first officer makes the others.

## The two-week pilot, in shadow mode

```
export SHADOW_MODE=1
```

In shadow mode the guard answers every charge and records what it would have refused, but it
blocks nothing. The bank sees the count before it changes anything. When the count is agreed,
remove the setting and the refusals begin.

## What to watch

- `/healthz` answers `{"status":"ok"}` when the process is up.
- `/v1/decisions` lists every decision with its reason codes.
- The number of `DECLINE` answers per day is the size of the problem the bank did not see.

## Backup and restore

The whole state is in PostgreSQL. `pg_dump cardwatch` is a complete backup; restore it into a
fresh database and start the service against it. The service holds nothing else.
