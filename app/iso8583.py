"""A small ISO 8583 profile for a tokenised card switch.

This module speaks the message shape a card switch uses. It does not guess
fields. It reads and writes a fixed subset and refuses anything else.

Fields in this profile:

    2   card token (LLVAR, up to 64). The real card number never enters this system.
    3   processing code, 6 digits
    4   amount in kobo, 12 digits
    7   transmission date and time, 10 digits (MMDDhhmmss)
    11  system trace audit number (STAN), 6 digits
    18  merchant category code, 4 digits
    22  point of service entry mode, 3 digits. 051 and 059 mean web.
    37  retrieval reference number, 12 characters
    38  authorisation code, 6 characters (responses only)
    39  response code, 2 digits (responses only)
    41  terminal id, 8 characters
    42  merchant id, 15 characters
    48  additional data (LLVAR). Our profile carries "MIT=CIT;3DS=Y".
    49  currency code, 3 digits (566 is naira)

A message is: 4 ASCII digits of MTI, an 8 byte bitmap, then each field the
bitmap marks, in field order. The adapter turns a 0100 into a Charge and a
Decision into a 0110. A switch that uses another dialect maps its fields here
in one place instead of changing the guard.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import guard


class IsoError(ValueError):
    """The message is not valid for this profile."""


@dataclass(frozen=True)
class FieldSpec:
    length: int
    kind: str  # "fixed" or "llvar"
    numeric: bool = False


FIELDS: dict[int, FieldSpec] = {
    2: FieldSpec(64, "llvar", numeric=False),
    3: FieldSpec(6, "fixed", numeric=True),
    4: FieldSpec(12, "fixed", numeric=True),
    7: FieldSpec(10, "fixed", numeric=True),
    11: FieldSpec(6, "fixed", numeric=True),
    18: FieldSpec(4, "fixed", numeric=True),
    22: FieldSpec(3, "fixed", numeric=True),
    37: FieldSpec(12, "fixed", numeric=False),
    38: FieldSpec(6, "fixed", numeric=False),
    39: FieldSpec(2, "fixed", numeric=True),
    41: FieldSpec(8, "fixed", numeric=False),
    42: FieldSpec(15, "fixed", numeric=False),
    48: FieldSpec(999, "llvar", numeric=False),
    49: FieldSpec(3, "fixed", numeric=True),
}

REQUEST_FIELDS = {2, 3, 4, 7, 11, 22, 42, 49}
RESPONSE_ECHO = [2, 3, 4, 7, 11, 37, 41, 42, 49]

CURRENCIES = {"566": "NGN", "840": "USD", "826": "GBP", "978": "EUR"}

# Point of service entry mode in our profile.
ENTRY_MODES = {
    "051": "ecom",
    "052": "ecom",
    "059": "ecom",
    "071": "contactless",
    "012": "chip",
    "791": "token",
}


def _bitmap(fields: list[int]) -> bytes:
    value = 0
    for number in fields:
        if not 2 <= number <= 64:
            raise IsoError(f"field {number} is outside the primary bitmap")
        value |= 1 << (64 - number)
    return value.to_bytes(8, "big")


def _read_bitmap(bitmap: bytes) -> list[int]:
    value = int.from_bytes(bitmap, "big")
    if value & (1 << 63):
        raise IsoError("a secondary bitmap is not supported by this profile")
    return [number for number in range(2, 65) if value & (1 << (64 - number))]


def encode(fields: dict[int, str | int], mti: str = "0100") -> bytes:
    """Build a message from fields. Raises IsoError when a value does not fit."""
    if len(str(mti)) != 4 or not str(mti).isdigit():
        raise IsoError("MTI must be four digits")
    numbers = sorted(fields)
    for number in numbers:
        if number not in FIELDS:
            raise IsoError(f"field {number} is not in this profile")
    out = bytearray(str(mti).encode("ascii"))
    out.extend(_bitmap(numbers))
    for number in numbers:
        spec = FIELDS[number]
        text = str(fields[number])
        if spec.numeric and not text.isdigit():
            raise IsoError(f"field {number} must be digits")
        if spec.kind == "fixed":
            if len(text) > spec.length:
                raise IsoError(f"field {number} is longer than {spec.length}")
            text = text.rjust(spec.length, "0") if spec.numeric else text.ljust(spec.length)
            out.extend(text.encode("ascii"))
        else:
            if len(text) > spec.length:
                raise IsoError(f"field {number} is longer than {spec.length}")
            if len(text) > 99:
                raise IsoError(f"field {number} is too long for a one byte length prefix")
            out.append(len(text))
            out.extend(text.encode("ascii"))
    return bytes(out)


def decode(raw: bytes) -> tuple[str, dict[int, str]]:
    """Read a message. The MTI and a dict of field number to text come back."""
    if len(raw) < 12:
        raise IsoError("message is shorter than an MTI and a bitmap")
    try:
        mti = raw[:4].decode("ascii")
    except UnicodeDecodeError as exc:
        raise IsoError("MTI is not ASCII") from exc
    if not mti.isdigit():
        raise IsoError("MTI must be four digits")
    numbers = _read_bitmap(raw[4:12])
    fields: dict[int, str] = {}
    at = 12
    for number in numbers:
        spec = FIELDS.get(number)
        if spec is None:
            raise IsoError(f"field {number} is not in this profile")
        if spec.kind == "fixed":
            end = at + spec.length
            if end > len(raw):
                raise IsoError(f"field {number} is cut short")
            text = raw[at:end].decode("ascii", "replace")
            at = end
        else:
            if at >= len(raw):
                raise IsoError(f"field {number} has no length byte")
            length = raw[at]
            at += 1
            if length > spec.length:
                raise IsoError(f"field {number} is longer than {spec.length}")
            end = at + length
            if end > len(raw):
                raise IsoError(f"field {number} is cut short")
            text = raw[at:end].decode("ascii", "replace")
            at = end
        fields[number] = text.strip() if not spec.numeric else text
    if at != len(raw):
        raise IsoError("message has bytes after the last field")
    return mti, fields


def _additional(fields: dict[int, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    text = (fields.get(48) or "").strip()
    for part in text.split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            result[key.strip().upper()] = value.strip().upper()
    return result


def charge_from_iso(raw: bytes) -> guard.Charge:
    """Turn a 0100 message into a guard Charge. Nothing else is accepted."""
    mti, fields = decode(raw)
    if mti not in {"0100", "0101"}:
        raise IsoError("only an authorisation request (0100) is accepted here")
    missing = sorted(number for number in REQUEST_FIELDS if number not in fields)
    if missing:
        raise IsoError("missing required field(s): " + ", ".join(str(number) for number in missing))
    try:
        amount = int(fields[4])
    except ValueError as exc:
        raise IsoError("field 4 must be an amount in kobo") from exc
    if amount <= 0:
        raise IsoError("amount must be above zero")
    entry = ENTRY_MODES.get(fields.get(22, ""), "ecom")
    extra = _additional(fields)
    mit = extra.get("MIT") or "CIT"
    three_ds = extra.get("3DS") or None
    return guard.Charge(
        mti=mti,
        stan=fields.get(11, "000000"),
        pan_token=fields.get(2, ""),
        merchant_id=fields.get(42, "").strip(),
        amount=amount,
        currency=CURRENCIES.get(fields.get(49, "566"), "NGN"),
        entry_mode=entry,
        mit_indicator=mit,
        network_transaction_id=fields.get(37) or None,
        three_ds=three_ds,
    )


def response_code(decision: guard.Decision) -> str:
    """ISO response code: 00 approved, 05 declined. No other value is invented."""
    return "00" if decision.decision == "APPROVE" else "05"


def build_response(raw: bytes, decision: guard.Decision) -> bytes:
    """Echo the request identifiers and add the decision."""
    mti, request_fields = decode(raw)
    reply_mti = f"{int(mti) + 10:04d}" if mti in {"0100", "0101"} else "0110"
    fields: dict[int, str] = {}
    for number in RESPONSE_ECHO:
        if number in request_fields:
            fields[number] = request_fields[number]
    fields[38] = f"{decision.decision_id or 0:06d}"[-6:]
    fields[39] = response_code(decision)
    return encode(fields, mti=reply_mti)
