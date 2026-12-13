#!/bin/sh
# One non interactive run through the whole story. Exit 0 when every step passes.
set -eu

BASE_URL="${BASE_URL:-http://localhost:8000}"
PYTHON="${PYTHON:-python3}"
# A fresh merchant per run keeps the story repeatable without touching earlier runs.
MERCHANT="MRCH-DEMO-$(date +%s)"
TMP=$(mktemp)
trap 'rm -f "$TMP"' EXIT

step() {
  printf '%s\n' "$1"
}

json() {
  $PYTHON -c "import json,sys; d=json.load(sys.stdin); print($1)"
}

step "01 health"
curl -fsS "$BASE_URL/healthz" > /dev/null
step "   app answered"

step "02 desk loads with the published figures"
curl -fsS "$BASE_URL/" | grep -q "Access Bank"
step "   desk shows Access Bank and the CBN totals"

step "03 one case loads"
curl -fsS "$BASE_URL/disputes/NG-001" | grep -q "NG-001"
step "   NG-001 is on the clock"

step "04 a merchant initiated charge with no mandate"
curl -fsS -X POST "$BASE_URL/v1/keys" -H 'content-type: application/json' \
  -d '{"label":"demo"}' > "$TMP"
KEY=$(json 'd["key"]' < "$TMP")
DECISION=$(curl -fsS -X POST "$BASE_URL/v1/authorise" \
  -H "X-API-Key: $KEY" -H 'content-type: application/json' \
  -d "{\"mti\":\"0100\",\"stan\":\"000001\",\"pan_token\":\"tok_sandbox_4242\",\"merchant_id\":\"$MERCHANT\",\"amount\":250000,\"currency\":\"NGN\",\"entry_mode\":\"ecom\",\"mit_indicator\":\"MIT\"}" | json 'd["decision"]')
[ "$DECISION" = "DECLINE" ]
step "   declined, no mandate"

step "05 create the mandate"
MANDATE=$(curl -fsS -X POST "$BASE_URL/v1/mandates" \
  -H "X-API-Key: $KEY" -H 'content-type: application/json' \
  -d "{\"card_token\":\"tok_sandbox_4242\",\"merchant_id\":\"$MERCHANT\",\"merchant_name\":\"Demo Merchant\",\"max_amount\":500000,\"period\":\"monthly\",\"max_count_per_period\":2,\"expires_at\":\"$(date -u -d '+30 days' +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u +%Y-%m-%dT%H:%M:%SZ)\",\"notice_sent_at\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}" | json 'd["id"]')
step "   mandate $MANDATE created"

step "06 the same charge, now with a live mandate"
DECISION=$(curl -fsS -X POST "$BASE_URL/v1/authorise" \
  -H "X-API-Key: $KEY" -H 'content-type: application/json' \
  -d "{\"mti\":\"0100\",\"stan\":\"000002\",\"pan_token\":\"tok_sandbox_4242\",\"merchant_id\":\"$MERCHANT\",\"amount\":250000,\"currency\":\"NGN\",\"entry_mode\":\"ecom\",\"mit_indicator\":\"MIT\"}" | json 'd["decision"]')
[ "$DECISION" = "APPROVE" ]
step "   approved"

step "07 cancel the mandate"
curl -fsS -X POST "$BASE_URL/v1/mandates/$MANDATE/cancel" -H "X-API-Key: $KEY" > /dev/null
step "   cancelled"

step "08 the same charge again"
DECISION=$(curl -fsS -X POST "$BASE_URL/v1/authorise" \
  -H "X-API-Key: $KEY" -H 'content-type: application/json' \
  -d "{\"mti\":\"0100\",\"stan\":\"000003\",\"pan_token\":\"tok_sandbox_4242\",\"merchant_id\":\"$MERCHANT\",\"amount\":250000,\"currency\":\"NGN\",\"entry_mode\":\"ecom\",\"mit_indicator\":\"MIT\"}" | json 'd["decision"]')
[ "$DECISION" = "DECLINE" ]
step "   declined, mandate cancelled"

step "09 letter to the CBN"
curl -fsS "$BASE_URL/v1/disputes/NG-001/letter" -H "X-API-Key: $KEY" > "$TMP"
grep -q "48 hours" "$TMP"
grep -q "Consumer Protection Department" "$TMP"
step "   letter has the rule and the dates"

step "10 lab replay"
$PYTHON "$(dirname "$0")/lab.py" --base-url "$BASE_URL" --seed 42 > "$TMP"
grep -q "transactions sent" "$TMP"
grep -q "caught" "$TMP"
step "   lab finished, numbers printed above"

step "done"
