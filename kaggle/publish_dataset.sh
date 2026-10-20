#!/usr/bin/env bash
# Publish the repo to Kaggle as a dataset, so the training kernel can import it.
#
# Why a dataset and not a git clone: the kernel must run the *same* code as the
# CLI, and a clone at an unpinned commit would make the run unreproducible —
# "the numbers changed" with no way to tell whether the code or the data moved.
# A dataset version is immutable, so a result always names its exact source.
#
# Built from `git ls-files` rather than `cp -r` so untracked local junk (the
# 153MB .venv, the caches, the 70MB Colab adapter) never rides along.

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STAGE="${1:-/tmp/opencode/kgsrc}"
SLUG="byte96/outfall-source"
MAX_MB=25

cd "$REPO_ROOT"
rm -rf "$STAGE"
mkdir -p "$STAGE"

echo "staging tracked files only..."
git ls-files -z | rsync -a --files-from=- --from0 ./ "$STAGE/"

# Drop anything oversized even if tracked: a >25MB file makes Kaggle reject the
# whole dataset, so one forgotten artefact should fail here, loudly, rather than
# there, mysteriously.
find "$STAGE" -type f -size +${MAX_MB}M -print0 | while IFS= read -r -d '' f; do
  echo "  excluded (too large): ${f#"$STAGE"/}"
  rm -f "$f"
done

cat > "$STAGE/dataset-metadata.json" <<'JSON'
{
  "title": "Outfall source snapshot",
  "id": "byte96/outfall-source",
  "licenses": [{"name": "other"}],
  "subtitle": "Tracked source of the outfall repo, for the Kaggle training kernel."
}
JSON

# --dir-mode tar is not optional. Without it the CLI prints "Skipping folder:
# python" and uploads only the root files -- the dataset lands with 13 entries
# and no source at all, which looks like a successful publish. Directories are
# the entire payload here, so a silent skip is a silent empty upload.
#
# No `resources` key in the metadata: this CLI validates that path before upload
# and reports "<path> does not exist" even when the directory is right there.
echo
echo "staged: $(find "$STAGE" -type f | wc -l) files, $(du -sh "$STAGE" | cut -f1)"

if [[ "$(du -sm "$STAGE" | cut -f1)" -gt 100 ]]; then
  echo "refusing to upload: over 100MB. Something large is tracked -- check above." >&2
  exit 1
fi

echo
echo "publishing as $SLUG ..."

# The create-or-version decision, and the exit-0 trap behind it, live in
# _publish.sh — shared with publish_worker.sh so the next publisher cannot
# re-learn the same lesson the hard way.
source "$(dirname "${BASH_SOURCE[0]}")/_publish.sh"
kaggle_publish "$STAGE" "source snapshot"

# Verify by *downloading*, not by listing. `kaggle datasets files` paginates and
# prints only page 1, so `| grep pyproject` reports nothing for a dataset that
# uploaded perfectly -- which is how an hour went into "fixing" a dataset that
# was never broken. Page 1 holds 20 entries; the source tree starts after it.
#
# And verify by *bytes*, not by a count: 71 source files is 71 in every version ever
# published, so a stale download counted as ok and a whole kernel ran against last
# week's code while the local tree was someone else's. Every file the kernel imports
# is compared against the staged tree, and a new version is re-checked until it is
# the one being served -- publishing returns before that is true.
echo
echo "verifying (downloads until the served version matches the staged tree):"
CHECK=$(mktemp)
cat > "$CHECK" <<'PY'
import glob, hashlib, sys, zipfile
from pathlib import Path

tmp, stage = sys.argv[1], Path(sys.argv[2])
zips = glob.glob(f"{tmp}/*.zip")
if not zips:
    print("  no archive downloaded")
    raise SystemExit(1)

with zipfile.ZipFile(zips[0]) as z:
    names = [n for n in z.namelist() if n.startswith("python/src/outfall/") and not n.endswith("/")]
    if len(names) < 20:
        print(f"  only {len(names)} source files in the published dataset")
        raise SystemExit(1)
    checked = differ = 0
    for name in sorted(names):
        want = stage / name
        if not want.is_file():
            print(f"  not in the staged tree: {name}")
            differ += 1
            continue
        checked += 1
        if hashlib.sha256(z.read(name)).hexdigest() != hashlib.sha256(want.read_bytes()).hexdigest():
            print(f"  differs: {name}")
            differ += 1
if differ:
    print(f"  {differ} file(s) differ -- an older version is still being served")
    raise SystemExit(1)
print(f"  ok: {checked} source files byte-identical to the staged tree")
PY

ok=0
tmp=$(mktemp -d)
for _ in $(seq 1 30); do
  if kaggle datasets download "$SLUG" -p "$tmp" --force >/dev/null 2>&1 && python3 "$CHECK" "$tmp" "$STAGE"; then
    ok=1
    break
  fi
  rm -rf "$tmp"
  tmp=$(mktemp -d)
  sleep 10
done
rm -rf "$tmp" "$CHECK"
if [[ "$ok" != 1 ]]; then
  echo "  FAILED: the served version never matched the staged tree" >&2
  exit 1
fi