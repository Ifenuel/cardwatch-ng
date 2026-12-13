# Changelog

## Unreleased

- Serve a static front page on `/` and the app on `/desk`, `/dispute/{id}`,
  `/guard`, `/cards` and `/sandbox`.
- Run on Vercel with SQLite in `/tmp`, seeded from the two CSV files when
  `DATABASE_URL` is not set.
- Add the README, the problem statement, the design, the threat model, the test
  plan, the runbook and the demo script.

## 1.0.0

- Authorisation guard with mandate registry, merchant block list, card freeze and
  eleven named reason codes.
- Fail-closed behaviour when the counter store is unavailable.
- CBN dispute clock over 13 documented cases with acknowledgement, resolution and
  refund stages.
- Server rendered desk, dispute, guard, cards and sandbox screens.
- `/v1` API with sandbox keys issued without sign up.
- Synthetic lab, load test and counter-outage test.
- 55 tests, CI on Postgres 16 and Redis 7.
