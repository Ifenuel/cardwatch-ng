# CardWatch NG

A mandate-based authorisation guard and a CBN dispute clock for Nigerian card payments.

A saved card charge needs a live mandate. A disputed charge has a deadline. CardWatch
does both: it decides card authorisations with named reason codes, and it measures
documented disputes against the CBN timelines.

## See it live

No install and no sign in. Open one of these on a phone or a laptop:

- Front page: https://cardwatch-ng.vercel.app
- Dispute desk: https://cardwatch-ng.vercel.app/desk
- Authorisation guard: https://cardwatch-ng.vercel.app/guard
- Cards: https://cardwatch-ng.vercel.app/cards
- Sandbox: https://cardwatch-ng.vercel.app/sandbox
- One dispute: https://cardwatch-ng.vercel.app/dispute/NG-001

The API is under `/v1` on the same host. Light and dark are both supported.

## Status

| Area | State |
| --- | --- |
| Authorisation guard | Working. 20 reason codes, mandate registry, velocity counters, merchant block list, per-card merchant block, card freeze. |
| Web purchase shield | Working. Web cardholder charges need a fresh bank check (3-D Secure), and a first online payment to a new merchant above 50,000 naira is declined (`SECOND_FACTOR_MISSING`, `NEW_MERCHANT_LIMIT`). |
| Debit notices | Working. A named notice fixes the merchant, amount and due date at least 24 hours before a saved card charge. A card holder can cancel it in one tap (`NOTICE_CANCELLED`, `NOTICE_AMOUNT_MISMATCH`, `NOTICE_TOO_LATE`). |
| ISO 8583 adapter | Working. A tokenised 0100 request is read into a charge and the decision is returned as a 0110 with response code 00 or 05. `scripts/switch_sim.py` sends one. |
| Fail-closed behaviour | Working. Counter store unavailable means merchant charges are declined; cardholder charges still go through. |
| CBN dispute clock | Working. 13 documented cases, deadline assessment for acknowledgement, resolution and refund. |
| Screens | Working. Desk, dispute, guard, cards and sandbox. Server rendered, no front end framework. |
| API | Working. `/v1/authorise`, `/v1/iso8583`, `/v1/cards`, `/v1/mandates`, `/v1/notices`, `/v1/decisions`, `/v1/disputes`, `/v1/keys`. |
| Sandbox keys | Working. A key is issued without sign up or email. |
| Tests | 164 tests pass locally. CI runs the same suite on Postgres and Redis. |
| Hosted database | Postgres. The schema comes from the migration and the rows from `data/cases.csv` and `data/bank-redress.csv`. A freeze or a new mandate survives a restart. |
| Postgres and Redis | Postgres runs the hosted demo and CI. Redis is supported in `docker-compose.yml` and CI; the hosted demo keeps its counters in the process. |

## Run the system yourself

The live site above needs none of this. These steps are for a team that runs the service on its own hardware.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 3000
```

Uvicorn prints the address it is listening on. Add `/desk` to that address to open the desk, and `/v1` to reach the API.

Environment variables are listed in `.env.example`. The service needs only `SECRET_KEY`;
`DATABASE_URL` defaults to SQLite and `REDIS_URL` defaults to an in-process counter store.

## The guard

A charge is declined, or approved, on facts, not on a score:

- card exists and is not frozen (`CARD_NOT_FOUND`, `CARD_FROZEN`)
- merchant is not on the global block list or the card's own block list (`MERCHANT_BLOCKED`)
- a web cardholder charge carries a passed bank check (`SECOND_FACTOR_MISSING`, `AUTH_FAILED`, `AUTH_NOT_ATTEMPTED`)
- a first online payment to a new merchant stays within 50,000 naira (`NEW_MERCHANT_LIMIT`)
- cardholder notice was sent before the first merchant charge (`NOTICE_NOT_SENT`)
- a live mandate exists for the card and merchant (`NO_MANDATE`, `MANDATE_CANCELLED`, `MANDATE_EXPIRED`)
- the amount is within the mandate cap (`AMOUNT_OVER_CAP`)
- the count is within the mandate period limit (`FREQUENCY_EXCEEDED`)
- a named debit notice, when one exists, matches the exact amount, is at least 24 hours old and was not cancelled (`NOTICE_CANCELLED`, `NOTICE_AMOUNT_MISMATCH`, `NOTICE_TOO_LATE`)
- the card is not being tested: six or more distinct cards at one merchant in ten minutes, each at or below 100 naira (`SUSPECTED_CARD_TESTING`)
- cardholder charges stay under five per ten minutes (`VELOCITY_EXCEEDED`)

Velocity applies to cardholder-initiated charges only. A merchant charge already has a
mandate cap and a period limit, so a second counter would decline legitimate repeats.

### Why it fails closed

When the counter store cannot be reached the guard declines merchant-initiated charges
and approves cardholder-initiated ones. The asymmetry is deliberate:

- a missed merchant charge costs an apology and a retry;
- a wrongly approved merchant charge is money moved without a live mandate, and the
  cardholder has to dispute it.

A missing counter is not evidence of fraud, but it removes the only check that would
catch a repeat charge against the mandate cap, so the safe answer is decline. The
trade-off is false declines during a counter outage. That cost is stated, not hidden.

## ISO 8583 switch adapter

A card switch sends a message, not JSON. `app/iso8583.py` reads a tokenised 0100
request and returns a 0110 answer with response code `00` for approved or `05` for
declined. The card token sits in field 2, the amount in kobo in field 4, the merchant
id in field 42 and the second factor result in field 48. The full field map is in the
module docstring. A bad or incomplete message is refused with `422` and nothing is
charged.

```bash
python3 scripts/switch_sim.py --key YOUR_KEY --url https://cardwatch-ng.vercel.app \
  --token tok_sandbox_4242 --merchant MRCH-STREAM --amount 2500 --mit MIT
```

## The dispute clock

`app/clock.py` measures three CBN deadlines per case: acknowledgement, resolution and
refund. Each is reported as `met`, `late`, `overdue` or `open`, next to the deadline date
and the days remaining. Nothing is inferred: a stage with no recorded date stays `open`.

Case data comes from published sources, listed in `docs/sources.md`.

## Sandbox

`/sandbox` issues an API key in one request. No sign up, no email. Use it as a bearer
token against `/v1/*`. Keys are stored hashed.

## Docs

`docs/problem.md`, `docs/design.md`, `docs/threat-model.md`, `docs/test-plan.md`,
`docs/runbook.md`, `docs/demo-script.md` and `docs/sources.md`.

## Page sizes

Every list has a hard cap, so a page stays the same size when the database is large.
Each list endpoint takes `limit` and `offset` and returns the total, so a client can page.

| List | Cap | Default |
| --- | --- | --- |
| `/v1/cards` | 200 | 50 |
| `/v1/mandates` | 200 | 50 |
| `/v1/decisions` | 200 | 50 |
| `/v1/disputes` | 200 | 50 |
| `/cards` page | 24 cards, 8 mandates per card | page 1 |
| `/guard` page | 200 cards, 20 mandates, 8 decisions | - |

A `limit` above the cap or below 1 is refused with `422`, not silently clamped. The screens
say how many records are held, so a short list is never mistaken for the whole list.

## Limits

- No card numbers are stored. Tokens and last four digits only.
- Counters live in the process on the hosted demo, so a velocity window starts again when the server restarts. The database state itself is durable.
- Every secret is an environment variable. No connection string and no key is in the repository.
- Fraud rules are deterministic. There is no model and no score.
