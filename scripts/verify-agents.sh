#!/usr/bin/env bash
# Verify that the Outfall team modes and contracts are in sync.
# Usage: scripts/verify-agents.sh [repo-root]
#
# OpenCode has no agent-order field and sorts primary modes by ID. The modes use
# clean names, so Tab+Shift is alphabetical; the workflow order is documented in
# agents/README.md. Numbers and leading spaces are deliberately rejected.

set -uo pipefail

ROOT="${1:-$(cd "$(dirname "$0")/.." && pwd)}"
cd "$ROOT" || { echo "no repo at $ROOT"; exit 1; }

ROLE_NAMES=(product-designer solution-architect systems-engineer training-engineer verification-demo workforce-maintainer)
MODE_IDS=("Product Designer" "Solution Architect" "Systems Engineer" "Training Engineer" "Verification Demo" "Workforce Maintainer")

fail=0
ok()  { printf 'ok    %s\n' "$*"; }
bad() { printf 'FAIL  %s\n' "$*"; fail=1; }

echo "Repo: $ROOT"
echo ""

for i in "${!ROLE_NAMES[@]}"; do
  role="${ROLE_NAMES[$i]}"
  mode="${MODE_IDS[$i]}"
  if [ -f "agents/$role.md" ]; then ok "agents/$role.md"; else bad "missing agents/$role.md"; fi
  if [ -f ".opencode/agents/$mode.md" ]; then ok ".opencode/agents/$mode.md"; else bad "missing .opencode/agents/$mode.md"; fi
  if [ -f "agents/$role.md" ] && grep -qF "**Mode:** \`$mode\`" "agents/$role.md"; then
    ok "$role contract names mode: $mode"
  else
    bad "agents/$role.md does not name mode: $mode"
  fi
done

echo ""
for i in "${!ROLE_NAMES[@]}"; do
  mode="${MODE_IDS[$i]}"
  mode_file=".opencode/agents/$mode.md"
  [ -f "$mode_file" ] || continue
  if grep -qE '^mode:[[:space:]]*primary$' "$mode_file"; then
    ok "$mode is a primary mode"
  else
    bad "$mode is not mode: primary"
  fi
  if grep -q 'effect: allow' "$mode_file"; then
    ok "$mode declares a write scope"
  else
    bad "$mode has no explicit write scope"
  fi
  if grep -qE 'resource:[[:space:]]*"(~/|/home/|/Users/)' "$mode_file"; then
    bad "$mode uses a tilde or absolute internal edit scope"
  else
    ok "$mode uses workspace-relative internal paths"
  fi
done

echo ""
if [ -f ".opencode/opencode.json" ] && grep -qE '"default_agent"[[:space:]]*:[[:space:]]*"plan"' ".opencode/opencode.json"; then
  ok "default agent is plan"
else
  bad "default agent is not plan (expected .opencode/opencode.json)"
fi

echo ""
if command -v opencode >/dev/null 2>&1; then
  registered=$(
    { opencode --standalone debug agents 2>/dev/null || opencode debug agents 2>/dev/null; } |
    python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
except Exception:
    print("")
    raise SystemExit
ids = {a.get("id") for a in data if isinstance(a, dict)}
modes = ["Product Designer", "Solution Architect", "Systems Engineer", "Training Engineer", "Verification Demo", "Workforce Maintainer"]
print(" ".join(m for m in modes if m in ids))
'
  )
  for mode in "${MODE_IDS[@]}"; do
    case " $registered " in
      *" $mode "*) ok "registered: $mode" ;;
      *) bad "not registered with OpenCode: $mode" ;;
    esac
  done
else
  echo "skip  opencode not on PATH"
fi

echo ""
stale=""
for role in "${ROLE_NAMES[@]}"; do
  if [ -f ".opencode/agents/$role.md" ]; then
    stale+="hyphenated mode file: .opencode/agents/$role.md"$'\n'
  fi
done
numeric=$(find .opencode/agents -maxdepth 1 -type f -name '[0-9]*.md' -print 2>/dev/null || true)
if [ -n "$numeric" ]; then
  stale+="numeric mode file: $numeric"$'\n'
fi
leading=$(find .opencode/agents -maxdepth 1 -type f -name ' *.md' -print 2>/dev/null || true)
if [ -n "$leading" ]; then
  stale+="leading-space mode file: $leading"$'\n'
fi
legacy=$(grep -rn --include='*.md' -E '(^|/)agents/(worker|architect|auditor)\.md|\.opencode/agents/(worker|architect|auditor)\.md' agents .opencode 2>/dev/null || true)
if [ -n "$legacy" ]; then
  stale+="$legacy"$'\n'
fi
if [ -n "$stale" ]; then
  bad "stale or unprefixed mode references:"
  printf '%s' "$stale"
else
  ok "no stale, numeric, or leading-space mode references"
fi

echo ""
if [ "$fail" -eq 0 ]; then echo "All checks passed."; else echo "Some checks failed."; fi
exit "$fail"
