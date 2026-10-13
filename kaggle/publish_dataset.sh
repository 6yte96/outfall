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

# Anything a build produces, not source. Kept as a list so the exclusions are
# auditable instead of a scattershot of --exclude flags.
EXCLUDES=(
  "python/tools/rewrite_dataset/worker-t4/worker-identity-adapter.tgz"
  "*.pyc" "__pycache__" ".DS_Store"
)

cd "$REPO_ROOT"
rm -rf "$STAGE"
mkdir -p "$STAGE"

# Stage tracked files at the root of the payload. Two things this CLI will not
# accept, both learned the hard way:
#   - `resources: [{"path": "..."}]` pointing at a subdirectory. The CLI checks
#     that path before uploading and reports "<path> does not exist" even when
#     `ls` shows it, so the metadata carries no `resources` key at all.
#   - A nested payload directory. Subdirectories are skipped with "use
#     --dir-mode", which then uploads nothing.
git ls-files -z | rsync -a --files-from=- --from0 ./ "$STAGE/"

# Drop anything oversized even if tracked: a >25MB file makes Kaggle reject the
# whole dataset, so one forgotten artefact should fail here, loudly, rather than
# there, mysteriously.
find "$STAGE" -type f -size +25M -print0 | while IFS= read -r -d '' f; do
  echo "  excluded (${f#"$REPO_ROOT/"})"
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

echo
echo "staged: $(find "$STAGE" -type f | wc -l) files, $(du -sh "$STAGE" | cut -f1)"

if [[ "$(du -sm "$STAGE" | cut -f1)" -gt 100 ]]; then
  echo "refusing to upload: over 100MB. Something large is tracked -- check above." >&2
  exit 1
fi

echo
echo "publishing as $SLUG ..."
# The slug comes from dataset-metadata.json's "id" field; there is no --slug
# flag on this CLI, and `datasets version -d` does not take a bare slug either
# (it is parsed as an unknown subcommand argument). Both read the id from the
# metadata file, so the slug is declared once, above.
if ! out=$(kaggle datasets create -p "$STAGE" 2>&1); then
  if grep -qi "already exists\|404\|not found" <<<"$out"; then
    echo "dataset exists -- publishing a new version"
    kaggle datasets version -m "source snapshot" -p "$STAGE" || {
      echo "$out" >&2
      exit 1
    }
  else
    echo "$out" >&2
    exit 1
  fi
else
  echo "$out"
fi

echo "done. Add this to the kernel's metadata:"
echo '  "dataset_sources": ["byte96/outfall-source"]'