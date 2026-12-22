# CardWatch NG

I built CardWatch NG to stop card charges that no one agreed to, and to track card complaints against the CBN deadlines. It sits inside a bank's own network, in front of the card switch. It answers each charge with a decision and a named reason code.

## See it live

No install and no sign in. Open any page on a phone or a laptop:

- Front page: https://cardwatch-ng.vercel.app
- Dispute desk: https://cardwatch-ng.vercel.app/desk
- Authorisation guard: https://cardwatch-ng.vercel.app/guard
- Cards and notices: https://cardwatch-ng.vercel.app/cards
- My card, the card holder page: https://cardwatch-ng.vercel.app/mycard
- Evidence pack: https://cardwatch-ng.vercel.app/evidence
- Shadow pilot report: https://cardwatch-ng.vercel.app/shadow
- Sandbox: https://cardwatch-ng.vercel.app/sandbox
- Try your own card: https://cardwatch-ng.vercel.app/try
- Checks page: https://cardwatch-ng.vercel.app/audit
- One dispute: https://cardwatch-ng.vercel.app/dispute/NG-001

The API runs under `/v1` on the same address. The screens work in light and dark mode.

## What CardWatch does

- **Authorisation guard.** Every charge passes through one decision path. The guard checks the card, the merchant block lists, the card holder's notice, the mandate, the cap, the period count and the velocity counters. It approves or declines the charge and returns the reason codes it used.
- **Web purchase shield.** A card holder web payment needs a passed 3-D Secure check. A first web payment to a new merchant above 50,000 naira is declined. A card holder can block one merchant on one card while the card keeps working everywhere else.
- **Named debit notices.** A notice names the merchant and the exact amount before a saved card charge. A card holder can cancel it. The next charge from that merchant is then declined.
- **Cards page.** Banks and officers can add a card token, freeze a card, send a debit notice, cancel a debit notice, block one merchant on a card and cancel a mandate. Card numbers never enter the system.
- **Card holder self-service.** An officer makes a sign-in code for one card. The code is shown once and stored hashed. The card holder signs in on `/mycard` with the card token and the code. They see every pending notice, cancel one, freeze the card, block one merchant and read the last charges on the card.
- **Evidence pack.** `/evidence` builds one signed pack over every decision: totals, reason code counts, the chain walk, the row digest and the readiness checks. It downloads as a branded PDF for managers and auditors, a CSV with named sections for a spreadsheet, and a JSON machine check file for the verify box on the same page. The PDF explains every reason code in plain words, lists the merchants with the largest declined value, shows the integrity values and gives the steps to check the pack.
- **Shadow pilot report.** `/shadow` shows what the guard would have declined while `SHADOW_MODE` was on: the count, the naira value, the reason codes, the merchants and the cards. It downloads as a branded PDF and a CSV with named sections for a pilot review.
- **ISO 8583 adapter.** A card switch can send an ISO 8583 0100 request in hex. CardWatch returns a 0110 answer with response code `00` for approved or `05` for declined.
- **Dispute desk.** CardWatch measures documented complaints against the CBN acknowledgement, resolution and refund deadlines. Each case shows the deadline date, days remaining and whether the stage is met, late, overdue or open.
- **Shadow mode.** A bank can turn on `SHADOW_MODE` for a pilot. The guard records what it would decline, and lets every charge through.
- **Checks page.** CardWatch reads its own saved records and reports pass or fail: the decision hash chain holds, every decision has a fingerprint, every agreement keeps its accepted wording, and every card belongs to a bank.

## How the guard decides

The guard uses facts and named rules. It has no score and no model. A charge is checked in this order:

1. A failed 3-D Secure check is declined (`AUTH_FAILED` for `N`, `AUTH_NOT_ATTEMPTED` for `U`).
2. The amount must be 1,000,000 naira or less (`AMOUNT_OVER_LIMIT`).
3. The card token must exist and be active (`CARD_NOT_FOUND`, `CARD_FROZEN`).
4. The merchant must not be on the global block list or on the card's own block list (`MERCHANT_BLOCKED`).
5. A web card holder payment needs a passed 3-D Secure value (`SECOND_FACTOR_MISSING`). A first web payment above 50,000 naira to a new merchant is declined (`NEW_MERCHANT_LIMIT`).
6. Velocity counters check card testing (`SUSPECTED_CARD_TESTING`) and card holder velocity (`VELOCITY_EXCEEDED`).
7. A merchant-initiated charge needs a live mandate (`NO_MANDATE`, `MANDATE_CANCELLED`, `MANDATE_EXPIRED`).
8. A named notice, when one exists, must be active, match the exact amount and have been sent at least 24 hours before the charge (`NOTICE_CANCELLED`, `NOTICE_AMOUNT_MISMATCH`, `NOTICE_TOO_LATE`). Without a named notice, the mandate needs a consent record and a notice timestamp (`NOTICE_NOT_SENT`, `NO_CONSENT_RECORD`).
9. The amount must fit the mandate cap, and the period count must have room (`AMOUNT_OVER_CAP`, `FREQUENCY_EXCEEDED`).

