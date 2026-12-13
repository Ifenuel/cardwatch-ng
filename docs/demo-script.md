# Demo script

A five minute walkthrough on the live app.

## 1. The desk

Open `/desk`. The top row shows the bank figures from the audited statements next to the
CBN clock. Below it, the breaches: the cases where a bank missed a deadline.

Say: the case rows come from published sources. Nothing here is estimated.

## 2. One dispute

Open a case from the list, or `/dispute/NG-001`. Three stages, each with its deadline and
its state: acknowledgement, resolution, refund. A stage with no date stays open rather
than being counted as met.

Say: a case can be late on one stage and open on another. One number would hide that.

## 3. The guard

Open `/guard`. Pick a card and a merchant that has a mandate, send 2,500 naira. Approved,
with the matched mandate.

Then send 250,000 naira. Declined, `AMOUNT_OVER_CAP`.

Then cancel the mandate and send 2,500 again. Declined, `MANDATE_CANCELLED`.

Say: every decline carries the reason. No score, no black box.

## 4. Card testing

Send six charges from six different cards at the same merchant, each 50 naira. The sixth
is declined with `SUSPECTED_CARD_TESTING`.

Say: the rule is per merchant, so a run across many cards is caught once.

## 5. Cards

Open `/cards`. Freeze a card, then send a charge from it. Declined, `CARD_FROZEN`,
before any mandate lookup.

## 6. Sandbox

Open `/sandbox`. Issue a key. No sign up, no email. Use it against `/v1/authorise`.

## 7. What is not shown

The hosted demo runs on SQLite in `/tmp`, so a cold start reseeds it. It is a demo, not a
production issuer integration. The fail-closed behaviour and the load numbers are in the
README.
