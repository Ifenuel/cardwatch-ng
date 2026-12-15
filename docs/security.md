# Security tools I use on this project

Run them together: `sh tools/security_scan.sh`

## 1. bandit: static scan of my own Python

It looks for risky calls: shell use, weak hashing, bare excepts, hard-coded secrets.

Result: **0 high, 0 medium, 2 low**. The two low findings are bare `except` clauses in the
counter store, where a failed counter call must not take the site down.

## 2. OSV: my dependency list against the public vulnerability database

Every pinned package in `requirements.txt` goes to the OSV database, and the answer is read
per version.

Result before: **18 advisories** in jinja2 3.1.5, python-multipart 0.0.20 and pytest 8.3.4.
Result now: **10 packages checked, 0 advisories**, after moving to jinja2 3.1.6,
python-multipart 0.0.34 and pytest 9.2.0.

## 3. Attack tests I keep, so they stay fixed

`tests/test_security.py` holds the first attacks a stranger tries: no key, a forged key, SQL
injection in the merchant field, a script tag in a form, a cancel for an agreement that does
not exist, a broken JSON body, and a check that no page prints a stack trace.

## 4. What runs on every release

111 automated tests, 35 live checks against the deployed site, 16 button presses on the same
site, and a crawl of every link, so a dead link cannot ship.

## 5. Wapiti: a dynamic scan of the running site

I ran Wapiti 3.2.3 against the live site. It crawls every page, sends the first attacks a
stranger sends, and reports what answers.

First run: 7 findings.
- 2 content policy findings: `script-src` allowed inline script, and `object-src` was not
  closed.
- 5 cross-site form findings: no token on the forms in /guard, /guard/mandates, /sandbox
  and /try.

What I changed: every inline script moved to its own file, so `script-src` is now `'self'`
and `object-src` is `'none'`. A form posted from another site now gets a 403 before it runs,
checked against the Origin in the request. I tested seven pages after the change: all 200,
no console errors, the theme switch and the message box still work.

Second run: 0 content policy findings. 5 findings stay: the forms still carry no token. A
browser form from another site is already refused, but a token is the stronger answer and it
is the next thing I add.

## 6. What is not done yet

I followed OWASP ASVS Level 1 and scanned the site with Wapiti, so the OWASP checks I could run are done. I have not run OWASP ZAP yet. It needs a Java runtime I do not have here, and it should run against a staging address, not the public demo. No outside person has tested it yet. ZAP and an outside test both come before a bank pilot.