The guard returns one of 20 reason codes: `NO_MANDATE`, `MANDATE_CANCELLED`, `MANDATE_EXPIRED`, `AMOUNT_OVER_CAP`, `AMOUNT_OVER_LIMIT`, `FREQUENCY_EXCEEDED`, `MERCHANT_BLOCKED`, `CARD_FROZEN`, `CARD_NOT_FOUND`, `NOTICE_NOT_SENT`, `NOTICE_TOO_LATE`, `NO_CONSENT_RECORD`, `AUTH_FAILED`, `AUTH_NOT_ATTEMPTED`, `SUSPECTED_CARD_TESTING`, `VELOCITY_EXCEEDED`, `SECOND_FACTOR_MISSING`, `NEW_MERCHANT_LIMIT`, `NOTICE_CANCELLED` and `NOTICE_AMOUNT_MISMATCH`.

### What happens when the counter store fails

Counters live in Redis or in the process. If the counter store is set but cannot be reached, the guard declines merchant-initiated charges with `VELOCITY_EXCEEDED` and records that the counter store was unavailable. Card holder charges still pass, with a note. A missed merchant charge costs a retry. A wrongly approved merchant charge moves money without a live mandate.

## The cards page

The cards page shows each card token, its last four digits, its state and its mandates. On each card an officer can:

- freeze the card
- send a named debit notice, with at least 24 hours of notice
- cancel a debit notice
- block one merchant on that card only

On each active mandate the officer can cancel the mandate. A new card can be added with its token, last four digits and an optional customer reference. The card number is never asked for or stored.

## ISO 8583 switch adapter

`app/iso8583.py` reads a tokenised 0100 request and returns a 0110 answer. The card token sits in field 2, the amount in kobo in field 4, the merchant id in field 42 and the second factor result in field 48. The full field map is in the module docstring. A bad or incomplete message gets a `422` and nothing is charged.

```bash
python3 scripts/switch_sim.py --key YOUR_KEY --url https://cardwatch-ng.vercel.app \
  --token tok_sandbox_4242 --merchant MRCH-STREAM --amount 2500 --mit MIT
```

## The dispute desk

`app/clock.py` measures three CBN deadlines for each documented case: acknowledgement, resolution and refund. Each stage is `met`, `late`, `overdue` or `open`, with its deadline date and the days remaining. A stage with no recorded date stays `open`.

The case data comes from published complaint reports, listed in `docs/sources.md`. The complaint figures come from published bank and CBN complaint tables. Each case links to its source.

## Sandbox and API

`/sandbox` issues an API key in one request, with no sign up and no email. The key is shown once and stored hashed. Use it as `X-API-Key` on `/v1/*`, or use a signed-in browser session. Each key is limited to 100 calls a minute. `/sandbox` also resets the demo cards and agreements.

Test cards on the hosted site:

- `tok_sandbox_4242`: active card with a live Stream NG mandate
- `tok_sandbox_1881`: active card for web shield, notice and card-rule tests
- `tok_sandbox_9090`: frozen card
- `tok_sandbox_5501`: card with a cancelled mandate
- `tok_sandbox_6600`: card with a mandate that has no notice
- `tok_sandbox_7312`: card with an expired mandate
- `tok_sandbox_0470`: card with a mandate to the blocked merchant `MRCH-BLOCKED`
- `tok_sandbox_3310`: active card with a two-charge monthly mandate

API endpoints:

| Method and path | What it does |
| --- | --- |
| `POST /v1/authorise` | Decide one card charge |
| `POST /v1/iso8583` | Decide one ISO 8583 0100 request and return a 0110 answer |
| `GET /v1/cards` | List card tokens and their mandates |
| `POST /v1/cards/{token}/freeze` | Freeze a card |
| `POST /v1/mandates` | Create a mandate with its accepted wording |
| `GET /v1/mandates` | List mandates |
| `POST /v1/mandates/{id}/cancel` | Cancel a mandate |
| `POST /v1/merchants/{merchant_id}/block` | Block a merchant for every card |
| `POST /v1/cards/{token}/merchants/{merchant_id}/block` | Block one merchant on one card |
| `POST /v1/notices` | Send a named debit notice |
| `GET /v1/notices` | List debit notices |
| `POST /v1/notices/{id}/cancel` | Cancel a debit notice |
| `GET /v1/decisions` | List decisions, newest first |
| `GET /v1/disputes` | List dispute cases with their clock status |
| `GET /v1/disputes/{case_id}` | Show one dispute with its deadlines and breaches |
| `GET /v1/disputes/{case_id}/letter` | Download the plain text complaint letter |
| `POST /v1/keys` | Issue a sandbox API key |

