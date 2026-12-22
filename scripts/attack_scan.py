#!/usr/bin/env python3
"""Dynamic attack scan against a running CardWatch host.

Each check sends one request that a hostile client would send and looks at
the answer. The scan is read only on a shared host: it writes only inside the
public demo's cards and sandbox, like any visitor. On a bank install it needs
a signed in officer session and skips the demo only checks.

    python3 scripts/attack_scan.py --base-url http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import json
import re
import sys

import httpx

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str) -> None:
    RESULTS.append((bool(ok), name, detail))


def csrf_from(page: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', page)
    return match.group(1) if match else ""


def run(base_url: str, key: str | None) -> int:
    base = base_url.rstrip("/")
    client = httpx.Client(base_url=base, timeout=30.0, follow_redirects=False)

    # 1. Security headers on a page and on the API.
    page = client.get("/desk")
    headers_ok = all(
        header in page.headers
        for header in ("content-security-policy", "x-content-type-options", "x-frame-options", "referrer-policy")
    )
    check("Security headers on a page", headers_ok, f"status {page.status_code}, headers present: {headers_ok}")

    # 2. No key, wrong key, bad key shape. Use a client with no cookies, as an attacker would.
    anon = httpx.Client(base_url=base, timeout=30.0, follow_redirects=False)
    for label, header in [
        ("API with no key", {}),
        ("API with wrong key", {"X-API-Key": "cw_live_notarealkey000000000000"}),
        ("API with malformed key", {"X-API-Key": "<script>alert(1)</script>"}),
    ]:
        answer = anon.get("/v1/decisions", headers=header)
        check(label, answer.status_code == 401, f"status {answer.status_code}")

    # 3. Cross site form post without the token.
    answer = client.post("/cards/tok_sandbox_4242/freeze", data={"csrf_token": ""})
    check("Form post without CSRF token", answer.status_code == 403, f"status {answer.status_code}")

    # 4. SQL injection and XSS payloads in sign in and lookup fields.
    token = csrf_from(client.get("/mycard").text) or csrf_from(client.get("/desk").text)
    answer = client.post("/mycard/signin", data={"csrf_token": token, "token": "' OR '1'='1", "code": "AAAA-0000"})
    check("SQL injection in sign in refused", answer.status_code == 401, f"status {answer.status_code}")
    answer = client.post(
        "/mycard/signin",
        data={"csrf_token": token, "token": "tok_sandbox_4242", "code": "<script>alert(1)</script>"},
    )
    check("Script payload in sign in refused", answer.status_code == 401, f"status {answer.status_code}")

    # 5. Forged holder cookie shows no card.
    client.cookies.set("cw_holder", "tok_sandbox_4242.deadbeef")
    answer = client.get("/mycard")
    check("Forged card holder cookie refused", "Card ending" not in answer.text, f"status {answer.status_code}")
    client.cookies.delete("cw_holder")

    # 6. Path traversal and hidden files.
    for path in ["/static/../app/config.py", "/.env", "/.git/config", "/app/config.py"]:
        answer = client.get(path)
        check(f"Hidden path {path}", answer.status_code in (403, 404), f"status {answer.status_code}")

    # 7. Wrong method on the API.
    answer = client.put("/v1/authorise", json={})
    check("Wrong method refused", answer.status_code in (401, 405), f"status {answer.status_code}")

    # 8. Amount edge cases with a real sandbox key.
    if key is None:
        issued = client.post("/v1/keys", json={"label": "attack-scan"})
        key = issued.json().get("key") if issued.status_code == 201 else None
    if not key:
        check("Sandbox key issued for API checks", False, "could not issue a key")
        return report()
    api = {"X-API-Key": key}
    base_charge = {
        "mti": "0100",
        "stan": "900001",
        "pan_token": "tok_sandbox_4242",
        "merchant_id": "MRCH-STREAM",
        "amount": 250_000,
        "entry_mode": "ecom",
        "mit_indicator": "MIT",
    }
    for label, change, want in [
        ("Zero amount refused", {"amount": 0}, 422),
        ("Negative amount refused", {"amount": -500}, 422),
        ("Amount as text refused", {"amount": "lots"}, 422),
    ]:
        payload = dict(base_charge, **change)
        answer = client.post("/v1/authorise", json=payload, headers=api)
        check(label, answer.status_code == want, f"status {answer.status_code}")

    huge = dict(base_charge, amount=100_000_001, stan="900002")
    answer = client.post("/v1/authorise", json=huge, headers=api)
    body = answer.json() if answer.status_code == 200 else {}
    check(
        "Amount over the 1,000,000 naira limit declined",
        answer.status_code == 200 and body.get("decision") == "DECLINE" and "AMOUNT_OVER_LIMIT" in body.get("reason_codes", []),
        f"decision {body.get('decision')} {body.get('reason_codes')}",
    )

    unknown = dict(base_charge, pan_token="tok_does_not_exist", stan="900003")
    answer = client.post("/v1/authorise", json=unknown, headers=api)
    body = answer.json() if answer.status_code == 200 else {}
    check(
        "Unknown card token declined",
        body.get("decision") == "DECLINE" and "CARD_NOT_FOUND" in body.get("reason_codes", []),
        f"decision {body.get('decision')} {body.get('reason_codes')}",
    )

    # 9. Stored script text is escaped on every page that shows it.
    xss = '<script>alert("xss")</script>'
    client.get("/cards")
    page = client.get("/cards").text
    token = csrf_from(page)
    target = "tok_attack_xss_001"
    client.post("/cards", data={"csrf_token": token, "token": target, "last4": "9999"})
    client.post(
        f"/cards/{target}/notices",
        data={"csrf_token": token, "merchant_id": "MRCH-XSS", "merchant_name": xss, "amount": "5000", "hours": "48"},
    )
    answer = client.get("/cards")
    check(
        "Script in merchant name is escaped",
        xss not in answer.text and "&lt;script&gt;" in answer.text,
        "raw script present" if xss in answer.text else "escaped",
    )

    # 10. Bad ISO 8583 message gets 422 and moves no money.
    answer = client.post("/v1/iso8583", json={"message_hex": "DEADBEEF"}, headers=api)
    check("Bad ISO 8583 message refused", answer.status_code == 422, f"status {answer.status_code}")

    # 11. Evidence pack from another install or a changed pack fails.
    pack = client.get("/evidence/export.json").json()
    tampered = json.loads(json.dumps(pack))
    tampered["decisions"]["total"] = tampered["decisions"]["total"] + 1
    page = client.get("/evidence").text
    token = csrf_from(page)
    answer = client.post(
        "/evidence/verify",
        data={"csrf_token": token},
        files={"upload": ("pack.json", json.dumps(tampered).encode(), "application/json")},
    )
    check("Changed evidence pack fails the check", "signature does not match" in answer.text, f"status {answer.status_code}")

    # 12. No request answered with a server error.
    server_errors = 0
    for path in ["/", "/desk", "/guard", "/cards", "/mycard", "/sandbox", "/try", "/audit", "/evidence", "/shadow", "/install"]:
        answer = client.get(path)
        if answer.status_code >= 500:
            server_errors += 1
    check("Every public page answers without a server error", server_errors == 0, f"{server_errors} pages gave 5xx")
    return report()


def report() -> int:
    failed = 0
    for ok, name, detail in RESULTS:
        mark = "PASS" if ok else "FAIL"
        print(f"{mark}  {name}: {detail}")
        if not ok:
            failed += 1
    print(f"\n{len(RESULTS) - failed} passed, {failed} failed")
    return 1 if failed else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the dynamic attack scan")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--key", default=None, help="an existing sandbox API key, optional")
    args = parser.parse_args()
    raise SystemExit(run(args.base_url, args.key))


if __name__ == "__main__":
    main()
