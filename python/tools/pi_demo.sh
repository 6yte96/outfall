#!/usr/bin/env bash
# Remote plans, worker implements — through pi, in two phases.
#
#   ./tools/pi_demo.sh [task-file] [workspace]
#
# Phase 1 is a prose turn (--no-tools): the local worker may DELEGATE and the
# remote writes the plan. Phase 2 is an agentic turn: the local worker emits
# tool calls and *pi* executes them. Outfall executes nothing; the remote never
# sees a tool.
#
# Requires: pi configured with `outfall connect pi` (provider "outfall"), a
# running gateway, and uv.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TASK_FILE="${1:-$HERE/agent_loop_task.txt}"
WORKSPACE="${2:-/tmp/outfall-pi-demo}"
PROVIDER="${OUTFALL_PI_PROVIDER:-outfall}"
MODEL="${OUTFALL_PI_MODEL:-router}"

command -v pi >/dev/null || { echo "pi is not on PATH"; exit 1; }
rm -rf "$WORKSPACE"
mkdir -p "$WORKSPACE"

echo "== phase 1: plan (no tools; delegation allowed) =="
pi --provider "$PROVIDER" --model "$MODEL" --no-tools --no-session -p \
  --system-prompt "You are a planning client. Follow the user's format request exactly." \
  "$(cat "$TASK_FILE")" > "$WORKSPACE/plan.md"
echo "plan: $(wc -c < "$WORKSPACE/plan.md") chars"

echo "== normalise the plan to file bodies (a 4K worker cannot hold the analysis) =="
uv run --project "$HERE/.." python - "$WORKSPACE/plan.md" "$WORKSPACE/files.md" "$HERE/agent_loop.py" <<'PY'
import importlib.util
import sys

spec = importlib.util.spec_from_file_location("agent_loop", sys.argv[3])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

plan = open(sys.argv[1], encoding="utf-8").read()
files = module.extract_files(plan)
if not files:
    sys.exit("the remote plan named no files; check plan.md")
with open(sys.argv[2], "w", encoding="utf-8") as out:
    out.write("\n\n".join(f"--- {path} ---\n{content.strip()}" for path, content in files))
print("files:", ", ".join(f"{path} ({len(content)} chars)" for path, content in files))
PY

echo "== phase 2: apply (worker emits calls; pi executes) =="
cd "$WORKSPACE"
pi --provider "$PROVIDER" --model "$MODEL" --no-session -p --tools write,bash \
  --system-prompt "You implement approved plans with tools. Write each file exactly as given, then run the tests. Do not describe; act." \
  "The approved files are below. Call write for each one with the exact content, then run
python -m pytest -q with bash. Do not add, remove or reword anything.

$(cat files.md)" > /dev/null

echo "== verify (the harness runs the tests) =="
set +e
uv run --project "$HERE/.." python - "$WORKSPACE" "$HERE/agent_loop.py" <<'PY'
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("agent_loop", sys.argv[2])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

ok, report = module.verify_workspace(Path(sys.argv[1]))
print(report[-1500:])
print("VERIFICATION:", "PASS" if ok else "FAIL")
raise SystemExit(0 if ok else 1)
PY
rc=$?
set -e
if [ "$rc" -ne 0 ]; then
  exit 1
fi
echo "workspace: $WORKSPACE"
