---
type: runbook
status: planned
created: 2026-12-08
description: Run the 0.3.0 worker on a cloud GPU (Modal Server prepared path, or a dedicated H100 box), wire it to Outfall, and produce the measured worker evidence.
tags:
- worker
- vllm
- qwen
- gpu
- modal
- 0.3.0
- runbook
generated:
  by: agent:architect
  at: 2026-12-08T00:00:00Z
---

# Runbook — the 0.3.0 worker host on a cloud GPU

**Owner:** DevOps (execution), Architect (plan), Backend Builder (wiring), QA
(verdict). **Updated:** 2026-12-16. **Status:** ready to execute — the build,
pins and commands below are prepared. **Why this is the open gate:** `0.3.0` is
published and the hybrid runs; the **measured proper worker** (scorecard, 256k
proof, live hybrid E2E on that worker) is the one evidence item still missing.
Everything below is written so the box run is execution, not discovery.

**Engine split.** **vLLM is the server / cloud GPU box engine; llama.cpp is the
laptop / local engine.** This runbook uses vLLM on a cloud GPU host; the laptop
path is the managed llama.cpp runner and the setup wizard
(`docs/MODEL-RUNNERS.md`).

**Trust boundary — read first.** A rented GPU host is a **worker host you
control**, not a laptop: the worker reads the private task. The privacy gate
still covers only the frontier crossing. Use synthetic or approved test data
only, never a shared GPU, never an `--unauthenticated` endpoint, and destroy the
volume/instance after the run. See
[`../../threat-model.md`](../../threat-model.md) and
[`../../architecture/ADR-001-hybrid-worker.md`](../../architecture/ADR-001-hybrid-worker.md).

------------------------------------------------------------------------

## 0. What is already prepared (2026-12-16)

| Item                   | Value                                                                                                                                          |
| ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| Source                 | branch `release/0.3.0`, commit `00d2a17` (engine placement on vLLM runner `2cc4cbf`, integration `0c7ab90`, auth `4c34ac3`, license `6ab7665`) |
| Wheel (internal build) | `python/dist/outfall-0.3.0-py3-none-any.whl` — sha256 `4f08054b5d5c536a9731b366aa498e40d2cb6a82358287eebb1739b4ce348632`                       |
| Sdist (internal build) | `python/dist/outfall-0.3.0.tar.gz` — sha256 `35c66885ddbf15db7ca324e055e657ce5eb02bf19c56413ebca3bd9d5ee94491`                                 |
| Model                  | `Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8`, revision `dcaee4d4dfc5ee71ad501f01f530e5652438fde0` (HF verified 2026-12-16, not gated)               |
| vLLM image             | `docker.io/vllm/vllm-openai@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56` (v0.35.0; `ENTRYPOINT ["vllm","serve"]`)  |
| Parser / KV / context  | `--tool-call-parser qwen3_xml`; `--kv-cache-dtype fp8`; `--max-model-len 262144` (80 GB)                                                       |
| Harness                | Pi via `outfall connect pi` (reference); opencode optional                                                                                     |
| Tests                  | 1,114 hermetic tests pass; `ruff` clean; `mypy --strict` clean; built wheel/sdist pass `twine check`                                           |

> **Internal build, not PyPI.** The wheel is `0.3.0` but it is not the PyPI
> `outfall 0.3.0` (which predates the vLLM runner and is MIT). Install the
> **path** above or rebuild from the commit; do not `pip install outfall` on
> this box and expect the runner. Rebuild with:
> `cd python && rm -rf dist && uv build && uvx twine check dist/*`.

The model pin was resolved from the Hub API; the image pin is the multi-arch
index digest (the image's own entrypoint is `vllm serve`, so the Modal `--cmd`
below starts with the model tag — **do not prefix `vllm serve`**).

------------------------------------------------------------------------

## 1. Before you start (DevOps)

- [ ] Modal CLI installed and authenticated on the operator machine (this
  machine has `modal` 1.7.0). `modal profile current` must name the workspace;
  `modal billing summary` / the pricing page confirms credit or payment method.
  If not: `modal setup`.
