# Test plan

Run everything with:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=sqlite:///./test.db SECRET_KEY=test REDIS_URL=memory://
alembic upgrade head
python -m app.seed
pytest -q
```

The suite has 55 tests. It runs in about two seconds on SQLite and in CI on Postgres 16
with Redis 7.

## What is covered

### The clock (`tests/test_clock.py`)

- a case inside every deadline is `met`
- a case past the acknowledgement deadline without an acknowledgement is `overdue`
- a case acknowledged late but resolved inside the next deadline reports mixed stages
- a case with no recorded dates stays `open`, never `met`
- boundary days: the day of the deadline counts as inside it
- a refund recorded after resolution uses the refund deadline, not the resolution one

### The guard (`tests/test_guard.py`)

- approval with a live mandate inside the cap
- `NO_MANDATE` for a merchant charge with no mandate row
- `MANDATE_CANCELLED` and `MANDATE_EXPIRED`
- `AMOUNT_OVER_CAP` at one kobo over the cap, and approval exactly at the cap
- `FREQUENCY_EXCEEDED` at the period count, and approval at one under it
- `MERCHANT_BLOCKED`, `CARD_FROZEN`, `CARD_NOT_FOUND`
- `NOTICE_NOT_SENT` when the first merchant charge comes before the notice
- `SUSPECTED_CARD_TESTING` at the sixth distinct card at one merchant in the window
- `VELOCITY_EXCEEDED` for cardholder charges past five in ten minutes, and no velocity
  rule applied to merchant charges
- an approved decision is written to the decision log with a latency

### The counter store (`tests/test_guard.py`)

- with Redis reachable, merchant charges are approved inside the mandate
- with Redis down, a merchant charge is declined with `VELOCITY_EXCEEDED` and a
  cardholder charge is approved
- when the store comes back, the next merchant charge is approved again

### The API and the data (`tests/test_api.py`, `tests/test_data_and_screens.py`)

- a sandbox key is issued without email and accepted as a bearer token
- a request with no key, or a bad key, is refused
- `/v1/authorise` returns the decision, reason codes and the matched mandate
- a card can be frozen over the API, and a mandate cancelled
- both CSV files load without error and the case ids in `data/cases.csv` are unique
- every case in the CSV has a row on the desk and a page on `/disputes/{id}`
- the desk, guard, cards and sandbox screens return 200 and contain their headings
- an unknown case id returns 404, not a 500

## Outside the suite

- `scripts/lab.py` replays 242 synthetic charges and prints caught, missed and false
  declines. Last run: 26 of 36 caught, 0 false declines.
- `scripts/load.py` drives concurrent requests and prints throughput and latency.
- `scripts/failure_test.py` stops the counter store and checks the fail-closed paths
  against a running app.

## Not covered

- No browser automation in CI. The screens are checked as HTML responses, and were
  checked by hand at 375 and 1280 pixels wide.
- No test for a very large mandate count or for clock changes across time zones beyond
  the UTC normalisation helper.
- No load test in CI; it is a manual script because one SQLite writer makes the numbers
  machine dependent.
