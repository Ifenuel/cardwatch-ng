"""Build an escalation letter to the CBN Consumer Protection Department."""
from __future__ import annotations

from datetime import datetime

from .clock import (
    ACK_HOURS,
    CIRCULAR_DATE,
    CIRCULAR_EFFECTIVE,
    CIRCULAR_REF,
    ESCALATION_DAYS,
    assess,
    days_between,
    resolution_hours,
)
from .models import Customer, Dispute
from .timeutil import as_utc, fmt, utcnow


def _naira(kobo: int) -> str:
    return "NGN {:,.2f}".format(kobo / 100)


def _line(label: str, value: str) -> str:
    return f"{label}: {value}"


def build_letter(dispute: Dispute, customer: Customer, now: datetime | None = None) -> str:
    now = as_utc(now) or utcnow()
    clock = assess(dispute, now)
    reported = as_utc(dispute.reported_at)
    charged = as_utc(dispute.charged_at)
    card_line = "card ending {}".format(dispute.card.last4) if dispute.card else "the card on the account"
    since_report = clock.days_since_report
    refund_hours = resolution_hours(dispute.channel)

    lines: list[str] = []
    lines.append(customer.name)
    lines.append(customer.email)
    lines.append("")
    lines.append(now.strftime("%d %B %Y"))
    lines.append("")
    lines.append("The Director")
    lines.append("Consumer Protection Department")
    lines.append("Central Bank of Nigeria")
    lines.append("Central Business District, Abuja")
    lines.append("")
    lines.append(f"Complaint about an unauthorised card debit: {dispute.reference}")
    lines.append("")
    lines.append("Dear Sir or Madam,")
    lines.append("")
    lines.append(
        "I am writing about a debit on my {} account that I did not make. "
        "The narration on the debit was \"{}\". I reported it to the bank and the "
        "problem has not been resolved within the time the CBN allows.".format(
            dispute.bank_name, dispute.descriptor
        )
    )
    lines.append("")
    lines.append("The details are:")
    lines.append(_line("Reference", dispute.reference))
    lines.append(_line("Bank", dispute.bank_name))
    lines.append(_line("Card", card_line))
    lines.append(_line("Amount", _naira(dispute.amount_kobo)))
    lines.append(_line("Channel", dispute.channel))
    lines.append(_line("Merchant descriptor", dispute.descriptor))
    lines.append(_line("Date charged", fmt(charged)))
    lines.append(_line("Date reported", fmt(reported)))
    lines.append(_line("Date acknowledged", fmt(dispute.acknowledged_at)))
    lines.append(_line("Date resolved", fmt(dispute.resolved_at)))
    lines.append(_line("Date refunded", fmt(dispute.refunded_at)))
    if dispute.tracking_number:
        lines.append(_line("Bank tracking number", dispute.tracking_number))
    lines.append("")
    lines.append("The rule")
    lines.append("")
    lines.append(
        "The CBN circular {} of {}, effective {}, item 3, says refunds on disputed "
        "POS and web transactions shall be treated within 48 hours. "
        "My complaint was reported on {} and the {} hour window ended on {}. "
        "It has been {:.1f} days since I reported it.".format(
            CIRCULAR_REF,
            CIRCULAR_DATE,
            CIRCULAR_EFFECTIVE,
            fmt(reported),
            refund_hours,
            fmt(clock.resolution_due),
            since_report if since_report < 1 else round(since_report),
        )
    )
    lines.append("")
    ack_sentence = (
        "The bank acknowledged the complaint on {}.".format(fmt(dispute.acknowledged_at))
        if dispute.acknowledged_at
        else "The bank has not acknowledged the complaint at all. The CBN complaint guide asks for an acknowledgement within {} hours and a tracking number.".format(
            ACK_HOURS
        )
    )
    lines.append(ack_sentence)
    lines.append("")
    lines.append(
        "The CBN complaint guide also says a customer may bring the matter to this "
        "department after two weeks if the bank has not resolved it. That date was {}. "
        "I am therefore asking the CBN to look into the matter.".format(
            fmt(clock.escalation_due)
        )
    )
    lines.append("")
    lines.append("What I am asking for")
    lines.append("")
    lines.append(
        "Please direct {} to refund the {} to my account and to send me a written "
        "explanation of how the debit was approved without my authorisation. "
        "I also want the chargeback reference so I can follow the case.".format(
            dispute.bank_name, _naira(dispute.amount_kobo)
        )
    )
    lines.append("")
    lines.append("I have attached the account statement showing the debit and my report to the bank.")
    lines.append("")
    lines.append("Yours faithfully,")
    lines.append("")
    lines.append(customer.name)
    lines.append(customer.email)
    lines.append("")
    lines.append("---")
    lines.append(
        "Prepared with CardWatch on {}. Deadlines: acknowledgement {} hours, "
        "resolution of a {} dispute {} hours, escalation {} days. "
        "Source: CBN circular {}, CBN Consumer Protection Department complaint guide.".format(
            now.strftime("%d %B %Y"),
            ACK_HOURS,
            dispute.channel,
            refund_hours,
            ESCALATION_DAYS,
            CIRCULAR_REF,
        )
    )
    return "\n".join(lines)


def main() -> None:
    import argparse
    from pathlib import Path

    from sqlalchemy import select

    from .db import get_session_factory

    parser = argparse.ArgumentParser(description="Write an escalation letter for one dispute")
    parser.add_argument("reference", help="dispute reference, for example CW-2026-0001")
    parser.add_argument("--out", default="letters", help="folder for the text file")
    args = parser.parse_args()

    with get_session_factory()() as session:
        dispute = session.scalar(select(Dispute).where(Dispute.reference == args.reference))
        if dispute is None:
            raise SystemExit(f"no dispute with reference {args.reference}")
        customer = session.get(Customer, dispute.customer_id)
        text = build_letter(dispute, customer)
        folder = Path(args.out)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{dispute.reference}.txt"
        path.write_text(text, encoding="utf-8")
        print(f"wrote {path}")
        print(f"days since report: {days_between(dispute.reported_at, utcnow()):.1f}")


if __name__ == "__main__":
    main()
