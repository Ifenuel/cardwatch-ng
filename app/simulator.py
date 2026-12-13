"""Traffic lab.

Builds a week of card authorisations: normal payments plus four attack
patterns. Every card is a fake test PAN. The PAN is used once to make a
token and a last four, then thrown away. Nothing else sees a full number.
"""
from __future__ import annotations

import argparse
import hashlib
import random
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .detector import Detector
from .models import Card, CardAuthorisation, Customer
from .security import hash_password
from .timeutil import utcnow

CHANNELS = ["web", "pos", "mobile", "atm"]
ENTRY_MODES = {
    "web": ["ecom"],
    "pos": ["chip", "contactless", "magstripe"],
    "mobile": ["token", "nfc"],
    "atm": ["chip"],
}
MERCHANTS = [
    ("MRCH-1001", "WEB PUR"),
    ("MRCH-1002", "DLO*GOOGLE"),
    ("MRCH-1003", "PAYSTACK-TX"),
    ("MRCH-1004", "FLW*JUMIA"),
    ("MRCH-1005", "NETFLIX.COM"),
    ("MRCH-1006", "SPOTIFY.COM"),
    ("MRCH-1007", "UBER *TRIP"),
    ("MRCH-1008", "BOLT.EU"),
    ("MRCH-1009", "POS PURCHASE LAGOS"),
    ("MRCH-1010", "IKEDC PREPAID"),
    ("MRCH-1011", "MTN DATA"),
    ("MRCH-1012", "APPLE.COM/BILL"),
    ("MRCH-1013", "STEAM PURCHASE"),
    ("MRCH-1014", "AWS EMEA"),
]
CARD_BINS = [("506100", "Verve"), ("539983", "Mastercard"), ("440604", "Visa"), ("506099", "Verve")]
SCENARIOS = ["card_testing", "bin_attack", "3ds_fallback", "subscription_abuse"]


def _luhn_check_digit(partial: str) -> str:
    total = 0
    for index, char in enumerate(reversed(partial)):
        digit = int(char)
        if index % 2 == 0:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return str((10 - total % 10) % 10)


def fake_pan(rng: random.Random, bin6: str) -> str:
    body = bin6 + "".join(str(rng.randint(0, 9)) for _ in range(9))
    return body + _luhn_check_digit(body)


def token_for(pan: str) -> str:
    return "tok_" + hashlib.sha256(pan.encode()).hexdigest()[:24]


@dataclass
class CardSpec:
    token: str
    last4: str
    bin6: str
    scheme: str


@dataclass
class SimTxn:
    card: CardSpec
    amount_kobo: int
    channel: str
    entry_mode: str
    merchant_id: str
    descriptor: str
    device_id: str
    ip: str
    country: str
    response_code: str
    three_ds_status: str
    authorised_at: datetime
    scenario: str = "normal"
    is_fraud: bool = False

    def to_model(self) -> CardAuthorisation:
        return CardAuthorisation(
            mti="0100",
            stan=f"{random.randint(0, 999999):06d}",
            card_token=self.card.token,
            last4=self.card.last4,
            amount_kobo=self.amount_kobo,
            currency="NGN",
            channel=self.channel,
            entry_mode=self.entry_mode,
            merchant_id=self.merchant_id,
            descriptor=self.descriptor,
            device_id=self.device_id,
            ip=self.ip,
            country=self.country,
            response_code=self.response_code,
            three_ds_status=self.three_ds_status,
            authorised_at=self.authorised_at,
            created_at=utcnow(),
            is_fraud=self.is_fraud,
            scenario=self.scenario,
            risk_score=0,
            flagged=False,
            reason_codes=[],
        )


def make_card(rng: random.Random) -> CardSpec:
    bin6, scheme = rng.choice(CARD_BINS)
    pan = fake_pan(rng, bin6)
    return CardSpec(token=token_for(pan), last4=pan[-4:], bin6=bin6, scheme=scheme)


def _device(rng: random.Random, prefix: str) -> str:
    return f"{prefix}-{rng.randint(0x1000, 0xFFFF):04X}"


def _ip(rng: random.Random) -> str:
    block = rng.choice(["197.210", "105.112", "41.58", "102.89", "154.113"])
    return f"{block}.{rng.randint(1, 254)}.{rng.randint(1, 254)}"


def _amount(rng: random.Random) -> int:
    roll = rng.random()
    if roll < 0.78:
        naira = rng.randint(300, 60_000)
    elif roll < 0.95:
        naira = rng.randint(60_001, 250_000)
    else:
        naira = rng.randint(250_001, 900_000)
    return naira * 100


