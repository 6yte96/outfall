"""Checks that every "after" string on the landing page is byte-identical to what
Alone Router's own privacy code produces.

The page claims its demo is real output. That claim decays silently: change a
pattern in `privacy/generalise.py` and the marketing copy starts lying, with
nothing failing. This script is the tripwire.

Run with a Python interpreter that can import `alone_router`:
    cd python && uv run python ../landing-nextjs/tools/verify_simulator.py
"""

import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TS_FILE = HERE.parent / "lib" / "simulator.ts"

# Mirrors SCENARIOS in lib/simulator.ts. Kept as a separate literal so a typo on
# either side shows up as a mismatch rather than being silently shared.
CASES = {
    "code": (
        "Refactor src/auth/login.ts in the acme-portal repo. It sends the user's "
        "full card number to our payments API and leaks it on the error path."
    ),
    "infra": (
        "The deployment at https://internal.acme-corp.net/admin fails on 10.4.2.9 "
        "because NODE_ENV and DATABASE_URL are set wrong. Look at "
        "/home/dana/work/acme-portal/manifests/prod.yaml"
    ),
    "pii": (
        "Review Sarah Chen (sarah.chen@acme.io)'s case ACME-4471. DOB 1984-11-03, "
        "policy #99102948-TX, contact +1 415-555-0142."
    ),
}

RUNNER = """
import json, sys
from alone_router.privacy.detector import detect_critical_info, redact_text
from alone_router.privacy.generalise import generalise

cases = json.loads(sys.stdin.read())
out = {}
for name, text in cases.items():
    stage1 = generalise(text).text
    out[name] = {"generalised": stage1, "final": redact_text(stage1, detect_critical_info(stage1))}
print(json.dumps(out))
"""


def declared_after(source: str) -> dict[str, str]:
    """Pull the `after:` string of each scenario out of the TypeScript source."""
    found: dict[str, str] = {}
    # Scenario blocks are `id: "x", ... after: "..."` / `"..." + "..."`.
    for match in re.finditer(
        r'id:\s*"(\w+)",(.*?)generalised:', source, re.DOTALL
    ):
        name, body = match.group(1), match.group(2)
        after = re.search(r"after:\s*((?:\s*\"(?:[^\"\\]|\\.)*\"\s*\+?)+)", body)
        if not after:
            continue
        parts = re.findall(r'"((?:[^"\\]|\\.)*)"', after.group(1))
        found[name] = "".join(parts).replace("\\'", "'").replace('\\"', '"')
    return found


def main() -> int:
    if not TS_FILE.exists():
        print(f"error: {TS_FILE} not found", file=sys.stderr)
        return 2

    source = TS_FILE.read_text()
    declared = declared_after(source)

    proc = subprocess.run(
        [sys.executable, "-c", RUNNER],
        input=json.dumps(CASES),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        print("error: could not run the privacy code:", proc.stderr.strip(), file=sys.stderr)
        return 2
    actual = json.loads(proc.stdout)

    failures = 0
    for name, text in CASES.items():
        if name not in declared:
            print(f"  MISSING  scenario {name!r} not found in simulator.ts")
            failures += 1
            continue
        want = actual[name]["final"]
        got = declared[name]
        if got == want:
            print(f"  OK       {name}")
        else:
            failures += 1
            print(f"  MISMATCH {name}")
            print(f"    page:  {got}")
            print(f"    code:  {want}")

    if failures:
        print(
            f"\n{failures} mismatch(es). The landing page is showing output the "
            "gate does not produce."
        )
        return 1
    print(f"\nAll {len(CASES)} scenarios match real output from the privacy code.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())