- [ ] Create a **Proxy Token** for the worker endpoint (Modal Server auth is on
  by default): `modal workspace proxy-tokens create --name outfall-worker` It
  prints a `wk-…` id and a `ws-…` secret. Combine them as `wk-….ws-…` and store
  in the password manager; never commit, screenshot or echo it into logs. With
  RBAC enabled, grant it the target environment
  (`modal workspace proxy-tokens allow --help`). In the shell where you will run
  the tests: `read -rs OUTFALL_WORKER_TOKEN && export OUTFALL_WORKER_TOKEN`
  (paste the combined `wk-….ws-…` value).
- [ ] Confirm no existing `outfall-worker` app/volume is left running
  (`modal app list`, `modal volume list`). Check the current rate first — one
  H100 is billed per second from deploy until the app is stopped. Active session
  only.

`modal server deploy` uses the `Server` name inside the app; commands below
refer to `outfall-worker/Server`.

------------------------------------------------------------------------

## 2. Deploy the worker on Modal (prepared primary path)

This runs the pinned vLLM image as a Modal Server on one H100 80 GB, caches the
weights in a Modal Volume, keeps one container warm for the session
(`--min-containers 1`), and requires Modal Proxy Token auth (no public
unauthenticated port). `VLLM_NO_USAGE_STATS=1` and
`--disable-uvicorn-access-log` keep telemetry/access logging quiet; vLLM 0.35
logs no request bodies unless `--enable-log-requests` is passed (do not pass
it).

``` bash
cd /home/byte/Area_51/out-fall/outfall
export VLLM_IMAGE='docker.io/vllm/vllm-openai@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56'

modal server deploy \
  --app-name outfall-worker \
  --image "$VLLM_IMAGE" \
  --port 8000 \
  --gpu H100 \
  --region us-east \
  --cpu 8 \
  --memory 65536 \
  --volume outfall-worker-hf:/root/.cache/huggingface \
  --volume outfall-worker-vllm:/root/.cache/vllm \
  --startup-timeout 1800 \
  --min-containers 1 \
  --env-var VLLM_NO_USAGE_STATS=1 \
  --env-var DO_NOT_TRACK=1 \
  --yes \
  --cmd 'Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8 --revision dcaee4d4dfc5ee71ad501f01f530e5652438fde0 --served-model-name qwen3-coder-30b --enable-auto-tool-choice --tool-call-parser qwen3_xml --max-model-len 262144 --kv-cache-dtype fp8 --gpu-memory-utilization 0.90 --max-num-seqs 4 --max-num-batched-tokens 8192 --host 0.0.0.0 --port 8000 --disable-uvicorn-access-log'
```

What each non-obvious flag buys:

- `--volume …:/root/.cache/huggingface` stores the ~31 GB FP8 weights once;
  later starts reuse them. `--volume …:/root/.cache/vllm` keeps compile caches.
- `--startup-timeout 1800` allows the first download/load (the container is not
  "ready" until vLLM listens on 8000).
- `--min-containers 1` keeps one H100 warm for the measurement window. **It
  bills from deploy until you stop the app** (§6). For an occasional
  scale-to-zero deploy omit it and add `--scaledown-window 900`; then the first
  request can get `503` while the container cold-starts — use the warm-up loop
  below.
- `--cmd` is the argument list after the image entrypoint `vllm serve`; the
  model tag is positional.
- If H100 capacity is unavailable, retry with `--gpu H100,A100-80GB`; on
  A100-80GB change `--kv-cache-dtype fp8` to `--kv-cache-dtype auto` (and if
  256k OOMs use `--max-model-len 131072`). Do not use a 24 GB card for a 256k
  claim — only the 32k fallback (`--max-model-len 32768`, 4-bit checkpoint)
  applies there.

Logs (keep a short excerpt for the evidence bundle; no prompts should appear):

``` bash
modal server logs outfall-worker/Server --tail 200
# live follow: modal server logs outfall-worker/Server -f
```

------------------------------------------------------------------------

## 3. Get the endpoint, warm it, and verify the worker

``` bash
export WORKER_URL="$(modal server info outfall-worker/Server --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["server_url"].rstrip("/"))')"
echo "$WORKER_URL"

# Wait until the pinned worker answers. 401/403 = token problem; 503 = still starting.
for i in $(seq 1 180); do
  code=$(curl -sS -o /tmp/outfall-models.json -w '%{http_code}' --max-time 20 \
    -H "Authorization: Bearer $OUTFALL_WORKER_TOKEN" "$WORKER_URL/v1/models" || true)
  echo "$(date +%H:%M:%S) attempt $i: HTTP $code"
  [ "$code" = "200" ] && break
  [ "$code" = "401" ] || [ "$code" = "403" ] && break
  sleep 10
done
cat /tmp/outfall-models.json
```