def normal_traffic(
    rng: random.Random, base: datetime, cards: list[CardSpec], count: int = 480, span_days: int = 1
) -> list[SimTxn]:
    txns: list[SimTxn] = []
    span_seconds = span_days * 86_400
    for _ in range(count):
        card = rng.choice(cards)
        merchant_id, descriptor = rng.choice(MERCHANTS)
        channel = rng.choices(CHANNELS, weights=[45, 30, 15, 10])[0]
        entry = rng.choice(ENTRY_MODES[channel])
        if channel == "web":
            three_ds = rng.choices(["authenticated", "not_attempted", "failed"], weights=[82, 14, 4])[0]
        else:
            three_ds = "not_attempted"
        response = rng.choices(["00", "51", "05", "91"], weights=[92, 4, 3, 1])[0]
        txns.append(
            SimTxn(
                card=card,
                amount_kobo=_amount(rng),
                channel=channel,
                entry_mode=entry,
                merchant_id=merchant_id,
                descriptor=descriptor,
                device_id=_device(rng, "DEV"),
                ip=_ip(rng),
                country="NG",
                response_code=response,
                three_ds_status=three_ds,
                authorised_at=base + timedelta(seconds=rng.randint(0, span_seconds)),
            )
        )
    return txns


def card_testing(rng: random.Random, base: datetime, start: timedelta) -> list[SimTxn]:
    """Many new cards, tiny amounts, one device, seconds apart."""
    txns = []
    device = "DEV-TEST-0001"
    ip = "102.89.44.17"
    for index in range(30):
        card = make_card(rng)
        txns.append(
            SimTxn(
                card=card,
                amount_kobo=rng.randint(1_000, 3_000),
                channel="web",
                entry_mode="ecom",
                merchant_id="MRCH-4410",
                descriptor="PAYSTACK-CHECKOUT",
                device_id=device,
                ip=ip,
                country="NG",
                response_code="00",
                three_ds_status="not_attempted",
                authorised_at=base + start + timedelta(seconds=25 * index),
                scenario="card_testing",
                is_fraud=True,
            )
        )
    return txns


def bin_attack(rng: random.Random, base: datetime, start: timedelta) -> list[SimTxn]:
    """One merchant, many cards, amounts climbing like a ladder."""
    txns = []
    for index in range(30):
        pan = fake_pan(rng, "539983")
        card = CardSpec(token=token_for(pan), last4=pan[-4:], bin6="539983", scheme="Mastercard")
        txns.append(
            SimTxn(
                card=card,
                amount_kobo=5_000 + index * 8_000,
                channel="web",
                entry_mode="ecom",
                merchant_id="MRCH-7781",
                descriptor="FLW*JUMIA",
                device_id=f"DEV-BIN-{index:04d}",
                ip=_ip(rng),
                country="NG",
                response_code="00",
                three_ds_status="not_attempted",
                authorised_at=base + start + timedelta(seconds=18 * index),
                scenario="bin_attack",
                is_fraud=True,
            )
        )
    return txns


def three_ds_fallback(rng: random.Random, base: datetime, start: timedelta, cards: list[CardSpec]) -> list[SimTxn]:
    """Authentication is attempted, then dropped, and the payment still clears."""
    txns = []
    for index in range(12):
        card = cards[index % 4]
        txns.append(
            SimTxn(
                card=card,
                amount_kobo=rng.randint(25_000_000, 90_000_000),
                channel="web",
                entry_mode="ecom",
                merchant_id="MRCH-2210",
                descriptor="STEAM GAMES",
                device_id=_device(rng, "DEV"),
                ip=_ip(rng),
                country="NG",
                response_code="00",
                three_ds_status="downgraded",
                authorised_at=base + start + timedelta(minutes=20 * index),
                scenario="3ds_fallback",
                is_fraud=True,
            )
        )
    return txns


def subscription_abuse(rng: random.Random, base: datetime, start: timedelta, cards: list[CardSpec]) -> list[SimTxn]:
    """One stolen token, one merchant, the same amount, odd hours."""
    txns = []
    stolen = cards[-1]
    for index in range(8):
        txns.append(
            SimTxn(
                card=stolen,
                amount_kobo=499_900,
                channel="web",
                entry_mode="ecom",
                merchant_id="MRCH-9002",
                descriptor="DLO*GOOGLE",
                device_id="DEV-OLD-0077",
                ip="154.113.8.9",
                country="NG",
                response_code="00",
                three_ds_status="authenticated",
                authorised_at=base + start + timedelta(minutes=55 * index),
                scenario="subscription_abuse",
                is_fraud=True,
            )
        )
    return txns