Amounts in API requests are in kobo. List endpoints take `limit` (1 to 200) and `offset` and return the total. A card charge above 1,000,000 naira is refused.

## The card holder page

1. On `/cards`, open "Give the card holder a sign-in code" on a card and press the button. The token and an 8 character code appear once.
2. The card holder opens `/mycard` and signs in with the token and the code.
3. The page shows the card state, pending debit notices, the last charges, and the merchants blocked on that card. A wrong token or code gets one answer: not correct.

The code is kept as a hash, so the database never gives it up. A new code replaces the old one. A holder cookie only opens the one card it was made for.

## Evidence pack and checks

The pack carries a signature over its own text and a digest over every decision row. The page checks an uploaded pack twice: the signature must match this install's key, and the saved decision rows must still produce the same digest. A changed field fails the signature. A changed decision row in the log fails the digest.

## Run it inside your network

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=postgresql://user:pass@host:5432/cardwatch
export SECRET_KEY=$(python3 -c "import secrets;print(secrets.token_hex(32))")
python -m app.setup --bank "Your Bank" --email ops@yourbank.ng
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

The setup command runs the migrations, makes your bank and its first officer, and loads the published dispute data. It asks for a password and refuses one shorter than 12 characters. Set `APP_ENV=production` so every screen asks for sign in. On a local test install, `python -m app.seed` loads the reference data and demo cards.

Main settings:

| Variable | Use |
| --- | --- |
| `SECRET_KEY` | Signs the session cookie. Set 32 random bytes in production. |
| `DATABASE_URL` | PostgreSQL address. Defaults to SQLite for local work. |
| `REDIS_URL` | Redis address for shared counters. Defaults to `memory://`. |
| `SHADOW_MODE` | Set to `1` to record declines and block nothing during a pilot. |
| `APP_ENV` | Set to `production` for an install that asks officers to sign in. |
| `PUBLIC_DEMO` | Set to `1` only for a public demo host. |
| `SESSION_HOURS` | Session length in hours. Defaults to 12. |

`.env.example` lists the local Docker settings.

## Tests and security checks

```bash
python -m pytest -q
sh tools/security_scan.sh
python3 scripts/attack_scan.py --base-url http://127.0.0.1:8000
python3 scripts/load_new.py --base-url http://127.0.0.1:8000 --concurrency 30 --seconds 15
python3 scripts/restore_drill.py --database sqlite:///./cardwatch.db
```

The test suite covers the guard rules, the web shield, debit notices, ISO 8583, the API, the screens, sign-in, bank isolation, the card holder page, the evidence pack, the shadow report and the page limits. CI runs the migrations and the full suite against PostgreSQL and Redis. `tools/security_scan.sh` runs bandit and the OSV dependency check.

`scripts/attack_scan.py` sends hostile requests to a running host: no key, wrong key, bad form token, injection payloads, a forged holder cookie, hidden paths, wrong methods, bad amounts, a changed evidence pack. `scripts/load_new.py` loads the newer endpoints. `scripts/restore_drill.py` backs up a SQLite database with the engine's own backup call, restores it over the live file, and checks the decision count, the card count, the chain and the readiness checks against the state before the drill.

## Limits

- CardWatch stores card tokens and last four digits. It never stores a full card number.
- The hosted demo can be changed by any visitor. Use `/sandbox` to reset the demo cards.
- On the hosted demo, velocity counters live in the server process. A restart clears the counter windows. Database records stay.
- The guard is deterministic. It has no machine learning model and no risk score.
- The decision log uses a hash chain. The hash chain proves that a saved row was changed. It does not replace a bank's own sign-off or an outside security review.

## Contact

I am Awoyo Emmanuel Ifeoluwa. I build payment security and newsroom software.

- GitHub: [@Ifenuel](https://github.com/Ifenuel)
- LinkedIn: [awoyo-emmanuel-04096b190](https://www.linkedin.com/in/awoyo-emmanuel-04096b190)
