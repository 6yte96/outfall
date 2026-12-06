#!/usr/bin/env bash
# Publish a trained worker so the codespace runner can fetch it -- and prove the
# fetch works **anonymously**, because that is the only kind `POST
# /api/codespace/up` does: the bootstrap curls `modelUrl` with no credentials
# (docs/history/HANDOFF.md §7k). A dataset the CLI creates is private by default, so this
# one asks for public explicitly and then checks it the way the codespace will.
#
# Usage: kaggle/publish_worker.sh <out-dir> [slug]
#   <out-dir> is the `out/` folder from the fine-tune kernel: the Q4_K_M GGUF, the
#   adapter, the dataset it trained on, and eval.json.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=home/byte96/byte-base/alone-codebase/alone-router/kaggle/_publish.sh
source "$HERE/_publish.sh"

OUT="${1:?usage: publish_worker.sh <out-dir from the kernel> [slug]}"
SLUG="${2:-byte96/outfall-worker-phi4-mini}"

# The four things that make this a *worker* rather than a file: the servable
# weights, the fine-tune they came from, the dataset it was trained on, and the
# numbers. Publishing a GGUF alone would throw away the only evidence that it is
# better than the stock model it replaces.
#
# No `find | sort | head` here: with `set -o pipefail` a `head` that closes early
# makes the pipeline status 141 and kills the script, and a sort also picks the f16
# over the Q4 when both exist. The Q4 wins by name; any other GGUF is the honest
# fallback a failed quantise leaves behind.
gguf=""
for candidate in "$OUT"/*Q4_K_M.gguf "$OUT"/*.gguf; do
  if [[ -f "$candidate" ]]; then gguf="$candidate"; break; fi
done
[[ -n "$gguf" ]] || { echo "no .gguf in $OUT" >&2; exit 1; }
for required in eval.json worker_identity.jsonl adapter; do
  [[ -e "$OUT/$required" ]] || {
    echo "missing $required in $OUT -- refusing to publish half a worker" >&2
    exit 1
  }
done

name="$(basename "$gguf")"
echo "publishing $SLUG"
python3 - "$OUT/eval.json" <<'PY'
import json, sys

scores = json.load(open(sys.argv[1]))
for split in ("base", "trained"):
    row = scores.get(split) or {}
    print(f"  {split:<8} six_tool_call% {row.get('six_tool_call%')}  overall% {row.get('overall%')}")
PY

# Stage on hardlinks, next to the out dir rather than in /tmp: the GGUF is 2.5GB,
# /tmp here is a 3.6GB tmpfs, and a hardlink only links within one filesystem — a
# cross-device fallback copies 2.5GB into memory.
STAGE="$(mktemp -d "$(dirname "$OUT")/.publish-worker-XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
cp -al "$OUT/." "$STAGE/" 2>/dev/null || cp -r "$OUT/." "$STAGE/"

python3 - "$STAGE/dataset-metadata.json" "$SLUG" "$name" <<'PY'
import json, pathlib, sys

path, slug, name = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
path.write_text(
    json.dumps(
        {
            # 62 characters: Kaggle refuses a subtitle outside 20-80, and the guard
            # in _publish.sh only says so after the metadata is written.
            "title": "Outfall worker - phi4-mini GGUF fine-tune",
            "id": slug,
            "isPrivate": False,
            "licenses": [{"name": "MIT"}],
            "subtitle": f"{name}: phi4-mini tuned on Outfall's tool turns",
            "description": (
                "A locally hostable worker for Outfall: microsoft/Phi-4-mini-instruct fine-tuned "
                "on the tool-turn dataset the product renders, then converted to GGUF.\n\n"
                "- `" + name + "` - the servable GGUF (llama.cpp, b11724 or newer).\n"
                "- `adapter/` - the LoRA fine-tune itself.\n"
                "- `worker_identity.jsonl` - the dataset the run trained on, rebuilt from seeds "
                "inside the kernel.\n"
                "- `eval.json` - the scores, including the stock baseline they are compared to.\n\n"
                "Base model: microsoft/Phi-4-mini-instruct (MIT), fetched in the training kernel "
                "from Kaggle's copy at kentarctic/phi-4-mini-instruct. Trained in a Kaggle "
                "kernel. Served by `POST /api/codespace/up {\"modelUrl\": <this file>, "
                "\"modelId\": \"" + name + "\"}`."
            ),
        },
        indent=2,
    )
    + "\n"
)
print("  title:", "Outfall worker - phi4-mini GGUF fine-tune")
PY

kaggle_publish "$STAGE" "$name"

# Verify the way the codespace will: no credentials, the raw file. The download is
# cut off after a few seconds -- the point is the status line and the size, not the
# bytes, and 2.5GB is not worth re-downloading to prove a header.
echo
echo "verifying the anonymous fetch the codespace does:"
url="https://www.kaggle.com/api/v1/datasets/download/$SLUG/$name"
headers="$(mktemp)"
curl -sL -D "$headers" -o /dev/null --max-time 20 "$url" || true
local_bytes="$(stat -c %s "$gguf")"
python3 - "$headers" "$local_bytes" "$url" <<'PY'
import pathlib, sys

raw = pathlib.Path(sys.argv[1]).read_text(errors="replace")
local_bytes, url = int(sys.argv[2]), sys.argv[3]
blocks = [b for b in raw.split("\r\n\r\n") if b.startswith("HTTP/")]
if not blocks:
    raise SystemExit("  FAILED: no HTTP response -- the codespace would get nothing")
final = blocks[-1].splitlines()
status = final[0].split()[1]
length = next((int(line.split(":", 1)[1]) for line in final if line.lower().startswith("content-length:")), None)
print(f"  status {status}, content-length {length} vs local {local_bytes}")
if status != "200":
    raise SystemExit("  FAILED: anonymous GET is not a 200 -- the codespace cannot fetch this")
if length != local_bytes:
    raise SystemExit("  FAILED: the served file is not the file that was published")
print("  ok: anonymous, and the right file")
PY
rm -f "$headers"

echo
echo "serve it on a codespace (the gateway owns the tunnel; see docs/history/HANDOFF.md §7k):"
echo "  curl -sS -X POST http://127.0.0.1:8787/api/codespace/up \\"
echo "    -H \"Authorization: Bearer \$OUTFALL_TOKEN\" -H 'Content-Type: application/json' \\"
echo "    -d '{\"modelUrl\": \"$url\", \"modelId\": \"$name\", \"machine\": \"standardLinux32gb\"}'"
