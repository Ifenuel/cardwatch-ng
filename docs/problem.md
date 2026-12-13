# The problem

Nigerian cardholders lose money twice: once when a charge goes through without a live
mandate, and again while a dispute sits in a queue.

## Saved cards are charged without a live mandate

A cardholder agrees to one charge, or to a monthly subscription, and the merchant keeps
charging. The cardholder cancels, or the mandate expires, and the charges continue. The
bank switch sees a merchant-initiated charge with a valid card and approves it. Nothing
in that path checks whether the cardholder still agrees.

The cost is not only the money. Each disputed charge costs the cardholder a complaint, a
letter and weeks of waiting. Many give up. A charge of a few hundred naira is not worth
the effort, which is exactly why it is repeated.

## Disputes have deadlines that nobody measures

The CBN sets timelines for acknowledging a complaint, resolving it and refunding the
cardholder. The rules are published. The measurement is not: a cardholder cannot see
whether their bank is inside the deadline, and the bank has no reason to say.

## Who has this problem

- Cardholders who cannot tell whether a saved card charge was authorised.
- Issuers who approve merchant charges with no mandate check and pay for the disputes
  afterwards.
- Reviewers and regulators who need a measurement of the deadlines, not a promise.

## What this project does about it

1. A guard in front of the switch that approves a merchant charge only when a live
   mandate covers that card and merchant, the amount is inside the cap and the count is
   inside the period limit. Every decline carries a named reason code.
2. A clock that measures each documented dispute against the CBN deadlines and shows
   the result, including the cases where the bank was late.

## What it does not do

- It does not move money. It decides and records.
- It does not score fraud. Rules are readable and each one explains itself.
- It does not store card numbers. Tokens and last four digits only.
- It does not chase banks. It measures the published record.