Pass: HTTP 200; `data[0].id` is `qwen3-coder-30b`; `modal server logs` shows
vLLM 0.35.0, the model path, `max_model_len=262144`, `kv_cache_dtype=fp8` and
the `qwen3_xml` tool parser, with no error. (The `server_url` key is the URL
`modal server info --json` emits.)

Native tool call smoke (must come back as `tool_calls`, not prose or XML):

``` bash
curl -sS "$WORKER_URL/v1/chat/completions" \
  -H "Authorization: Bearer $OUTFALL_WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"model":"qwen3-coder-30b","messages":[{"role":"user","content":"Read src/queue/worker.py using the read_file tool."}],"tools":[{"type":"function","function":{"name":"read_file","description":"Read a file","parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}}}],"tool_choice":"auto","max_tokens":128,"temperature":0}' \
  | python3 -m json.tool
```

Pass: `choices[0].message.tool_calls[0].function.name == "read_file"`, arguments
contain `src/queue/worker.py`, `finish_reason == "tool_calls"`.

### 256k proof (after warm-up; run once, keep the numbers)

``` python
# /tmp/outfall_needle.py — run with WORKER_URL and OUTFALL_WORKER_TOKEN in env
import os, time, httpx
code = "ORANGE-7-DELTA"
filler = "The queue worker retries a failed job with exponential backoff. " * 24000
messages = [{"role": "user", "content": filler + f"\n\nThe access code is {code}. Reply with the code only."}]
t0 = time.perf_counter()
r = httpx.post(os.environ["WORKER_URL"] + "/v1/chat/completions",
    headers={"Authorization": f"Bearer {os.environ['OUTFALL_WORKER_TOKEN']}"},
    json={"model": "qwen3-coder-30b", "messages": messages, "max_tokens": 32, "temperature": 0},
    timeout=900)
r.raise_for_status()
j = r.json()
print("prompt_tokens", j["usage"]["prompt_tokens"], "elapsed_s", round(time.perf_counter() - t0, 2))
print("answer", j["choices"][0]["message"]["content"])
```

