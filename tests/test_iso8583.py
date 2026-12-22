"""The ISO 8583 profile and the switch endpoint."""
import pytest

from app import iso8583


def request_fields(overrides=None):
    fields = {
        2: "tok_sandbox_4242",
        3: "000000",
        4: "250000",
        7: "1222081500",
        11: "000001",
        22: "051",
        42: "MRCH-STREAM",
        48: "MIT=MIT",
        49: "566",
    }
    fields.update(overrides or {})
    return fields


def test_encode_and_decode_round_trip():
    raw = iso8583.encode(request_fields())
    mti, fields = iso8583.decode(raw)
    assert mti == "0100"
    assert fields[2] == "tok_sandbox_4242"
    assert fields[4] == "000000250000"
    assert fields[42] == "MRCH-STREAM"
    assert fields[48] == "MIT=MIT"


def test_bitmap_sets_the_expected_bits():
    raw = iso8583.encode(request_fields())
    bitmap = raw[4:12]
    assert bitmap[0] & 0x40  # field 2
    assert not bitmap[0] & 0x80  # no secondary bitmap
    assert iso8583.decode(raw)[1][49] == "566"


def test_bad_or_short_messages_are_refused():
    with pytest.raises(iso8583.IsoError):
        iso8583.decode(b"0100")
    raw = iso8583.encode(request_fields())
    with pytest.raises(iso8583.IsoError):
        iso8583.decode(raw[:-2])
    with pytest.raises(iso8583.IsoError):
        iso8583.encode(request_fields(), mti="100")


def test_charge_from_iso_maps_the_fields():
    charge = iso8583.charge_from_iso(iso8583.encode(request_fields({48: "MIT=CIT;3DS=Y"})))
    assert charge.pan_token == "tok_sandbox_4242"
    assert charge.merchant_id == "MRCH-STREAM"
    assert charge.amount == 250_000
    assert charge.currency == "NGN"
    assert charge.entry_mode == "ecom"
    assert charge.mit_indicator == "CIT"
    assert charge.three_ds == "Y"


def test_a_message_missing_a_required_field_is_refused():
    fields = request_fields()
    fields.pop(42)
    with pytest.raises(iso8583.IsoError):
        iso8583.charge_from_iso(iso8583.encode(fields))


def test_iso_endpoint_approves_a_merchant_charge_and_returns_a_0110(browser, loaded):
    key = browser.post("/v1/keys", json={"label": "iso"}).json()["key"]
    raw = iso8583.encode(request_fields())
    answer = browser.post(
        "/v1/iso8583", headers={"X-API-Key": key}, json={"message_hex": raw.hex()}
    )
    assert answer.status_code == 200
    body = answer.json()
    assert body["decision"] == "APPROVE"
    assert body["response_code"] == "00"
    reply = bytes.fromhex(body["response_hex"])
    mti, fields = iso8583.decode(reply)
    assert mti == "0110"
    assert fields[39] == "00"
    assert fields[2] == "tok_sandbox_4242"
    assert fields[4] == "000000250000"
    assert fields[11] == "000001"


def test_iso_endpoint_declines_with_05_and_names_the_reason(browser, loaded):
    key = browser.post("/v1/keys", json={"label": "iso"}).json()["key"]
    raw = iso8583.encode(request_fields({42: "MRCH-NO-MANDATE"}))
    answer = browser.post(
        "/v1/iso8583", headers={"X-API-Key": key}, json={"message_hex": raw.hex()}
    )
    body = answer.json()
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["NO_MANDATE"]
    assert body["response_code"] == "05"
    assert iso8583.decode(bytes.fromhex(body["response_hex"]))[1][39] == "05"


def test_iso_endpoint_requires_a_second_factor_for_a_web_charge(browser, loaded):
    key = browser.post("/v1/keys", json={"label": "iso"}).json()["key"]
    raw = iso8583.encode(request_fields({2: "tok_sandbox_1881", 42: "MRCH-WEB", 48: "MIT=CIT"}))
    body = browser.post(
        "/v1/iso8583", headers={"X-API-Key": key}, json={"message_hex": raw.hex()}
    ).json()
    assert body["decision"] == "DECLINE"
    assert body["reason_codes"] == ["SECOND_FACTOR_MISSING"]


def test_iso_endpoint_refuses_bad_hex_and_bad_messages(browser, loaded):
    key = browser.post("/v1/keys", json={"label": "iso"}).json()["key"]
    bad_hex = browser.post("/v1/iso8583", headers={"X-API-Key": key}, json={"message_hex": "zz"})
    assert bad_hex.status_code == 422
    short = browser.post("/v1/iso8583", headers={"X-API-Key": key}, json={"message_hex": "0100"})
    assert short.status_code == 422


def test_iso_endpoint_needs_a_key_or_session(client, loaded):
    raw = iso8583.encode(request_fields())
    answer = client.post("/v1/iso8583", json={"message_hex": raw.hex()})
    assert answer.status_code == 401
