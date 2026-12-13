"""Rule engine.

Every rule is a small function over the transaction plus the counters.
Rules return a named reason code. The score is the sum of the weights,
capped at 100, and anything at or above the threshold becomes an alert.
"""
from __future__ import annotations

from statistics import mean, pstdev

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from .models import Alert, CardAuthorisation
from .timeutil import utcnow
from .velocity import get_store

# Weights are in points. A rule that alone can flag sits at the threshold.
WEIGHTS = {
    "VELOCITY_CARD_TOKEN": 25,
    "VELOCITY_DEVICE": 20,
    "VELOCITY_IP": 15,
    "VELOCITY_MERCHANT": 15,
    "AMOUNT_OUTLIER": 25,
    "MANY_CARDS_ONE_DEVICE": 45,
    "MERCHANT_CARD_SPREAD": 45,
    "HIGH_RISK_COUNTRY_WEB": 30,
    "THREE_DS_DOWNGRADE_HIGH_AMOUNT": 40,
    "REPEAT_AMOUNT_SAME_MERCHANT": 40,
}

THRESHOLD = 40
HIGH_RISK_COUNTRIES = {"RU", "UA", "US", "GB", "CN", "TR", "BR", "VN", "ID", "PH", "IN"}
HIGH_AMOUNT_KOBO = 200_000_00
THREE_DS_RISK_STATES = {"attempted", "downgraded", "failed"}
SMALL_AMOUNT_KOBO = 30_000

# Windows in seconds.
CARD_WINDOW = 600
DEVICE_WINDOW = 600
IP_WINDOW = 600
MERCHANT_WINDOW = 600
DEVICE_CARD_WINDOW = 86_400
MERCHANT_CARD_WINDOW = 3_600
REPEAT_WINDOW = 21_600


class Detector:
    def __init__(self, db: Session, store=None) -> None:
        self.db = db
        self.store = store or get_store()

    def score(self, txn: CardAuthorisation) -> list[str]:
        reasons: list[str] = []
        now = txn.authorised_at.timestamp()
        card_key = txn.card_token
        device_key = txn.device_id
        merchant_key = txn.merchant_id

        # Velocity. One counter per entity, all in shared windows.
        if self.store.hit(f"card:{card_key}", CARD_WINDOW, now) >= 6:
            reasons.append("VELOCITY_CARD_TOKEN")
        if self.store.hit(f"device:{device_key}", DEVICE_WINDOW, now) >= 8:
            reasons.append("VELOCITY_DEVICE")
        if self.store.hit(f"ip:{txn.ip}", IP_WINDOW, now) >= 12:
            reasons.append("VELOCITY_IP")
        if self.store.hit(f"merchant:{merchant_key}", MERCHANT_WINDOW, now) >= 30:
            reasons.append("VELOCITY_MERCHANT")

        # Cards seen from one device, and cards seen at one merchant.
        if self.store.distinct(f"device-cards:{device_key}", card_key, DEVICE_CARD_WINDOW, now) >= 4:
            reasons.append("MANY_CARDS_ONE_DEVICE")
        if self.store.distinct(f"merchant-cards:{merchant_key}", card_key, MERCHANT_CARD_WINDOW, now) >= 8:
            reasons.append("MERCHANT_CARD_SPREAD")

        # Amount against this card's own history.
        history = self._card_amounts(txn)
        if len(history) >= 5:
            average = mean(history)
            spread = pstdev(history)
            if txn.amount_kobo > average + 3 * spread and txn.amount_kobo > average * 2:
                reasons.append("AMOUNT_OUTLIER")

        # A foreign country on a web payment is not normal for these customers.
        if txn.channel == "web" and txn.country in HIGH_RISK_COUNTRIES:
            reasons.append("HIGH_RISK_COUNTRY_WEB")

        # Authentication was tried, then dropped, and the payment still went through.
        if (
            txn.three_ds_status in THREE_DS_RISK_STATES
            and txn.response_code == "00"
            and txn.amount_kobo >= HIGH_AMOUNT_KOBO
        ):
            reasons.append("THREE_DS_DOWNGRADE_HIGH_AMOUNT")

        # The same small amount at the same merchant, again and again.
        repeat_key = f"repeat:{card_key}:{merchant_key}:{txn.amount_kobo}"
        if self.store.hit(repeat_key, REPEAT_WINDOW, now) >= 3:
            reasons.append("REPEAT_AMOUNT_SAME_MERCHANT")

        return reasons

    def _card_amounts(self, txn: CardAuthorisation) -> list[int]:
        rows = self.db.execute(
            select(CardAuthorisation.amount_kobo)
            .where(CardAuthorisation.card_token == txn.card_token)
            .where(CardAuthorisation.authorised_at < txn.authorised_at)
            .order_by(desc(CardAuthorisation.authorised_at))
            .limit(30)
        ).scalars()
        return [int(row) for row in rows]

    def score_transaction(self, txn: CardAuthorisation, commit: bool = True) -> int:
        reasons = self.score(txn)
        score = min(100, sum(WEIGHTS[code] for code in reasons))
        txn.reason_codes = reasons
        txn.risk_score = score
        txn.flagged = score >= THRESHOLD
        if txn.flagged:
            txn.flagged_at = utcnow()
            self._alert(txn, reasons, score)
        if commit:
            self.db.commit()
        else:
            self.db.flush()
        return score

    def _alert(self, txn: CardAuthorisation, reasons: list[str], score: int) -> None:
        message = "{} | NGN {:,.2f} | {} | card ****{}".format(
            ", ".join(reasons),
            txn.amount_kobo / 100,
            txn.descriptor,
            txn.last4,
        )
        self.db.add(
            Alert(
                kind="fraud",
                auth_id=txn.id,
                reason_codes=reasons,
                risk_score=score,
                message=message,
                status="open",
            )
        )


def rule_table() -> list[tuple[str, int, str]]:
    """The named rules, their weight and what they look for."""
    return [
        ("VELOCITY_CARD_TOKEN", WEIGHTS["VELOCITY_CARD_TOKEN"], "6 or more uses of one token in 10 minutes"),
        ("VELOCITY_DEVICE", WEIGHTS["VELOCITY_DEVICE"], "8 or more attempts from one device in 10 minutes"),
        ("VELOCITY_IP", WEIGHTS["VELOCITY_IP"], "12 or more attempts from one IP in 10 minutes"),
        ("VELOCITY_MERCHANT", WEIGHTS["VELOCITY_MERCHANT"], "30 or more attempts at one merchant in 10 minutes"),
        ("AMOUNT_OUTLIER", WEIGHTS["AMOUNT_OUTLIER"], "more than 3 standard deviations and 2x the card average"),
        ("MANY_CARDS_ONE_DEVICE", WEIGHTS["MANY_CARDS_ONE_DEVICE"], "4 or more cards on one device in 24 hours"),
        ("MERCHANT_CARD_SPREAD", WEIGHTS["MERCHANT_CARD_SPREAD"], "8 or more cards at one merchant in an hour"),
        ("HIGH_RISK_COUNTRY_WEB", WEIGHTS["HIGH_RISK_COUNTRY_WEB"], "web payment from a high risk country"),
        ("THREE_DS_DOWNGRADE_HIGH_AMOUNT", WEIGHTS["THREE_DS_DOWNGRADE_HIGH_AMOUNT"], "3DS dropped or failed, approved, NGN 200,000 or more"),
        ("REPEAT_AMOUNT_SAME_MERCHANT", WEIGHTS["REPEAT_AMOUNT_SAME_MERCHANT"], "same amount at the same merchant 3 times in 6 hours"),
    ]
