"""Check every pinned dependency against the OSV vulnerability database."""
import json
import re
import sys
import urllib.request

pins = [line.strip() for line in open("requirements.txt") if "==" in line and not line.startswith("#")]
queries = []
for line in pins:
    name, version = line.split("==")[:2]
    queries.append({"package": {"name": re.split(r"[\[;]", name)[0].strip(), "ecosystem": "PyPI"}, "version": version.split(";")[0].strip()})

request = urllib.request.Request(
    "https://api.osv.dev/v1/querybatch",
    data=json.dumps({"queries": queries}).encode(),
    headers={"content-type": "application/json"},
)
results = json.load(urllib.request.urlopen(request, timeout=60)).get("results", [])
hits = 0
for pin, result in zip(pins, results):
    for found in result.get("vulns") or []:
        hits += 1
        print(f"VULNERABLE {pin} {found.get('id')} {(found.get('summary') or '')[:80]}")
print(f"{len(pins)} packages checked, {hits} advisories")
sys.exit(1 if hits else 0)