def build(seed: int = 42, patterns: list[str] | None = None, normal_count: int = 480) -> list[SimTxn]:
    rng = random.Random(seed)
    end = utcnow()
    span_days = 7
    start = end - timedelta(days=span_days)
    # The attacks sit in the last day so the alert list reads like a live night shift.
    base = end - timedelta(days=1)
    cards = [make_card(rng) for _ in range(12)]
    patterns = SCENARIOS if not patterns else patterns

    txns = normal_traffic(rng, start, cards, normal_count, span_days=span_days)
    if "card_testing" in patterns:
        txns += card_testing(rng, base, timedelta(hours=2))
    if "bin_attack" in patterns:
        txns += bin_attack(rng, base, timedelta(hours=12))
    if "3ds_fallback" in patterns:
        txns += three_ds_fallback(rng, base, timedelta(hours=8), cards)
    if "subscription_abuse" in patterns:
        txns += subscription_abuse(rng, base, timedelta(hours=1, minutes=10), cards)

    txns.sort(key=lambda t: t.authorised_at)
    return txns


def ensure_customer(db: Session) -> Customer:
    settings = get_settings()
    customer = db.scalar(select(Customer).where(Customer.email == settings.demo_email))
    if customer is None:
        customer = Customer(
            name="Demo Customer",
            email=settings.demo_email,
            password_hash=hash_password(secrets.token_hex(16)),
        )
        db.add(customer)
        db.commit()
    return customer


def ensure_cards(db: Session, txns: list[SimTxn], customer: Customer) -> int:
    existing = {card.token for card in db.scalars(select(Card).where(Card.customer_id == customer.id))}
    added = 0
    for txn in txns:
        if txn.card.token in existing:
            continue
        db.add(
            Card(
                customer_id=customer.id,
                token=txn.card.token,
                last4=txn.card.last4,
                bin6=txn.card.bin6,
                scheme=txn.card.scheme,
                status="active",
            )
        )
        existing.add(txn.card.token)
        added += 1
    if added:
        db.commit()
    return added


def write(db: Session, txns: list[SimTxn], store=None):
    """Persist the traffic in time order, one transaction and one alert at a time."""
    customer = ensure_customer(db)
    ensure_cards(db, txns, customer)
    detector = Detector(db, store)
    for txn in txns:
        record = txn.to_model()
        db.add(record)
        db.flush()
        detector.score_transaction(record, commit=False)
        db.commit()
        db.refresh(record)
        yield record


def main() -> None:
    parser = argparse.ArgumentParser(description="Write card traffic into the lab database")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--all", action="store_true", help="normal traffic and all four attack patterns")
    parser.add_argument("--card-testing", action="store_true")
    parser.add_argument("--bin-attack", action="store_true")
    parser.add_argument("--3ds-fallback", action="store_true")
    parser.add_argument("--subscription-abuse", action="store_true")
    parser.add_argument("--normal-only", action="store_true")
    parser.add_argument("--normal-count", type=int, default=480)
    parser.add_argument("--write", action="store_true", help="save to the database")
    args = parser.parse_args()

    patterns: list[str] = []
    if args.card_testing:
        patterns.append("card_testing")
    if args.bin_attack:
        patterns.append("bin_attack")
    if getattr(args, "3ds_fallback"):
        patterns.append("3ds_fallback")
    if args.subscription_abuse:
        patterns.append("subscription_abuse")
    if args.normal_only:
        patterns = ["__none__"]
    elif args.all or not patterns:
        patterns = SCENARIOS

    txns = build(seed=args.seed, patterns=patterns, normal_count=args.normal_count)
    fraud = sum(1 for t in txns if t.is_fraud)
    print(f"built {len(txns)} authorisations, {fraud} of them fraud, seed {args.seed}")

    if not args.write:
        print("dry run, add --write to store them")
        return

    from .db import get_session_factory

    with get_session_factory()() as db:
        written = 0
        flagged = 0
        for record in write(db, txns):
            written += 1
            flagged += 1 if record.flagged else 0
        print(f"wrote {written} authorisations, {flagged} alerts")


if __name__ == "__main__":
    main()
