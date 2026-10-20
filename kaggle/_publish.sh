#!/usr/bin/env bash
# Shared Kaggle publish/version helper. Sourced by the publish scripts, not run.
#
# The trap this exists for: `kaggle datasets create` prints
# "Dataset creation error: The requested title ... is already in use by a dataset"
# and still exits **0**. Checked against this account, not assumed. So
# `if ! out=$(...)` never fires, the caller falls through to its verify step, and
# that verify reports whatever version is already on Kaggle as green -- which is
# how a stale source snapshot got "verified" for a day.
#
# The check is therefore *positive*: a success has to say so. The negative version
# of it -- "fail if the text mentions an error" -- reads "Metadata file not found:
# dataset-metadata.json" as a pass and returns 0 having published nothing. Same
# false green, one layer down.

kaggle_ok() {
  grep -qi "upload successful\|is being created" <<<"$1"
}

# Precise on purpose: a bare "title" also matches "Subtitle length must be between
# 20 and 80 characters", so a validation error read as a collision and sent the
# helper down the republish-under-a-fresh-title path -- three uploads to learn that
# the subtitle was two characters too long.
kaggle_collision() {
  grep -qi "already in use by a dataset\|already exists" <<<"$1"
}

# kaggle_publish <stage-dir> <message>
# Creates when the dataset is new and adds a version when it is not, under the same
# id -- a fresh *id* would be a dataset the kernels never read. `-r tar` uploads
# directories: the default **skips folders silently**, which is how a first upload
# shipped a converter script and none of the libraries beside it. A title collision
# that is not ours (some other dataset holds the title) is retried once under a
# fresh title, which is the only case that ever needs one.
kaggle_publish() {
  local stage="$1" message="$2" out

  # Kaggle's subtitle bounds, in its own words: "Subtitle length must be between 20
  # and 80 characters". Checked here because the CLI spends an upload discovering it
  # and reports it without saying which field it means.
  python3 - "$stage/dataset-metadata.json" <<'PY'
import json, sys

meta = json.load(open(sys.argv[1]))
subtitle = meta.get("subtitle", "")
if not 20 <= len(subtitle) <= 80:
    raise SystemExit(f"subtitle is {len(subtitle)} characters, Kaggle wants 20-80: {subtitle!r}")
PY

  out=$(kaggle datasets create -p "$stage" -r tar 2>&1) || true
  if kaggle_ok "$out"; then
    echo "$out"
    return 0
  fi

  if ! kaggle_collision "$out"; then
    echo "$out" >&2
    return 1
  fi

  echo "  the id is taken -- adding a version" >&2
  out=$(kaggle datasets version -m "$message" -p "$stage" -r tar 2>&1) || true
  if kaggle_ok "$out"; then
    echo "$out"
    return 0
  fi

  if kaggle_collision "$out"; then
    echo "  another dataset holds this title -- republishing under a fresh one" >&2
    python3 - "$stage/dataset-metadata.json" <<'PY'
import json, pathlib, sys, time

path = pathlib.Path(sys.argv[1])
meta = json.loads(path.read_text())
meta["title"] = f"{meta['title']} {int(time.time())}"
path.write_text(json.dumps(meta, indent=2) + "\n")
print("  title:", meta["title"])
PY
    out=$(kaggle datasets create -p "$stage" -r tar 2>&1) || true
    if kaggle_ok "$out"; then
      echo "$out"
      return 0
    fi
  fi

  echo "$out" >&2
  return 1
}