Pass: ~200k prompt tokens (the script's real tokenizer count), answer contains
`ORANGE-7-DELTA`, no OOM, no 503. On 24 GB run the same at 16k/32k instead and
record the ceiling. Record decode tok/s and TTFT from a fixed prompt on this
host for the scorecard narrative (same runtime labels; the 37.5 % / 2 tok/s
baseline is the demo worker).

------------------------------------------------------------------------

## 4. Wire Outfall (gateway side, same machine or a gateway host)

The gateway stays on the operator side; only the worker is on Modal. The worker
config is the existing `local` block (`provider: "openai"` — vLLM returns native
tool calls):

1. Install the prepared wheel in a clean venv (check the hash first):

``` bash
cd /home/byte/Area_51/out-fall/outfall
sha256sum python/dist/outfall-0.3.0-py3-none-any.whl
# expect 4f08054b5d5c536a9731b366aa498e40d2cb6a82358287eebb1739b4ce348632

uv venv /home/byte/.venvs/outfall-box
uv pip install --python /home/byte/.venvs/outfall-box/bin/python \
  python/dist/outfall-0.3.0-py3-none-any.whl
/home/byte/.venvs/outfall-box/bin/python -c \
  'import outfall; from outfall.core.runners.vllm import VllmRunner; print(outfall.__version__)'
```

2. Write the config `0600` (never commit it; substitute the live URL/token):

``` bash
umask 077
mkdir -p ~/.outfall
cat > ~/.outfall/worker-box.config.json <<EOF
{
  "local": {
    "provider": "openai",
    "modelPath": "qwen3-coder-30b",
    "nCtx": 262144,
    "nGpuLayers": -1,
    "baseUrl": "${WORKER_URL}/v1",
    "apiKey": "${OUTFALL_WORKER_TOKEN}"
  },
  "privacy": {"enabled": true, "mode": "redact", "blockOnCritical": true}
}
EOF
chmod 600 ~/.outfall/worker-box.config.json
```

- `modelPath` **must equal** `--served-model-name` (`qwen3-coder-30b`).
- `nCtx` **must equal** the real served window (`262144` on 80 GB; `32768` on
  the 24 GB fallback).
- `apiKey` is the **Modal Proxy Token** (`wk-….ws-…`), not a vLLM key: Modal
  authenticates the request; vLLM sits behind the authenticated proxy. Outfall
  sends it as `Authorization: Bearer …` on every worker call. For the non-Modal
  fallback (§9) it is instead the vLLM `--api-key`.
- Add `providers` / `delegation` for the frontier only when running the hybrid
  E2E; keep those keys in the local `0600` config or the gateway's provider-key
  store, never in git.

3. Start the gateway (foreground/tmux) and check status:

``` bash
export OUTFALL_GATEWAY_TOKEN="$(openssl rand -hex 24)"   # save it for the session
/home/byte/.venvs/outfall-box/bin/outfall serve \
  --config ~/.outfall/worker-box.config.json --port 8787 --api-key "$OUTFALL_GATEWAY_TOKEN"

# other terminal:
curl -sS -H "Authorization: Bearer $OUTFALL_GATEWAY_TOKEN" \
  http://127.0.0.1:8787/api/status | python3 -m json.tool | head -60
```

Pass: `worker.status` is `ready`, `worker.modelId` is `qwen3-coder-30b`,
`worker.contextMax` is `262144` (the `local` probe succeeded, not just config
presence). The dashboard's Worker tab shows the vLLM host and no error. If 401:
`local.apiKey` and the curl header must carry the same proxy token.

------------------------------------------------------------------------

## 5. Scorecard (run from `python/` on the gateway host)

Do not edit the fixture. Three arms, same rows; the record must include the
runtime line (R29). `score_worker.py` sends the API key as a Bearer token and
writes both files.

``` bash
cd /home/byte/Area_51/out-fall/outfall/python
BASE_ARGS=(
  --base-url "${WORKER_URL}/v1"
  --api-key "${OUTFALL_WORKER_TOKEN}"
  --model qwen3-coder-30b
  --gpu H100
  --vllm 0.35.0
  --revision dcaee4d4dfc5ee71ad501f01f530e5652438fde0
  --max-model-len 262144
  --kv-dtype fp8
  --parser qwen3_xml
)

# quick smoke (does not replace the gate):
uv run python tools/score_worker.py "${BASE_ARGS[@]}" --limit 8 \
  --out /tmp/outfall-scorecard-smoke.json --md /tmp/outfall-scorecard-smoke.md

# gate arms:
uv run python tools/score_worker.py "${BASE_ARGS[@]}" \
  --out ../packaging/scorecard-2026-12-16-qwen3-coder-30b-vllm-h100.json \
  --md  ../packaging/SCORECARD-2026-12-16-qwen3-coder-30b-vllm-h100.md
uv run python tools/score_worker.py "${BASE_ARGS[@]}" --required \
  --out ../packaging/scorecard-2026-12-16-qwen3-coder-30b-vllm-h100-required.json \
  --md  ../packaging/SCORECARD-2026-12-16-qwen3-coder-30b-vllm-h100-required.md
```

Pass bar (from the scorecard note): `six_tool_call%` **≥ 80** on the same 30
rows; `no_tool_needed%` and `tool_absent%` unregressed (a model that calls on
every turn is not better); the 72-row / 18-seed numbers reported beside the
30-row bar; runtime line names the GPU, vLLM 0.35.0, the revision,
`max-model-len`, `kv-dtype fp8`, `qwen3_xml`. If the bar is missed, return the
measured number and the gap — do not invent a multiplier.

The pre-existing 2026-12-09/12-13 TokenLab scorecards stay untouched; this run
adds its own dated files.

------------------------------------------------------------------------

## 6. Hybrid E2E (on the same worker, after the scorecard)

Configure the approved frontier provider and delegation target in the local
`0600` config (type `openai-compat`/`anthropic`, `baseUrl`, `apiKey`, `models`,
`enabled: true`), then use Pi as the reference harness:

``` bash
/home/byte/.venvs/outfall-box/bin/outfall connect pi --context 262144 --pi-window 200000 --max-tokens 16384
```

Run the eight acceptance turns from the previous release gate against **this**
worker and capture the results:

1. `model: router`, trivial task → local answer, zero crossing.
2. Hard task → worker-authored `DELEGATE`; one prepared + one result record in
   the ledger.
3. `model: guide` → teacher/guide answer returns; one ask record.
4. `model: local` → no crossing even if the worker outputs `DELEGATE`.
5. `x-outfall-private: true` → no crossing, no teacher.
6. `model: guide` + private → HTTP 400 before SSE; no provider call.
7. Remove the frontier key → local-only normal completion, no 500.
8. Stop the worker (`modal app stop outfall-worker -y` or container kill)
   mid-turn → clean error, no crash; redeploy/retry works.

Cross-check: `outfall crossings` and the dashboard agree; the ledger shows
exactly what crossed (worker-authored briefs only, never the harness
conversation). Save the crossing list and `README`-style note — no secrets, no
full private prompts.

------------------------------------------------------------------------

## 7. Stop, dispose, rotate (do not skip)

``` bash
modal app stop outfall-worker -y          # stops the Server container; GPU billing ends
modal app list                            # confirm outfall-worker is stopped
modal server logs outfall-worker/Server --tail 50   # capture final excerpt first if needed
```

- Keep the HF volume if another run is expected; otherwise delete
  weights/caches: `modal volume delete outfall-worker-hf --yes` and
  `modal volume delete outfall-worker-vllm --yes`.
- Delete the worker Proxy Token when finished:
  `modal workspace proxy-tokens delete <wk-id> --yes` (list ids with
  `modal workspace proxy-tokens list`; do not print the secret).
- Remove the temporary gateway config/token files and
  `unset OUTFALL_WORKER_TOKEN OUTFALL_GATEWAY_TOKEN` on shared shells. Rotate
  any frontier key used for the E2E.
- A `--min-containers 1` deploy is billed until `modal app stop`; never leave it
  overnight.
- The box held synthetic/approved prompts in memory; vLLM request logging is off
  by default in 0.35 (`--enable-log-requests` is opt-in) and uvicorn access log
  is disabled. Do not add prompt logs. The volume contains only public model
  weights/caches.

------------------------------------------------------------------------

## 8. Failure playbook

| Symptom                                    | Likely cause                                                        | Fix                                                                                                                                       |
| ------------------------------------------ | ------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `401`/`403` from `*.modal.run`             | Proxy Token missing/malformed or RBAC not granted                   | Value must be `wk-….ws-…`; header `Authorization: Bearer …`; check `modal workspace proxy-tokens allow`; never deploy `--unauthenticated` |
| `503` repeatedly at `/v1/models`           | Server has no warm container (scale-to-zero) or still cold-starting | Wait/retry loop; check `modal server logs`; deploy with `--min-containers 1` for a session (`--scaledown-window 900` otherwise)           |
| App startup timeout / container terminated | `--startup-timeout` too short or download/model error               | Raise timeout; inspect logs; confirm volume mount `/root/.cache/huggingface` and 31 GB download                                           |
| `--cmd` unknown argument                   | A vLLM 0.35 flag typo (e.g. removed `--disable-log-requests`)       | Use the exact `--cmd` above; vLLM 0.35 uses `--no-enable-log-requests` default and `--disable-uvicorn-access-log`                         |
| `invalid tool call parser`                 | Wrong parser for the model                                          | Must be `qwen3_xml` for Qwen3-Coder (not `hermes`)                                                                                        |
| OOM at start / on 256k prefill             | 256k KV + weights exceeds card                                      | Drop `--max-model-len` to `131072`/`98304`; check `--gpu-memory-utilization`; use 80 GB                                                   |
| Tool call is prose or XML in `content`     | Missing `--enable-auto-tool-choice` / wrong parser                  | Exact `--cmd` above; inspect `modal server logs`                                                                                          |
| Scorecard `401`                            | Wrong `--api-key` (must be the Modal proxy token)                   | Same token as the warm-up curl; verify directly                                                                                           |
| GPU unavailable / quota                    | Modal capacity or workspace limit                                   | Try `--gpu H100,A100-80GB` (with `--kv-cache-dtype auto` on A100); check billing/limits; retry                                            |
| `connection refused`, wrong model          | Wrong model id or `modelPath`                                       | `modelPath` = `--served-model-name` (`qwen3-coder-30b`); endpoint `${WORKER_URL}/v1`                                                      |
| Slow responses                             | Cold compile or CPU scheduling                                      | Check `modal server stats`, logs; first requests warm the engine; keep one container warm                                                 |
| Image changed behaviour                    | Tag drift / cache                                                   | Use the digest above; `--force-build` only if intentionally repulling the tag (never for the measured run)                                |

If the worker revision is not `dcaee4d4dfc5ee71ad501f01f530e5652438fde0` or
`vllm` is not `0.35.0`, stop — the run is not the pinned worker.

------------------------------------------------------------------------

## 9. Fallback — dedicated rented GPU box (non-Modal)

Use only if Modal capacity/policy is unavailable. Same pins, same evidence. Spec
summary: 80 GB single-tenant GPU (H100/A100), 32 vCPU / 128 GB RAM, 500 GB NVMe,
NVIDIA 570+, Docker 27+ with nvidia-container-toolkit, Ubuntu 22.04/24.04,
private IP + SSH only, **no public 8000**, dedicated/no swap, destroy disk
after.

``` bash
# on the box, after nvidia-smi confirms the GPU
export HF_HOME=/data/hf
export VLLM_API_KEY="$(openssl rand -hex 24)"   # keep in the password manager, never git
mkdir -p /data/hf
docker run -d --name outfall-worker --restart unless-stopped \
  --gpus all --ipc=host -p 127.0.0.1:8000:8000 -e HF_HOME=/data/hf \
  -v /data/hf:/data/hf \
  docker.io/vllm/vllm-openai@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56 \
  Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8 \
  --revision dcaee4d4dfc5ee71ad501f01f530e5652438fde0 \
  --served-model-name qwen3-coder-30b \
  --enable-auto-tool-choice --tool-call-parser qwen3_xml \
  --max-model-len 262144 --kv-cache-dtype fp8 \
  --gpu-memory-utilization 0.90 --max-num-seqs 4 --max-num-batched-tokens 8192 \
  --api-key "$VLLM_API_KEY" --host 0.0.0.0 --port 8000 --disable-uvicorn-access-log
```

Then from the gateway host: `ssh -N -L 8000:127.0.0.1:8000 user@worker-host` and
set `baseUrl: "http://127.0.0.1:8000/v1"`, `apiKey: "<VLLM_API_KEY>"`,
`modelPath: "qwen3-coder-30b"`, `nCtx: 262144`; the checks in §2–§5 are
identical with that base URL. Never expose 8000 publicly. At the end
`docker rm -f outfall-worker`, destroy/replace the instance disk, rotate the
key. For a 24 GB card: same model in 4-bit AWQ/GPTQ, `--max-model-len 32768`,
`--kv-cache-dtype fp8` on Ada only; claim 32k, not 256k.

------------------------------------------------------------------------

## 10. Evidence bundle to hand back

- [ ] Pins: `modal server info outfall-worker/Server --json` (or instance
  details for §9), image digest, vLLM version, model revision, GPU,
  `max_model_len`, KV dtype, parser.
- [ ] Warm-up response `/v1/models` (`qwen3-coder-30b`) and the native tool-call
  smoke result.
- [ ] 256k proof numbers (prompt tokens, answer contains the code,
  elapsed/TTFT).
- [ ] `packaging/scorecard-2026-12-16-qwen3-coder-30b-vllm-h100.json` + `.md`,
  and the `--required` pair; the four bar results stated plainly (including any
  miss).
- [ ] `/api/status` worker block (`status=ready`, `modelId`, `contextMax`) and
  the eight hybrid E2E results with ledger/crossing agreement.
- [ ] `modal server logs` startup excerpt (no prompts/secrets) and final stop
  confirmation.
- [ ] Any deviation from the prepared commands, with the exact error, plus
  whether the proxy token/volumes were deleted or retained.

QA owns the independent verdict; this runbook does not self-approve. When the
bundle is green, QA verifies the measured worker number, the hybrid E2E and the
clean wheel gate (`docs/USER-JOURNEY.md` §6), then the lead updates the release
evidence. No worker number is published before that verdict.
