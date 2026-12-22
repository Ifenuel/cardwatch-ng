# Design

Two parts, one process: a decision path for card authorisations and a measurement path
for disputes. Neither calls the other.

## Architecture

```
                       +-----------------------------+
  card switch  ----->  |  POST /v1/authorise         |
  (or /guard form)     |  app/api.py, app/screens.py |
                       +--------------+--------------+
                                      |
                                      v
                       +-----------------------------+
                       |  app/guard.py               |
                       |  decide(charge)             |
                       |  card -> merchant -> notice |
                       |  -> mandate -> cap -> count |
                       |  -> card testing            |
                       +------+-------------+--------+
                              |             |
                    reads     |             |  counters
                              v             v
                       +------------+  +----------------------+
                       | Postgres   |  | Redis, or in-process |
                       | or SQLite  |  | store (memory://)    |
                       | card,      |  | card and merchant    |
                       | mandate,   |  | windows              |
                       | decision,  |  +----------------------+
                       | block list |
                       +------------+

  case CSV  --->  app/seed.py  --->  case and complaint rows
                                          |
                                          v
                       +-----------------------------+
                       |  app/clock.py               |
                       |  assess(case)               |
                       |  ack / resolve / refund     |
                       +--------------+--------------+
                                      |
                                      v
                       +-----------------------------+
                       |  /desk, /dispute/{id}       |
                       |  server rendered HTML       |
                       +-----------------------------+
```

## Request path

1. The charge arrives with a card token, a merchant id, an amount in kobo and an MTI
   indicator that says who started it (MIT merchant, CIT cardholder).
2. The guard loads the card, the merchant block list, the mandate for that card and
   merchant, and the counters for the card and for the merchant across distinct cards.
3. It returns approve or decline, with one or more reason codes, the matched mandate and
   the decision latency.
4. The decision is written to `decision_log` before the response leaves. A decline that
   is not recorded cannot be explained later.

## Decisions and why

**Rules, not a model.** A decline has to be explainable to a cardholder and to a
reviewer. A score cannot do that. Every rule names itself: `NO_MANDATE`, `AMOUNT_OVER_CAP`,
`SUSPECTED_CARD_TESTING`, and so on.

**Fail closed on merchant charges only.** When the counter store is down the guard cannot
know whether the mandate cap was already used. For a merchant charge it declines
(`VELOCITY_EXCEEDED`). For a cardholder charge it approves, because the cardholder is
present and the charge is what they asked for. The full reasoning is in README.md.

**The mandate is the source of truth.** Card status and merchant block are checked too,
but the amount cap and the period count come from the mandate, so cancelling a mandate
stops future merchant charges without touching the card.

**Card testing is a merchant-level rule.** Six or more distinct cards at one merchant in
ten minutes, each at or below 100 naira, is a card-testing pattern. It is checked before
the per-card velocity so that a run across many cards is caught once.

**One clock, three stages.** Acknowledgement, resolution and refund each have their own
deadline. A case can be late on one and open on another. Reporting one overall number
would hide that.

**Server rendered HTML.** No build step, no client framework, no JavaScript needed for
the core screens. It keeps the app small and makes every screen readable as HTML.

## Card holder page, evidence pack and shadow report

- `/mycard` is a separate sign in: card token plus an 8 character code the officer makes on `/cards`. Only the code hash is stored. The holder cookie is a signed card token, so it opens one card only. A holder can cancel a named notice, freeze the card, block one merchant and read the last charges. Each action changes the same rows the guard reads, so the next charge sees it.
- `/evidence` builds a pack from the saved rows: totals, reason code counts, the chain walk, a digest over every decision row and the readiness checks. The pack is signed with HMAC over its canonical JSON. `/evidence/verify` checks the signature and rebuilds the row digest from the database.
- `/shadow` reads the rows the guard saved with decision `SHADOW` while `SHADOW_MODE` was on. It groups them by reason code, merchant and card, and exports CSV.
- `CardToken.holder_code_hash` is the only new column (migration 0010).

## Data

- `data/cases.csv` documented disputes, one row per case.
- `data/bank-redress.csv` bank complaint and refund figures from audited statements.
- `app/seed.py` loads both, idempotently, and builds cards and mandates for the demo.

## Deployment

One Vercel project. `index.html` is a static front page on `/`. Everything else goes to
`api/index.py`, a FastAPI app. When `DATABASE_URL` is not set the app uses SQLite in
`/tmp` and seeds itself from the CSV files on the first request. Postgres and Redis are
used in `docker-compose.yml` and in CI.
