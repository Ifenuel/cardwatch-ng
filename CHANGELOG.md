# Changelog

## Unreleased

- Refuse a charge when the issuer's 3-D Secure step failed or never ran, with two
  new reason codes: `AUTH_FAILED` and `AUTH_NOT_ATTEMPTED`.
- Refuse a repeat charge when the notice went out less than 24 hours before it,
  and refuse any charge against a mandate with no record of the agreed wording.
- Sign the decision log: each decision carries a hash of the one before it, and
  `/audit` walks the chain and shows the result.
- Sign an officer in, keep each bank's rows to that bank, and add `/install`: the
  steps a bank follows to run this inside its own network.
- Add an add-a-card form on `/cards`, and give a visitor's test card a random token
  with no digit of the number kept.
- Put the film at the top of the front page, and replace the phone menu with a
  panel that does not overflow at 390px.
- List the security tools and what each run found, so a reviewer can repeat it.

## 1.0.0

- Authorisation guard with mandate registry, merchant block list, card freeze and
  eleven named reason codes.
- Fail-closed behaviour when the counter store is unavailable.
- CBN dispute clock over 13 documented cases with acknowledgement, resolution and
  refund stages.
- Server rendered desk, dispute, guard, cards and sandbox screens.
- `/v1` API with sandbox keys issued without sign up.
- Serve a static front page on `/` and the app on `/desk`, `/dispute/{id}`,
  `/guard`, `/cards` and `/sandbox`.
- Run on Vercel with SQLite in `/tmp`, seeded from the two CSV files when
  `DATABASE_URL` is not set.
- Add the README, the problem statement, the design, the threat model, the test
  plan, the runbook and the demo script.
