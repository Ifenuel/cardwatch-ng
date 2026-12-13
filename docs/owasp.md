# OWASP check: what I have done, what I can prove, what is still open

I follow the OWASP Application Security Verification Standard at level 1, the level a bank's
supplier review usually asks for first. Each line below says where the project stands and the
test that proves it.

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
| Audit trail an outsider can verify | Open. Records exist, but nobody can prove they were not edited | none |
| Malware upload | Not applicable. The service takes no files | none |

## What is still open

1. A free API key means anyone can make one. That suits a public demo and not a bank. A bank
   install would issue keys only from inside its own network.
2. Charge records are not signed. A bank cannot yet prove to an outside auditor that nobody
   edited them. A hash chain over the decision log closes this, and it is my next security
   piece.
3. I have not run OWASP ZAP against the site. It needs a Java runtime I do not have here, and
   it should run against a staging address before a pilot.
4. No outside person has tested this. A bank will bring its own tester, and that is the right
   way to end the process.
