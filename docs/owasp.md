# OWASP check: what is done, what is tested, what is open

This follows the OWASP Application Security Verification Standard at level 1, the level a
bank's supplier review usually asks for first. Each line says where we stand and how it is
proven.

| Area | State | Proof |
|---|---|---|
| Passwords stored safely | Pass. Slow hash, own salt, 200,000 rounds | `tests/test_setup.py` |
| No default password | Pass. The setup command asks for one | `app/setup.py` |
| Cookie flags | Pass. HttpOnly, SameSite=Lax, Secure on HTTPS | `tests/test_owasp.py` |
| Signed session value | Pass. The value carries an HMAC tag | `app/security.py` |
| API needs a key | Pass. No key or a forged key is refused | `tests/test_security.py` |
| SQL injection | Pass. Every query goes through the object mapper | `tests/test_security.py` |
| Script in a field | Pass. Escaped, never printed back | `tests/test_security.py` |
| Amount and card input | Pass. Bad amounts refused, check digit required | `tests/test_visitor.py` |
| Card number never stored | Pass. Used once, then dropped; no digit kept | `tests/test_visitor.py` |
| No stack trace to a visitor | Pass. Every route answers in plain words | `tests/test_security.py` |
| Every decision recorded | Pass. Reason codes, agreement and latency | `tests/test_guard.py` |
| Protective headers | Pass. Sent on every answer | `tests/test_owasp.py` |
| No wildcard cross-origin | Pass. Another origin gets no answer | `tests/test_owasp.py` |
| Dependency risk | Pass today. 10 packages, 0 advisories | `tools/osv_check.py` |
| Static analysis | Pass. 0 high, 0 medium, 2 low | `tools/security_scan.sh` |
| Anti-automation | Partly. 100 calls a minute per key, and a key is free | `app/api.py` |
| Audit trail an outsider can verify | Open. Records exist but are not signed | none |
| Malware upload | Not applicable. The service takes no files | none |

## What is open, in plain words

1. A free API key means a stranger can create one. Fine for a demo, wrong for a bank. A bank
   install would issue keys only from inside the network.
2. Charge records are not signed, so a bank cannot prove to an outside auditor that nobody
   edited them. A hash chain over the decision log would close this.
3. No dynamic scanner has run against the site. The usual tool is OWASP ZAP, and it needs a
   Java runtime, which this build machine does not have. It should run against a staging
   address before a pilot.
4. No outside penetration test yet. A bank will run its own, and should.
