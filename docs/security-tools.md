# The security tools I run on CardWatch

Every tool below runs on my machine before I deploy. The list is here so a reviewer can run
the same checks and get the same answers.

## What runs on every change

`python -m pytest` runs 126 tests. They cover the guard decisions, the amount limit, the
screens, the API, the forms, the sign-in and the bank isolation. A failure stops the release.

`sh tools/security_scan.sh` runs two tools:

- **bandit** reads my own Python for risky calls: shell use, weak hashing, hard-coded
  secrets, bare excepts. Current result: 0 high, 0 medium, 2 low.
- **OSV** checks every pinned package in `requirements.txt` against the public vulnerability
  database. Current result: 0 advisories across 10 packages.

## What I ran against the live site

**Wapiti** crawls the running site and sends the first attacks a stranger sends: content
policy, cross-site form posts, script injection, SQL injection, backup files, open redirects.
Current result: 0 findings. Run it like this:

```
wapiti -u https://cardwatch-ng.vercel.app/ -m "headers,csp,csrf,xss,sql,backup,files,redirect" \
  --scope domain -f json -o audit/
```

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
