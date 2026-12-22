"""Branded downloads for CardWatch NG.

Every file a user downloads is a proper document: a signed evidence pack as a
PDF, a shadow pilot report as a PDF, and spreadsheet files with clear headings.
The same builder runs for technical readers and for managers who just want the
plain facts.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    KeepTogether,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

FONT_DIR = Path(__file__).resolve().parent / "static" / "fonts" / "ttf"

INK = colors.HexColor("#16130f")
MUTED = colors.HexColor("#6b6459")
RULE = colors.HexColor("#ded8cc")
PAPER = colors.HexColor("#f6f4ef")
SURFACE = colors.HexColor("#fbfaf6")
GREEN = colors.HexColor("#0f5132")
RED = colors.HexColor("#a3231c")
AMBER = colors.HexColor("#8a5a00")

REASON_MEANING = {
    "NO_MANDATE": "No active agreement covers this charge.",
    "MANDATE_CANCELLED": "The card holder cancelled the agreement.",
    "MANDATE_EXPIRED": "The agreement ended before this charge.",
    "AMOUNT_OVER_CAP": "The charge is above the cap in the agreement.",
    "AMOUNT_OVER_LIMIT": "The charge is above the card or account limit.",
    "FREQUENCY_EXCEEDED": "The charge is over the agreed count for the period.",
    "MERCHANT_BLOCKED": "The merchant is on the block list.",
    "CARD_FROZEN": "The card holder froze the card.",
    "CARD_NOT_FOUND": "The card token is not known to this install.",
    "NOTICE_NOT_SENT": "The merchant did not send the debit notice.",
    "NOTICE_TOO_LATE": "The debit notice arrived late.",
    "NO_CONSENT_RECORD": "There is no saved record of consent for this charge.",
    "AUTH_FAILED": "The card issuer refused the authorisation.",
    "AUTH_NOT_ATTEMPTED": "The charge was not sent for authorisation.",
    "SUSPECTED_CARD_TESTING": "Many small charges from one merchant across many cards, a sign of card testing.",
    "VELOCITY_EXCEEDED": "Too many charges in a short time.",
    "SECOND_FACTOR_MISSING": "The charge needs a second factor and it was not present.",
    "NEW_MERCHANT_LIMIT": "The first charge at a new online merchant is above the safe limit.",
    "NOTICE_CANCELLED": "The debit notice was cancelled.",
    "NOTICE_AMOUNT_MISMATCH": "The amount in the notice does not match the charge.",
}

DECISION_MEANING = {
    "APPROVE": "The guard allowed the charge and wrote a signed row in the record.",
    "DECLINE": "The guard blocked the charge and wrote a signed row in the record.",
    "SHADOW": "Shadow mode was on. The guard recorded a would-be decline and let the charge pass.",
}

_FONTS_READY = False


def _register_fonts() -> None:
    global _FONTS_READY
    if _FONTS_READY:
        return
    files = {
        "Plex": "IBMPlexSans-Regular.ttf",
        "Plex-Medium": "IBMPlexSans-Medium.ttf",
        "Plex-SemiBold": "IBMPlexSans-SemiBold.ttf",
        "PlexMono": "IBMPlexMono-Regular.ttf",
        "PlexMono-Medium": "IBMPlexMono-Medium.ttf",
    }
    for name, filename in files.items():
        pdfmetrics.registerFont(TTFont(name, str(FONT_DIR / filename)))
    pdfmetrics.registerFontFamily("Plex", normal="Plex", bold="Plex-SemiBold", italic="Plex", boldItalic="Plex-SemiBold")
    _FONTS_READY = True


def _styles() -> dict[str, ParagraphStyle]:
    _register_fonts()
    return {
        "title": ParagraphStyle("title", fontName="Plex-SemiBold", fontSize=25, leading=29, textColor=INK, spaceAfter=4),
        "subtitle": ParagraphStyle("subtitle", fontName="Plex", fontSize=10.5, leading=15, textColor=MUTED, spaceAfter=10),
        "eyebrow": ParagraphStyle("eyebrow", fontName="PlexMono-Medium", fontSize=7.6, leading=10, textColor=GREEN),
        "h2": ParagraphStyle("h2", fontName="Plex-SemiBold", fontSize=12.5, leading=16, textColor=INK, spaceBefore=12, spaceAfter=6),
        "body": ParagraphStyle("body", fontName="Plex", fontSize=9.3, leading=14.2, textColor=INK, spaceAfter=6),
        "note": ParagraphStyle("note", fontName="Plex", fontSize=8.2, leading=12.4, textColor=MUTED, spaceAfter=4),
        "cell": ParagraphStyle("cell", fontName="Plex", fontSize=8.3, leading=11.2, textColor=INK),
        "cell_head": ParagraphStyle("cell_head", fontName="PlexMono-Medium", fontSize=7.2, leading=9.5, textColor=MUTED),
        "cell_right": ParagraphStyle("cell_right", fontName="PlexMono", fontSize=8, leading=11, textColor=INK, alignment=2),
        "cell_right_head": ParagraphStyle("cell_right_head", fontName="PlexMono-Medium", fontSize=7.2, leading=9.5, textColor=MUTED, alignment=2),
        "mono": ParagraphStyle("mono", fontName="PlexMono", fontSize=7.4, leading=10.4, textColor=INK, wordWrap="CJK"),
        "mono_dim": ParagraphStyle("mono_dim", fontName="PlexMono", fontSize=6.8, leading=9.4, textColor=MUTED, wordWrap="CJK"),
        "big": ParagraphStyle("big", fontName="Plex-SemiBold", fontSize=17, leading=20, textColor=INK),
        "label": ParagraphStyle("label", fontName="PlexMono-Medium", fontSize=6.8, leading=9, textColor=MUTED),
        "step": ParagraphStyle("step", fontName="Plex", fontSize=9.1, leading=13.6, textColor=INK, leftIndent=16, spaceAfter=3),
    }


def _day(value) -> str:
    if not value:
        return "Not recorded"
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M UTC")


def _naira(kobo) -> str:
    return f"NGN {int(kobo or 0) / 100:,.2f}"


def _p(text) -> str:
    return escape(str(text if text is not None else ""))


class _Doc(BaseDocTemplate):
    def __init__(self, buffer, title: str, eyebrow: str, footer: str, **kw):
        super().__init__(
            buffer,
            pagesize=A4,
            leftMargin=17 * mm,
            rightMargin=17 * mm,
            topMargin=24 * mm,
            bottomMargin=19 * mm,
            title=title,
            author="CardWatch NG",
            subject=eyebrow,
            creator="CardWatch NG",
            **kw,
        )
        self.doc_title = title
        self.eyebrow = eyebrow
        self.footer = footer
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height, id="body", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates([PageTemplate(id="page", frames=[frame], onPage=self._decorate)])

    def _decorate(self, canvas, doc):
        _register_fonts()
        w, h = A4
        left = 17 * mm
        right = w - 17 * mm
        # Masthead
        canvas.setFillColor(GREEN)
        canvas.roundRect(left, h - 17 * mm, 6.2 * mm, 6.2 * mm, 0.8 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("PlexMono-Medium", 6.2)
        canvas.drawCentredString(left + 3.1 * mm, h - 15.1 * mm, "CW")
        canvas.setFillColor(INK)
        canvas.setFont("PlexMono-Medium", 8.6)
        canvas.drawString(left + 8.4 * mm, h - 14.9 * mm, "CARDWATCH")
        canvas.setFillColor(GREEN)
        canvas.drawString(left + 27.2 * mm, h - 14.9 * mm, "NG")
        canvas.setFillColor(MUTED)
        canvas.setFont("PlexMono", 6.6)
        canvas.drawRightString(right, h - 14.9 * mm, self.eyebrow.upper())
        canvas.setStrokeColor(INK)
        canvas.setLineWidth(0.8)
        canvas.line(left, h - 19.6 * mm, right, h - 19.6 * mm)
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.4)
        canvas.line(left, 14.6 * mm, right, 14.6 * mm)
        canvas.setFillColor(MUTED)
        canvas.setFont("PlexMono", 6.6)
        canvas.drawString(left, 10.8 * mm, self.footer)
        canvas.drawRightString(right, 10.8 * mm, f"PAGE {doc.page}")


def _facts_table(st: dict, rows: list[tuple[str, str, bool]]) -> Table:
    """A two-column grid of big figures: label above, value below."""
    cells = []
    for label, value, mono in rows:
        style = st["mono"] if mono else st["big"]
        cells.append([Paragraph(_p(label.upper()), st["label"]), Spacer(1, 2), Paragraph(_p(value), style)])
    columns = []
    row = []
    for index, cell in enumerate(cells):
        row.append(cell)
        if len(row) == 3 or index == len(cells) - 1:
            while len(row) < 3:
                row.append("")
            columns.append(row)
            row = []
    table = Table(columns, colWidths=[(A4[0] - 34 * mm) / 3] * 3)
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LINEABOVE", (0, 0), (-1, 0), 0.6, INK),
                ("LINEBELOW", (0, -1), (-1, -1), 0.4, RULE),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def _data_table(st: dict, header: list[str], rows: list[list], widths: list[float], right_cols: set[int] | None = None) -> Table:
    right_cols = right_cols or set()
    head = []
    for index, text in enumerate(header):
        head.append(Paragraph(_p(text), st["cell_right_head"] if index in right_cols else st["cell_head"]))
    body = [head]
    for row in rows:
        line = []
        for index, value in enumerate(row):
            text = str(value if value is not None else "")
            if index in right_cols:
                line.append(Paragraph(_p(text), st["cell_right"]))
            elif text.startswith(("0x", "sha", "sig", "cardwatch", "CW")) or len(text) > 40:
                line.append(Paragraph(_p(text), st["mono"]))
            else:
                line.append(Paragraph(_p(text), st["cell"]))
        body.append(line)
    table = Table(body, colWidths=widths, repeatRows=1)
    style = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LINEABOVE", (0, 0), (-1, 0), 0.7, INK),
        ("LINEBELOW", (0, 0), (-1, -1), 0.35, RULE),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]
    for r in range(2, len(body), 2):
        style.append(("BACKGROUND", (0, r), (-1, r), SURFACE))
    table.setStyle(TableStyle(style))
    return table


def _notes_block(st: dict, title: str, lines: list[str]) -> list:
    story = [Paragraph(_p(title), st["h2"])]
    for index, line in enumerate(lines, start=1):
        story.append(Paragraph(f"<b>{index}.</b>&nbsp;&nbsp;{_p(line)}", st["step"]))
    return story


def _care_number(value) -> str:
    text = str(value or "")
    if not text or text.lower() in {"none", "unknown"}:
        return text or "None"
    return " ".join(text[i : i + 4] for i in range(0, len(text), 4))


def evidence_pdf(pack: dict) -> bytes:
    st = _styles()
    decisions = pack.get("decisions", {})
    chain = pack.get("chain", {})
    checks = pack.get("checks", []) or []
    bank_name = pack.get("bank") or "All banks on this host"
    generated = _day(pack.get("generated_at"))
    total = int(decisions.get("total", 0))
    approved = int(decisions.get("approve", 0))
    declined = int(decisions.get("decline", 0))
    shadow = int(decisions.get("shadow", 0))
    total_amount = int(decisions.get("total_amount_kobo", 0))
    declined_amount = int(decisions.get("declined_amount_kobo", 0))
    chain_ok = bool(chain.get("intact"))
    passed = sum(1 for check in checks if check.get("ok"))
    failed = len(checks) - passed
    first_at = decisions.get("first_at")
    last_at = decisions.get("last_at")

    buffer = io.BytesIO()
    doc = _Doc(
        buffer,
        title="CardWatch NG Evidence Pack",
        eyebrow="Evidence pack",
        footer=f"CardWatch NG  ·  Evidence pack  ·  {generated}  ·  Signed record for an auditor",
    )
    width = A4[0] - 34 * mm
    story = [
        Paragraph("OFFICIAL RECORD  ·  SIGNED EVIDENCE PACK", st["eyebrow"]),
        Spacer(1, 6),
        Paragraph("Card decisions and record integrity", st["title"]),
        Paragraph(
            f"Prepared for <b>{_p(bank_name)}</b> on {_p(generated)}. This pack shows what CardWatch NG decided, "
            "why it decided so, and how an auditor can prove the saved record was not changed.",
            st["subtitle"],
        ),
    ]

    if first_at and last_at:
        period = f"from {_day(first_at)} to {_day(last_at)}"
    elif total:
        period = "recorded on this install"
    else:
        period = "no decisions saved yet"

    summary = (
        f"This pack covers <b>{total:,} card decision{'s' if total != 1 else ''}</b> saved for {_p(bank_name)} {_p(period)}. "
        f"The guard approved <b>{approved:,}</b>, declined <b>{declined:,}</b> and recorded <b>{shadow:,}</b> would-be declines while shadow mode was on. "
        f"The value of all decisions is <b>{_naira(total_amount)}</b>. "
        f"The value declined or flagged for review is <b>{_naira(declined_amount)}</b>. "
    )
    if chain_ok:
        summary += f"The saved record is intact: the hash chain walked all <b>{int(chain.get('rows', 0)):,}</b> rows with no break. "
    else:
        summary += "The saved record has a chain break. Read the integrity section before you rely on this pack. "
    summary += f"{passed} of {len(checks)} readiness checks pass."
    if failed:
        summary += f" {failed} check{'s' if failed != 1 else ''} fail."

    story += [
        Paragraph("Summary in plain words", st["h2"]),
        Paragraph(summary, st["body"]),
        Spacer(1, 4),
        _facts_table(
            st,
            [
                ("Decisions saved", f"{total:,}", False),
                ("Approved", f"{approved:,}", False),
                ("Declined", f"{declined:,}", False),
                ("Shadow records", f"{shadow:,}", False),
                ("Value of all decisions", _naira(total_amount), False),
                ("Declined and shadow value", _naira(declined_amount), False),
            ],
        ),
        Spacer(1, 12),
        Paragraph("What the outcomes mean", st["h2"]),
    ]

    outcome_rows = [[key, DECISION_MEANING.get(key, ""), f"{int(decisions.get(key.lower(), 0)):,}"] for key in ("APPROVE", "DECLINE", "SHADOW")]
    story.append(_data_table(st, ["Outcome", "Plain meaning", "Count"], outcome_rows, [26 * mm, width - 50 * mm, 24 * mm], {2}))

    by_reason = decisions.get("by_reason") or {}
    story.append(Paragraph("Why charges were declined or flagged", st["h2"]))
    if by_reason:
        reason_rows = []
        for code, count in sorted(by_reason.items(), key=lambda item: (-int(item[1]), str(item[0]))):
            reason_rows.append([code, REASON_MEANING.get(code, "A rule in the guard raised this code."), f"{int(count):,}"])
        story.append(_data_table(st, ["Reason code", "Plain meaning", "Charges"], reason_rows, [42 * mm, width - 62 * mm, 20 * mm], {2}))
    else:
        story.append(Paragraph("No decline or shadow record has been saved on this host yet.", st["note"]))

    top_merchants = decisions.get("top_declined_merchants") or []
    story.append(Paragraph("Merchants with the largest declined value", st["h2"]))
    if top_merchants:
        merchant_rows = [
            [m.get("merchant_id", ""), f"{int(m.get('declines', 0)):,}", _naira(m.get("amount", 0))]
            for m in top_merchants
        ]
        story.append(_data_table(st, ["Merchant ID", "Declines and flags", "Value"], merchant_rows, [width - 84 * mm, 40 * mm, 44 * mm], {1, 2}))
    else:
        story.append(Paragraph("No declined merchant has been recorded yet.", st["note"]))

    story.append(Paragraph("Record integrity", st["h2"]))
    story.append(
        Paragraph(
            "Each decision row carries a fingerprint that chains to the row before it. One changed row breaks the chain. "
            "The rows digest rebuilds the whole saved log into one value. The signature covers every fact in this pack and this install's secret key. "
            "If one field in the machine check file changes, the signature stops matching.",
            st["note"],
        )
    )
    integrity_rows = [
        ["Hash chain", "Intact" if chain_ok else "Broken", "Walked " + f"{int(chain.get('rows', 0)):,}" + " rows"],
        ["First break", "None" if chain_ok else f"Decision {chain.get('broken_at')}", "Where the chain stops matching"],
        ["Rows covered", f"{int(decisions.get('rows', 0)):,}", "Decision rows inside the digest"],
        ["Decision chain head", _care_number(chain.get("head_hash") or "None"), "Fingerprint of the newest row"],
        ["Rows digest", _care_number(decisions.get("rows_digest") or ""), "Fingerprint of all saved rows"],
        ["Pack signature", _care_number(pack.get("signature") or ""), "Fingerprint of this pack"],
        ["Cards on file", f"{int(pack.get('cards', 0)):,}", "Real cards kept as tokens only"],
        ["Blocked merchants", f"{int(pack.get('blocked_merchants', 0)):,}", "Merchants on the block list"],
    ]
    story.append(_data_table(st, ["Item", "Value", "What it means"], integrity_rows, [38 * mm, width - 82 * mm, 44 * mm]))

    story.append(Paragraph("Readiness checks on this install", st["h2"]))
    if checks:
        check_rows = [
            ["Pass" if check.get("ok") else "Fail", str(check.get("name", "")), str(check.get("detail", ""))]
            for check in checks
        ]
        story.append(_data_table(st, ["Result", "Check", "Detail"], check_rows, [16 * mm, 58 * mm, width - 74 * mm]))
    else:
        story.append(Paragraph("No readiness check was recorded.", st["note"]))

    story.append(Paragraph("How to check this pack yourself", st["h2"]))
    story += _notes_block(
        st,
        "Three steps for an auditor",
        [
            "Download the machine check file (JSON) beside this PDF. It holds the same facts in a form the install can read.",
            "Open the Evidence page on this install and upload the file in the box marked Check a pack.",
            "Read the verdict. Pass means the signature holds and every saved decision matches the pack. Fail means a field or a saved row changed after the pack was made.",
        ],
    )
    story += [
        Spacer(1, 8),
        Paragraph("This PDF is the readable record for people. The JSON file is the machine copy for the check. Both are made from the same saved facts at the same moment.", st["note"]),
        Spacer(1, 6),
        Paragraph(f"Pack version {_p(pack.get('version', 1))}  ·  Shadow mode {'on' if pack.get('shadow_mode') else 'off'}  ·  Generated {_p(generated)}", st["mono_dim"]),
    ]

    doc.build(story)
    return buffer.getvalue()


def shadow_pdf(report: dict, generated_at) -> bytes:
    st = _styles()
    generated = _day(generated_at)
    total = int(report.get("total", 0))
    total_amount = int(report.get("total_amount_kobo", 0))
    by_reason = report.get("by_reason") or {}
    by_merchant = report.get("by_merchant") or []
    by_card = report.get("by_card") or []
    recent = report.get("recent") or []
    first_at = _day(report.get("first_at")) if report.get("first_at") else None
    last_at = _day(report.get("last_at")) if report.get("last_at") else None

    buffer = io.BytesIO()
    doc = _Doc(
        buffer,
        title="CardWatch NG Shadow Pilot Report",
        eyebrow="Shadow pilot report",
        footer=f"CardWatch NG  ·  Shadow pilot report  ·  {generated}  ·  What the guard would have declined",
    )
    width = A4[0] - 34 * mm
    story = [
        Paragraph("PILOT REPORT  ·  SHADOW MODE", st["eyebrow"]),
        Spacer(1, 6),
        Paragraph("What the guard would have declined", st["title"]),
        Paragraph(
            "In shadow mode the guard records each charge it would decline and lets every charge pass. "
            "Use this report to size the change before the guard blocks a live charge.",
            st["subtitle"],
        ),
    ]

    if total:
        window = ""
        if first_at and last_at:
            window = f" between {first_at} and {last_at}"
        summary = (
            f"Shadow mode recorded <b>{total:,} charge{'s' if total != 1 else ''}</b> that the guard would decline{_p(window)}. "
            f"The value of these charges is <b>{_naira(total_amount)}</b>. "
            "Every one of them passed because shadow mode was on."
        )
    else:
        summary = "Shadow mode has not recorded a would-be decline on this host yet. Turn shadow mode on and send real traffic to collect a pilot record."
    if report.get("shadow_on_now"):
        summary += " Shadow mode is on now."
    else:
        summary += " Shadow mode is off now. This report shows the records saved while it was on."

    story += [
        Paragraph("Summary in plain words", st["h2"]),
        Paragraph(summary, st["body"]),
        Spacer(1, 4),
        _facts_table(
            st,
            [
                ("Would-be declines", f"{total:,}", False),
                ("Value of those charges", _naira(total_amount), False),
                ("Shadow mode now", "On" if report.get("shadow_on_now") else "Off", False),
            ],
        ),
        Spacer(1, 12),
        Paragraph("By reason code", st["h2"]),
        Paragraph("One charge can carry more than one code.", st["note"]),
    ]
    if by_reason:
        reason_rows = [
            [code, REASON_MEANING.get(code, "A rule in the guard raised this code."), f"{int(count):,}"]
            for code, count in sorted(by_reason.items(), key=lambda item: (-int(item[1]), str(item[0])))
        ]
        story.append(_data_table(st, ["Reason code", "Plain meaning", "Charges"], reason_rows, [42 * mm, width - 62 * mm, 20 * mm], {2}))
    else:
        story.append(Paragraph("No shadow record has been saved yet.", st["note"]))

    story.append(Paragraph("By merchant", st["h2"]))
    if by_merchant:
        merchant_rows = [[m.get("merchant_id", ""), f"{int(m.get('charges', 0)):,}", _naira(m.get("amount", 0))] for m in by_merchant]
        story.append(_data_table(st, ["Merchant ID", "Charges", "Value"], merchant_rows, [width - 84 * mm, 40 * mm, 44 * mm], {1, 2}))
    else:
        story.append(Paragraph("Nothing to list yet.", st["note"]))

    story.append(Paragraph("By card", st["h2"]))
    if by_card:
        card_rows = [[c.get("token", ""), f"{c.get('last4', '----')}", f"{int(c.get('charges', 0)):,}"] for c in by_card]
        story.append(_data_table(st, ["Card token", "Last four", "Charges"], card_rows, [width - 56 * mm, 30 * mm, 26 * mm], {1, 2}))
    else:
        story.append(Paragraph("Nothing to list yet.", st["note"]))

    if recent:
        story.append(Paragraph("Recent shadow records", st["h2"]))
        recent_rows = [
            [
                row.created_at.strftime("%d %b %Y %H:%M") if getattr(row, "created_at", None) else "",
                row.pan_token,
                row.merchant_id,
                _naira(row.amount),
                " ".join(row.reason_codes or []),
            ]
            for row in recent
        ]
        story.append(
            _data_table(
                st,
                ["Time (UTC)", "Card token", "Merchant", "Amount", "Reason codes"],
                recent_rows,
                [28 * mm, 38 * mm, 34 * mm, 30 * mm, width - 130 * mm],
                {3},
            )
        )

    story += [
        Spacer(1, 10),
        Paragraph("Card numbers are never stored. A card appears here as a token and its last four digits only.", st["note"]),
        Paragraph(f"Generated {_p(generated)}", st["mono_dim"]),
    ]
    doc.build(story)
    return buffer.getvalue()


# --- CSV downloads -----------------------------------------------------------

def _csv_text(rows: list[list]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    for row in rows:
        writer.writerow(row)
    return out.getvalue()


def evidence_csv(pack: dict) -> str:
    """Structured spreadsheet file with named sections and clear columns."""
    decisions = pack.get("decisions", {})
    chain = pack.get("chain", {})
    checks = pack.get("checks", []) or []
    rows: list[list] = [
        ["CardWatch NG - Evidence pack"],
        ["A signed record of card decisions for an auditor"],
        [],
        ["Document details", ""],
        ["Field", "Value"],
        ["Bank", pack.get("bank") or "All banks on this host"],
        ["Generated at (UTC)", pack.get("generated_at", "")],
        ["Pack version", pack.get("version", 1)],
        ["Shadow mode", "on" if pack.get("shadow_mode") else "off"],
        [],
        ["Decisions", ""],
        ["Measure", "Value"],
        ["Total decisions", decisions.get("total", 0)],
        ["Approved", decisions.get("approve", 0)],
        ["Declined", decisions.get("decline", 0)],
        ["Shadow records", decisions.get("shadow", 0)],
        ["Total value (NGN)", f"{int(decisions.get('total_amount_kobo', 0)) / 100:.2f}"],
        ["Declined and shadow value (NGN)", f"{int(decisions.get('declined_amount_kobo', 0)) / 100:.2f}"],
        ["First decision (UTC)", decisions.get("first_at") or ""],
        ["Last decision (UTC)", decisions.get("last_at") or ""],
        ["Cards on file", pack.get("cards", 0)],
        ["Blocked merchants", pack.get("blocked_merchants", 0)],
        [],
        ["Why charges were declined or flagged", ""],
        ["Reason code", "Plain meaning", "Count"],
    ]
    by_reason = decisions.get("by_reason") or {}
    if by_reason:
        for code, count in sorted(by_reason.items(), key=lambda item: (-int(item[1]), str(item[0]))):
            rows.append([code, REASON_MEANING.get(code, "A rule in the guard raised this code."), count])
    else:
        rows.append(["None", "No decline or shadow record has been saved on this host yet.", 0])

    rows += [[], ["Merchants with the largest declined value", ""], ["Merchant ID", "Declines and flags", "Value (NGN)"]]
    for merchant in decisions.get("top_declined_merchants") or []:
        rows.append([merchant.get("merchant_id", ""), merchant.get("declines", 0), f"{int(merchant.get('amount', 0)) / 100:.2f}"])

    rows += [
        [],
        ["Record integrity", ""],
        ["Item", "Value", "What it means"],
        ["Hash chain", "Intact" if chain.get("intact") else "Broken", "Each row fingerprints the row before it"],
        ["Rows walked", chain.get("rows", 0), "Decision rows checked by the chain walk"],
        ["First break", chain.get("broken_at") if not chain.get("intact") else "None", "Decision where the chain stops matching"],
        ["Head hash", chain.get("head_hash") or "", "Fingerprint of the newest row"],
        ["Rows covered", decisions.get("rows", 0), "Decision rows inside the digest"],
        ["Rows digest", decisions.get("rows_digest", ""), "Fingerprint of all saved rows"],
        ["Pack signature", pack.get("signature", ""), "Fingerprint of this pack"],
        [],
        ["Readiness checks", ""],
        ["Result", "Check", "Detail"],
    ]
    for check in checks:
        rows.append(["Pass" if check.get("ok") else "Fail", check.get("name", ""), check.get("detail", "")])
    return _csv_text(rows)


def shadow_csv(report: dict, generated_at) -> str:
    rows: list[list] = [
        ["CardWatch NG - Shadow pilot report"],
        ["What the guard would have declined while shadow mode was on"],
        [],
        ["Document details", ""],
        ["Field", "Value"],
        ["Generated at (UTC)", generated_at],
        ["Shadow mode now", "on" if report.get("shadow_on_now") else "off"],
        [],
        ["Summary", ""],
        ["Measure", "Value"],
        ["Would-be declines", report.get("total", 0)],
        ["Value of those charges (NGN)", f"{int(report.get('total_amount_kobo', 0)) / 100:.2f}"],
        ["First record (UTC)", report.get("first_at") or ""],
        ["Last record (UTC)", report.get("last_at") or ""],
        [],
        ["By reason code", ""],
        ["Reason code", "Plain meaning", "Charges"],
    ]
    by_reason = report.get("by_reason") or {}
    if by_reason:
        for code, count in sorted(by_reason.items(), key=lambda item: (-int(item[1]), str(item[0]))):
            rows.append([code, REASON_MEANING.get(code, "A rule in the guard raised this code."), count])
    else:
        rows.append(["None", "No shadow record has been saved yet.", 0])

    rows += [[], ["By merchant", ""], ["Merchant ID", "Charges", "Value (NGN)"]]
    for merchant in report.get("by_merchant") or []:
        rows.append([merchant.get("merchant_id", ""), merchant.get("charges", 0), f"{int(merchant.get('amount', 0)) / 100:.2f}"])

    rows += [[], ["By card", ""], ["Card token", "Last four", "Charges"]]
    for card in report.get("by_card") or []:
        rows.append([card.get("token", ""), card.get("last4", "----"), card.get("charges", 0)])

    rows += [[], ["Recent shadow records", ""], ["Time (UTC)", "Decision ID", "Card token", "Merchant ID", "Amount (NGN)", "Reason codes"]]
    for row in report.get("recent") or []:
        created = getattr(row, "created_at", None)
        rows.append(
            [
                created.strftime("%Y-%m-%dT%H:%M:%SZ") if created else "",
                row.id,
                row.pan_token,
                row.merchant_id,
                f"{int(row.amount) / 100:.2f}",
                " ".join(row.reason_codes or []),
            ]
        )
    return _csv_text(rows)
