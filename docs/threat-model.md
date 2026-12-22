# Threat model

What is protected: the decision to move money, the mandate record and the cardholder data
that reaches the guard.

## Assets

- the approve or decline decision on a card charge
- the mandate registry: cap, period, count, status
- card tokens and last four digits
- API keys
- the dispute record and its deadlines

## Threats and controls

### 1. Merchant charges a card with no live mandate

Control: `NO_MANDATE`, `MANDATE_CANCELLED`, `MANDATE_EXPIRED`. The guard looks up a
mandate by card and merchant. No match, no charge. A cancelled or expired mandate stops
future charges without touching the card itself.

### 2. Merchant charges more than the cardholder agreed to

Control: `AMOUNT_OVER_CAP` against the mandate cap in kobo, and `FREQUENCY_EXCEEDED`
against the count for the mandate period. Both are checked per charge, not per batch.

### 3. Card testing before a larger fraud run

Control: `SUSPECTED_CARD_TESTING`, six or more distinct cards at one merchant in ten
minutes with each amount at or below 100 naira. Counters are per merchant, so a run
spread across cards still trips the rule.

### 4. Stolen card used by the cardholder channel

Control: `VELOCITY_EXCEEDED`, five cardholder charges per card in ten minutes, plus
`CARD_FROZEN` and `MERCHANT_BLOCKED`. A frozen card is refused before any mandate lookup.

### 5. Counter store tampering or outage

Control: the guard fails closed for merchant charges when counters cannot be read. It
never treats a failed read as zero usage. The trade-off, false declines, is documented in
README.md rather than hidden.

### 6. Card number exposure

Control: no card number is stored or logged. The guard works with a token and the last
four digits. The screen and the API accept only the token.

### 7. API key theft

Control: keys are issued in the sandbox with no email and stored hashed, not in clear.
A leaked key is revocable without touching the data. Keys are bearer tokens over TLS only.

### 8. Replay of a charge

Control: the same charge arriving twice is counted twice against the mandate period
limit, so a replay trips `FREQUENCY_EXCEEDED` unless the mandate allows the count. Every
decision is logged with its inputs for after-the-fact review.

### 9. Forged session cookie

Control: the session cookie is signed with `SECRET_KEY` and checked on every request. A
cookie that does not verify is replaced, not trusted.

### 10. Dispute record manipulated

Control: case rows are loaded from CSV files in the repository, not from user input. The
clock reads dates and reports them; it does not accept a date from the screen.

### 11. Another person uses the card holder page

Control: the page needs the card token and a code the officer made, shown once and stored
hashed. A wrong token or code gets the same answer after a short delay. The holder cookie
is a signed card token, so it cannot carry over to another card, and every holder action
checks that the notice or card belongs to that token. A new code replaces the old one.

### 12. Evidence pack edited, or a decision row changed after the pack

Control: the pack carries an HMAC signature over its canonical text and a SHA-256 digest
over every decision row. The check page verifies the signature with the install key and
rebuilds the digest from the saved rows. A changed field fails the signature. A changed
row, removed row or reordered row fails the digest. The hash chain on `/audit` catches a
changed row as well.

### 13. Shadow report read as if it blocked charges

Control: the report states whether shadow mode is on now and counts only rows saved with
decision `SHADOW`. The guard answers approve to the caller in shadow mode and saves the
would-be decline with its reason codes, so the report never claims a charge was stopped.

## Out of scope

- Card network rules and issuer certification.
- Chargeback arbitration with the scheme.
- Physical card security and PIN handling.
- Denial of service at the network edge. Vercel provides the front door; the app does not
  rate limit by IP.

## Residual risk

- A merchant that stays under the cap and inside the count can still charge a cardholder
  who forgot the mandate. The notice record (`NOTICE_NOT_SENT`) is the only control there.
- The hosted demo keeps data in `/tmp`, so it is not durable and not a place for real data.
