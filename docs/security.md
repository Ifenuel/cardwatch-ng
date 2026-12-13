# The security tools on this project, and what they said

Run all of it with one command: `sh tools/security_scan.sh`

## 1. bandit: static scan of our own Python

Finds risky calls in our code: shell use, weak hashing, bare excepts, hard-coded secrets.

Result on this repository: **0 high, 0 medium, 2 low**. Both low findings are bare `except`
clauses in the counter store, where a failed counter call must not take the site down.

## 2. OSV: the dependency list against the public vulnerability database

Every pinned package in `requirements.txt` is sent to the OSV database and the answer is
read per version.

Result before: **18 advisories** across jinja2 3.1.5, python-multipart 0.0.20 and pytest 8.3.4.
Result now: **10 packages checked, 0 advisories**, after jinja2 3.1.6, python-multipart 0.0.34
and pytest 9.2.0.

## 3. The attack tests, kept so they stay fixed

`tests/test_security.py` holds the first attacks a stranger tries: no key, a forged key, SQL
injection in the merchant field, a script tag in a form, a cancel for an agreement that does
not exist, a broken JSON body, and a check that no page prints a stack trace.

## 4. What else runs on every release

103 automated tests, 35 live checks against the deployed site, 16 button presses against the
same site, and a crawl of every link, so a dead link cannot ship.

## 5. What is not covered yet

No dynamic web scanner such as OWASP ZAP has run against the site yet. That is the next tool
to add, and it should run against a staging address, not the public demo. No outside
penetration test either. A bank will ask for one before a pilot.
