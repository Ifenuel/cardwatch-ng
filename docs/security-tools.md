# The security tools I run on CardWatch

Every tool below runs on my machine before I deploy. The list is here so a reviewer can run
the same checks and get the same answers.

## What runs on every change

`python -m pytest` runs the full suite. They cover the guard decisions, the amount limit, the
screens, the API, the forms, the sign-in, the bank isolation, the card holder page, the
evidence pack and the shadow report. A failure stops the release.

`sh tools/security_scan.sh` runs two tools:

- **bandit** reads my own Python for risky calls: shell use, weak hashing, hard-coded
  secrets, bare excepts. Current result: 0 high, 0 medium, 2 low.
- **OSV** checks every pinned package in `requirements.txt` against the public vulnerability
  database. Current result: 0 advisories across 10 packages.

`python3 scripts/attack_scan.py` sends hostile requests to a running host: missing and wrong
API keys, a missing form token, SQL injection and script payloads, a forged holder cookie,
hidden paths, wrong methods, bad amounts, bad ISO 8583 input and a changed evidence pack.
It prints PASS or FAIL for each check and exits non zero on a failure.

`python3 scripts/restore_drill.py` backs up a SQLite database, restores it over the live
file and checks the decision count, card count, chain result and readiness checks against
the state before the drill.

## What I ran against the live site

**Wapiti** crawls the running site and sends the first attacks a stranger sends: content
policy, cross-site form posts, script injection, SQL injection, backup files, open redirects.
Current result: 0 findings. Run it like this:

```
wapiti -u https://cardwatch-ng.vercel.app/ -m "headers,csp,csrf,xss,sql,backup,files,redirect" \
  --scope domain -f json -o audit/
```

**OWASP ZAP 2.17.1** crawls the site and runs a wider active scan, then writes an HTML
report. It needs Java 21. Current result: 0 high, 0 medium, 0 low, 3 informational notes.
Install and run it like this:

```
curl -L -o jre.tar.gz "https://api.adoptium.net/v3/binary/latest/21/ga/linux/x64/jre/hotspot/normal/eclipse"
tar xzf jre.tar.gz
curl -L -o zap.tar.gz https://github.com/zaproxy/zaproxy/releases/download/v2.17.1/ZAP_2.17.1_Linux.tar.gz
tar xzf zap.tar.gz
JAVA_HOME=$PWD/jdk-21.0.13.1+2-jre PATH=$JAVA_HOME/bin:$PATH \
  ./ZAP_2.17.1/zap.sh -cmd -autorun tools/zap-plan.yaml
```

The plan in `tools/zap-plan.yaml` crawls the site, waits for the passive rules to finish,
runs the active scan for three minutes and writes `zap-report.html`.

My own checks run beside it. `audit/audit.py` makes 35 requests against the live site: every
page, every status code and every protective header. `audit/buttons.py` presses 16 buttons.
`audit/deep.py` follows every link.

## What I check by hand before a release

- a card number sent to /try is used once and no digit of it is saved
- a charge posted from another site is refused
- a signed-out visitor is sent to the sign-in page
- a second bank cannot see or freeze the first bank's cards

## Where the standard sits

I follow the OWASP Application Security Verification Standard at level 1: slow password
hashing, HttpOnly and SameSite cookies, a signed session, a token on every form, a key on
every API call, parameters never built into SQL, escaped output, protective headers on every
answer, and no stack trace shown to a visitor.

## Before a bank pilot

A dynamic scan runs against a staging address that holds no customer data, and the bank runs
its own test. I do not claim either has happened.
