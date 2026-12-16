---
type: runbook
status: deployed
created: 2026-12-08
description: Run the measured cloud GPU worker for Outfall 0.3.1 (Qwen4-35B-A3B-FP8 on one H100 via Modal Server or a dedicated H100 box), wire it to the gateway, and collect scorecard, 256k and hybrid E2E evidence.
tags:
- worker
- vllm
- qwen4
- gpu
- modal
- 0.3.1
- runbook
generated:
  by: agent:architect
  at: 2026-12-16T00:00:00Z
---

# Runbook — the 0.3.1 cloud GPU worker host on vLLM (Qwen4)

**Owner:** DevOps (execution), Architect (plan), Backend Builder (wiring), QA
(verdict). **Updated:** 2026-12-16. **Status:** executed 2026-12-16 on Modal;
the measured evidence is in
[`../../../../product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md`](../../../../product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md)
and the independent QA verdict is in
[`../../test-report.md`](../../test-report.md). The commands below are the
reproducible path (for a re-run or another host).

**Engine split.** **vLLM is the server / cloud GPU engine; llama.cpp is the
laptop / local engine.** This runbook covers vLLM on a cloud GPU host; the
laptop path is the managed llama.cpp runner (`docs/MODEL-RUNNERS.md`).

**Trust boundary — read first.** A rented GPU host is a **worker host you
control**, not a laptop: the worker reads the private task. The privacy gate
still covers only the frontier crossing. Use synthetic or approved test data
only, never a shared GPU, never an `--unauthenticated` endpoint, and keep no
real user data in the volume or logs. See
[`../../threat-model.md`](../../threat-model.md) and
[`../../architecture/ADR-002-qwen4-worker.md`](../../architecture/ADR-002-qwen4-worker.md)
(which supersedes the Qwen3-Coder model pin in ADR-001).

------------------------------------------------------------------------

## 0. Measured baseline (2026-12-16)

| Item       | Value                                                                                                                                                                                                                                                                              |
| ---------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Package    | `outfall 0.3.1`, Apache-2.0; current candidate wheel sha256 `87c1d35bb299c6f4b0d49b56e1fc0cbc067e302a70377b6065ad5c46011530c6`; sdist sha256 `ff6d0aa6739e3ca7d7ed017691667d5648402f89e84ef7f8166b36965791710c` (hashes change after any source edit; QA re-checks the final pair) |
| Model      | `Qwen/Qwen4-35B-A3B-FP8`, revision `96ea0a8503cae69ab63ba4710bce595e50d2998e`, served as `qwen4-35b-a3b`                                                                                                                                                                           |
| vLLM image | `docker.io/vllm/vllm-openai@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286` (Qwen4 image; `ENTRYPOINT ["vllm","serve"]`)                                                                                                                                  |
| Runtime    | vLLM `0.1.dev26393+gf247de72b` (Rust frontend); `qwen4` tool/reasoning parsers; `--kv-cache-dtype nvfp4`; `--attention-config.indexer_kv_dtype fp8`; MTP speculative config                                                                                                        |
| Context    | served `max_model_len = 262144`; GPU KV cache 3,767,905 tokens (14.37× concurrency at 262,144)                                                                                                                                                                                     |
| GPU / host | 1× H100 80 GB, region `us-east`, CPU 8, memory 65,536 MiB; Modal Server app `outfall-worker`, Server `Server`                                                                                                                                                                      |
| Auth       | Modal Proxy Token only (`unauthenticated: false`), combined Bearer `wk-….ws-…`; RBAC tokens need `allow <wk-id> main`                                                                                                                                                              |
| Volumes    | `outfall-qwen4-hf:/root/.cache/huggingface`, `outfall-qwen4-vllm:/root/.cache/vllm` (kept for re-runs; delete when done)                                                                                                                                                           |
| Harness    | Pi via `outfall connect pi` (reference); any OpenAI/Anthropic client also works                                                                                                                                                                                                    |
| Tests      | 1,131 hermetic tests pass; `ruff` clean; `mypy --strict` clean; wheel/sdist pass `twine check`                                                                                                                                                                                     |

**Measured results from the executed run:**

- Full scorecard, both arms (96 chat rows; 72 six-tool rows; runtime line
  `gpu=H100 vllm=0.1.dev26393+gf247de72b revision=96ea0a85… max_model_len=262144 kv_dtype=nvfp4 parser=qwen4`):
  - `six_tool_call%` **87.5** (n=32), clearing the ≥80 bar (7/8 seeds at 100%;
    `call-write-small-config` 0/4).
  - `tool_result%` 66.7 (n=24), `no_tool_needed%` 100 (n=24), `tool_absent%` 100
    (n=4), `structured_call%` 100 (n=44), `exact_call%` 63.6 (n=44), `overall%`
    75.0 (n=96), `held_out_overall%` 100 (n=32).
  - Baseline: 96 calls / 8,484 completion tokens / 54.636 s (155.3 tok/s).
    `--required`: identical rates, 55.845 s (151.9 tok/s).
- 256k proof: **258,793 prompt tokens** (13 completion tokens) answered
  `ORANGE-7-DELTA-9421` in **8.95 s** — needle found, no OOM/503.
- Hybrid E2E: local answer; worker-authored delegate + prepared/result ledger
  rows; guide + `ask` rows; private 400 before SSE; `model: local` (nudge and
  normal completion, no crossing, no 500); no-provider local completion; worker
  stopped mid-turn gives a clean SSE error frame and the gateway stays up.
  Crossings CLI and `/api/crossings` agree (3 successful crossings, 0 failed).
- Full dossier delegate with SubQ `subq-savant-1.4` + provider
  `reasoningEffort: "minimal"` and delegation timeout 240 s: HTTP 200 in 128.53
  s with `**Worker's read**`; the crossing payload was the sanitized brief, not
  the dossier. Pi plan/implement demo: exit 0, both files written, `1 passed`,
  `VERIFICATION: PASS`.
- Focused live recheck of the forced-local `DELEGATE` fix (Qwen4 H100 worker,
  earlier 0.3.1 candidate wheel sha256 `0542c3c2…`; the ASK/auto-ask guards
  added after QA re-review are covered by hermetic tests and changed the wheel
  hash to the current candidate above): `model: "local"` with the exact
  delegate-triggering prompt returned **HTTP 200** (non-stream 1.34 s, streaming
  1.18 s, private 1.27 s), `route=worker`, `crossed=false`, zero crossings/audit
  rows, zero remote calls; see
  [`2026-12-16-qwen4-recheck-evidence.md`](../../../../product/handoffs/2026-12-16-qwen4-recheck-evidence.md).
- Cost for the executed runs (four deploys incl. mid-turn-stop staging, plus
  recheck): metered $5.72 cumulative, credits covered, billed $0.00; all apps
  stopped, proxy tokens deleted, no containers left; volumes retained.

The executed evidence files are
[`packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100.md`](../../../../packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100.md)
(+ `.json` and the `-required` pair) and the sanitized evidence handoff above.

------------------------------------------------------------------------

## 1. Before you start (DevOps)

- [ ] Modal CLI installed and authenticated (`modal profile current` names the
  workspace; `modal billing summary` shows credits/payment). A 0.3.1 run uses
  the Modal workspace profile on this machine (`enigma-deb392`); use your own
  profile elsewhere.
- [ ] Create a **Proxy Token** for the session:
  `modal workspace proxy-tokens create --name outfall-worker` (or `--json` into
  a `0600` temp file). The token id is `wk-…`, secret `ws-…`; combine as
  `wk-….ws-…` and keep it out of git/logs. With RBAC enabled, allow it on the
  target environment, e.g. `modal workspace proxy-tokens allow <wk-id> main`.
  `unauthenticated: false` is the default — never pass `--unauthenticated`.
- [ ] Confirm no leftover `outfall-worker` app is running (`modal app list`,
  `modal container list`), and check current rate: one H100 is billed from
  deploy until `modal app stop`, with `--min-containers 1`.
- [ ] Use only synthetic/approved prompts on the rented host. Do not put real
  customer data, provider keys, or secrets in the volume, logs, or evidence.

`modal server deploy` creates a `Server` named `Server` inside the app; commands
refer to `outfall-worker/Server`.

------------------------------------------------------------------------

## 2. Deploy the worker on Modal

This uses the pinned Qwen4 image on one H100 80 GB, caches weights/compile
artifacts in Modal Volumes, keeps one container warm for the measurement window,
and requires Modal Proxy Token auth. The image entrypoint is `vllm serve`, so
`--cmd` starts with the model id (do **not** prefix `vllm serve`).

``` bash
cd /home/byte/Area_51/out-fall/outfall
VLLM_IMAGE='docker.io/vllm/vllm-openai@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286'
modal server deploy \
  --app-name outfall-worker \
  --image "$VLLM_IMAGE" \
  --port 8000 \
  --gpu H100 \
  --region us-east \
  --cpu 8 \
  --memory 65536 \
  --volume outfall-qwen4-hf:/root/.cache/huggingface \
  --volume outfall-qwen4-vllm:/root/.cache/vllm \
  --startup-timeout 2400 \
  --scaledown-window 900 \
  --min-containers 1 \
  --env-var VLLM_USE_RUST_FRONTEND=1 \
  --env-var VLLM_NO_USAGE_STATS=1 \
  --env-var DO_NOT_TRACK=1 \
  --yes \
  --cmd 'Qwen/Qwen4-35B-A3B-FP8 --trust-remote-code --revision 96ea0a8503cae69ab63ba4710bce595e50d2998e --served-model-name qwen4-35b-a3b --enable-prefix-caching --tensor-parallel-size 1 --max-model-len 262144 --disable-flashinfer-autotune --kv-cache-dtype nvfp4 --attention-config.indexer_kv_dtype fp8 --enable-auto-tool-choice --tool-call-parser qwen4 --reasoning-parser qwen4 --speculative-config '"'"'{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}'"'"' --host 0.0.0.0 --port 8000'
```

Notes on the flags:

- `--trust-remote-code` is required by the Qwen4 tokenizer/recipe.
- `--speculative-config` uses MTP (multi-token prediction); keep the JSON
  argument quoted as one argument. If a vLLM build rejects it, drop only that
  flag and record the deviation.
- `--kv-cache-dtype nvfp4` + `--attention-config.indexer_kv_dtype fp8` are the
  tested H100 recipe; `--max-model-len 262144` is the served context.
- The Rust frontend logs a warning that `--enable-auto-tool-choice` has no
  effect; native `tool_calls` still work (verified with required + auto).
- `--min-containers 1` bills from deploy until stop. For an occasional
  scale-to-zero deploy, omit it and add `--scaledown-window 900`; the first
  request can return 503 while the container cold-starts.
- If H100 capacity is unavailable, try `--gpu H200` (same FP8 recipe fits) and
  record the actual GPU in the scorecard labels. Do not use a 24 GB card for
  Qwen4-35B; use the laptop llama.cpp path for smaller local models.

Logs (short startup excerpts only; no prompts/secrets):

``` bash
modal server logs outfall-worker/Server --tail 200
# live: modal server logs outfall-worker/Server -f
```

------------------------------------------------------------------------

## 3. Get the endpoint, warm it, verify the worker

``` bash
export WORKER_URL="$(modal server info outfall-worker/Server --json | python3 -c 'import sys,json; print(json.load(sys.stdin)["server_url"].rstrip("/"))')"

# Save the combined Bearer token in a 0600 file or env var; never echo it.
read -rs OUTFALL_WORKER_TOKEN && export OUTFALL_WORKER_TOKEN

for i in $(seq 1 180); do
  code=$(curl -sS -o /tmp/outfall-models.json -w '%{http_code}' --max-time 20 \
    -H "Authorization: Bearer $OUTFALL_WORKER_TOKEN" "$WORKER_URL/v1/models" || true)
  echo "$(date +%H:%M:%S) attempt $i: HTTP $code"
  [ "$code" = "200" ] && break
  [ "$code" = "401" ] || [ "$code" = "403" ] && break
  sleep 10
done
python3 - <<'PY'
import json
d=json.load(open('/tmp/outfall-models.json'))
for m in d.get('data', []): print(m.get('id'), m.get('owned_by'), m.get('max_model_len'))
PY
```

Pass: HTTP 200; model id `qwen4-35b-a3b`; `/v1/models` and logs show
`max_model_len = 262144`; logs show vLLM `0.1.dev26393+gf247de72b` (or the
version actually recorded), `nvfp4` KV, and the `qwen4` tool/reasoning parsers.
Cold start with cached volumes was ~3.4 min; a first cache fill took ~9.8 min.

Native tool-call smoke (must return structured `tool_calls`, not prose/XML):

``` bash
python3 - <<'PY'
import json, os, urllib.request
body = {
  "model": "qwen4-35b-a3b",
  "messages": [{"role": "user", "content": "Read src/queue/worker.py using the get_weather tool for Karachi."}],
  "tools": [{"type": "function", "function": {
    "name": "get_weather", "description": "Weather by city",
    "parameters": {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}}}],
  "tool_choice": "required", "parallel_tool_calls": False,
  "reasoning_effort": "none", "max_tokens": 128, "temperature": 0,
}
req = urllib.request.Request(os.environ["WORKER_URL"] + "/v1/chat/completions",
    data=json.dumps(body).encode(),
    headers={"Authorization": "Bearer " + os.environ["OUTFALL_WORKER_TOKEN"], "Content-Type": "application/json"})
with urllib.request.urlopen(req, timeout=120) as r: out = json.load(r)
print(json.dumps(out["choices"][0], indent=2)[:1500])
PY
```

Pass: `finish_reason == "tool_calls"`, a structured `get_weather` call (e.g.
`{"city": "Karachi"}`). The exact argument may differ; the call shape must be
native.

### 256k proof

Send one request with **>= 256,000 prompt tokens** and a needle near the end.
Qwen4's tokenizer on the filler below is ~12 tokens per 63-char repeat;
calibrate with `/tokenize` (small responses) when available, or from a small
request's `usage.prompt_tokens`. The Modal proxy may truncate a huge `/tokenize`
response (`IncompleteRead`), so avoid tokenizing the whole prompt through the
proxy.

``` python
# /tmp/outfall_needle.py — WORKER_URL and OUTFALL_WORKER_TOKEN in env
import os, time, httpx
code = "ORANGE-7-DELTA-9421"
unit = "The queue worker retries a failed job with exponential backoff. "
tokens_per_unit = 12          # verify with a small /tokenize or usage sample
repeats = 258_000 // tokens_per_unit
filler = unit * repeats
messages = [{"role": "user", "content": filler + f"\n\nThe access code is {code}. Reply with the code only."}]
t0 = time.perf_counter()
r = httpx.post(os.environ["WORKER_URL"] + "/v1/chat/completions",
    headers={"Authorization": "Bearer " + os.environ["OUTFALL_WORKER_TOKEN"]},
    json={"model": "qwen4-35b-a3b", "messages": messages, "max_tokens": 32, "temperature": 0},
    timeout=1800)
r.raise_for_status()
j = r.json()
print("prompt_tokens", j["usage"]["prompt_tokens"], "completion_tokens", j["usage"]["completion_tokens"],
      "elapsed_s", round(time.perf_counter() - t0, 2))
print("answer", j["choices"][0]["message"]["content"])
```

Pass: HTTP 200, `usage.prompt_tokens >= 256000` (measured: **258,793**), answer
contains the needle code (measured: `ORANGE-7-DELTA-9421`, 8.95 s), no OOM/503.
Also record `/v1/models` `max_model_len = 262144`.

------------------------------------------------------------------------

## 4. Wire Outfall (gateway host)

Use the built/installed 0.3.1 wheel (or `uv run` from the checkout for a source
run). The gateway stays on the operator machine; only the worker is on Modal.

Worker config (`local` block) for this host:

- `provider: "openai"` (vLLM speaks OpenAI chat and returns native tool calls)
- `modelPath: "qwen4-35b-a3b"` (must equal `--served-model-name`)
- `nCtx: 262144` (must equal the served `max_model_len`)
- `nGpuLayers: -1`
- `baseUrl: "$WORKER_URL/v1"`
- `apiKey: <Modal Proxy Token>` — Outfall sends it as `Authorization: Bearer` on
  worker probes and calls; never put it in a commit or log
- `reasoningEffort: "none"` — keeps Qwen4 thinking out of the worker's turn for
  fast native calls; unset also works (default thinking high is slower).

Frontier provider for hybrid E2E (example: SubQ `subq-savant-1.4`):

- `type: "openai-compat"`, `name: "subq"`, `baseUrl: "https://api.subq.ai/v1"`,
  `apiKey: <SUBQ_API_KEY from the local env file>`,
  `models: ["subq-savant-1.4"]`, `defaultModel: "subq-savant-1.4"`,
  `temperature: 1.0`, `reasoningEffort: "minimal"`, `enabled: true`.
- `delegation`: `targets: []`,
  `fallback: [{"provider": "subq", "model": "subq-savant-1.4"}]`,
  `defaults: {"maxCost": 0.5, "maxIterations": 3, "timeoutSec": 240}`,
  `handback: true`.
- `teacher`: `targets: [{"provider": "subq", "model": "subq-savant-1.4"}]`,
  `maxOutputTokens: 2048` (guide path), `autoAsk: "off"` unless testing
  auto-ask.
- `privacy`: `enabled: true`, `mode: "redact"`, `blockOnCritical: true`; log
  paths absolute under a private temp dir.

SubQ notes: `temperature` must be `1` (do not send a caller `temperature: 0`);
`reasoning_effort: "none"` is rejected for this model. Provider
`reasoningEffort: "minimal"` + the 4,096-token outbound ceiling lets the
worker-authored dossier brief complete (measured 128.5 s on the full demo
dossier; a 240 s timeout is recommended). Snap models do not support chat
completions.

Start the gateway (background/tmux) and check:

``` bash
export OUTFALL_GATEWAY_TOKEN="$(openssl rand -hex 24)"
python -m venv /tmp/outfall-gw-venv
/tmp/outfall-gw-venv/bin/pip -q install python/dist/outfall-0.3.1-py3-none-any.whl
/tmp/outfall-gw-venv/bin/outfall serve --config ~/.outfall/worker-qwen4.config.json --port 8787 --api-key "$OUTFALL_GATEWAY_TOKEN"

curl -sS -H "Authorization: Bearer $OUTFALL_GATEWAY_TOKEN" http://127.0.0.1:8787/api/status | python3 -m json.tool | head -80
```

Pass: worker `status: ready`, `modelId: qwen4-35b-a3b`, `contextMax: 262144`;
`/api/runners` lists vLLM rank 1 target server and llama.cpp rank 2 target
laptop (local availability is independent of the Modal worker); gate active, no
warnings.

------------------------------------------------------------------------

## 5. Scorecard (full run, from `python/`)

Do not edit the fixture. Both arms use the full chat-scorable set (96 rows, 72
six-tools rows; `six_tool_call%` is over 32 call rows). `score_worker.py` sends
the API key as a Bearer token and writes JSON + Markdown.

``` bash
cd /home/byte/Area_51/out-fall/outfall/python
BASE_ARGS=(
  --base-url "${WORKER_URL}/v1"
  --api-key "${OUTFALL_WORKER_TOKEN}"
  --model qwen4-35b-a3b
  --gpu H100
  --vllm 0.1.dev26393+gf247de72b
  --revision 96ea0a8503cae69ab63ba4710bce595e50d2998e
  --max-model-len 262144
  --kv-dtype nvfp4
  --parser qwen4
)
uv run python tools/score_worker.py "${BASE_ARGS[@]}" \
  --out ../packaging/scorecard-2026-12-16-qwen4-35b-a3b-vllm-h100.json \
  --md  ../packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100.md
uv run python tools/score_worker.py "${BASE_ARGS[@]}" --required \
  --out ../packaging/scorecard-2026-12-16-qwen4-35b-a3b-vllm-h100-required.json \
  --md  ../packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100-required.md
```

Pass bar: `six_tool_call%` **≥ 80** on the same fixture; `no_tool_needed%` and
`tool_absent%` unregressed; runtime labels name the GPU, vLLM version, revision,
`max_model_len`, kv dtype and parser. Measured 2026-12-16: `six_tool_call%` 87.5
(n=32), `no_tool_needed%` 100 (n=24), `tool_absent%` 100 (n=4),
`structured_call%` 100 (n=44), `overall%` 75.0 (n=96). If a future re-run misses
the bar, publish the measured number and the gap — never invent a multiplier.
The pre-existing TokenLab scorecards stay untouched.

------------------------------------------------------------------------

## 6. Hybrid E2E (same worker)

Run these eight acceptance turns against the gateway and capture statuses,
trimmed responses, `outfall` route/crossed fields, and ledger/audit/crossing
deltas. Use the frontier config above; never pass a caller `temperature: 0` to
SubQ.

1. `model: "router"`, trivial task (`Say OK`) → HTTP 200 local/worker answer,
   zero crossings.
2. `model: "router"`, hard task (e.g.
   `"This is beyond the local worker — delegate it to a stronger model. Ask the specialist for a concise three-step checklist to rotate a leaked API key safely."`)
   → worker-authored `DELEGATE`; one prepared + one result `delegation` ledger
   record; HTTP 200.
3. `model: "guide"` → teacher answer `[teacher subq/subq-savant-1.4]`, one `ask`
   prepared + result record; HTTP 200.
4. `model: "local"`, same delegate-triggering prose prompt → worker-only: HTTP
   200 normal completion, `crossed: false`, zero remote calls, zero ledger rows.
   A `DELEGATE` gets one local-only nudge; a second one returns the normal
   `local-only` fallback completion (not a 500).
5. `model: "guide"` + `x-outfall-private: true` (stream) → HTTP 400 JSON before
   SSE (`private mode forbids the teacher path`); no provider call, no new
   ledger/audit rows.
6. `model: "local"` + `x-outfall-private: true` → HTTP 200 worker answer,
   `crossed: false`, no ledger rows.
7. Providers removed (`providers: []`, no fallback) → delegate-triggering prose
   returns HTTP 200 normal local completion/fallback, never a 500.
8. Stop the worker mid-turn (`modal app stop outfall-worker -y`) → the gateway
   returns a clean error frame/status, stays alive (`/api/status` 200), no
   crash; redeploy/retry if practical.

Also run the full dossier delegate (`python/tools/demo_dossier.txt` through
`model: "router"`) with SubQ `reasoningEffort: "minimal"` + 240 s timeout:
expect HTTP 200, sanitized brief only in the crossing payload,
`**Worker's read**` present; record elapsed and tokens.

Pi plan/implement demo (after `outfall connect pi`):

``` bash
PATH="/home/byte/.bun/bin:$PATH" OUTFALL_API_KEY="$OUTFALL_GATEWAY_TOKEN" \
  ./tools/pi_demo.sh tools/agent_loop_task.txt /tmp/outfall-pi-demo
```

Pass: exit 0, plan extracted to `greeting.py` + `test_greeting.py`, both files
exist, pytest reports `1 passed`, and `VERIFICATION: PASS`. The verifier fails
if no test function/assert actually runs (the old false-pass bug is fixed).

Cross-check the ledger with the CLI and dashboard/API:

``` bash
uv run outfall --config ~/.outfall/worker-qwen4.config.json crossings --json --limit 500
# compare with GET /api/crossings
```

The records must agree (counts, task ids, order, markers); every prepared
payload must be the worker-authored sanitized brief or ask envelope, never the
full harness conversation or a private request. Keep sanitized evidence only; no
secrets or full private prompts in the saved bundle.

------------------------------------------------------------------------

## 7. Stop, dispose, rotate

``` bash
modal app stop outfall-worker -y
modal app list
modal container list
modal workspace proxy-tokens delete <wk-id> --yes
modal workspace proxy-tokens list
```

- Confirm all `outfall-worker` apps are `stopped` (0 tasks) and no containers
  remain. Delete the session Proxy Token; verify the list no longer shows it.
- Remove temp config/token/log files and
  `unset OUTFALL_WORKER_TOKEN OUTFALL_GATEWAY_TOKEN`; rotate any frontier key
  shared on the host.
- Keep the volumes only if another run is planned; otherwise delete them
  (`modal volume delete outfall-qwen4-hf --yes` and `...-vllm`).
- Never leave `--min-containers 1` running: it bills until `modal app stop`.
- The volume holds public weights/caches only; do not add prompts or private
  data. vLLM request logging is off by default here; do not enable it.

------------------------------------------------------------------------

## 8. Failure playbook

| Symptom                                   | Likely cause                                      | Fix                                                                                                                                       |
| ----------------------------------------- | ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| `401`/`403` from `*.modal.direct`         | Proxy Token missing/malformed or RBAC not granted | Use combined `wk-….ws-…` Bearer; `modal workspace proxy-tokens allow <wk-id> main`; never `--unauthenticated`                             |
| Repeated `503` at `/v1/models`            | Cold start / scale-to-zero                        | Wait/retry; check logs; deploy with `--min-containers 1` for a session                                                                    |
| Startup timeout / OOM                     | Startup timeout too short or model/recipe error   | Raise `--startup-timeout`; confirm volume paths; check logs; Qwen4 FP8 needs an 80 GB H100/H200                                           |
| `--cmd` unknown argument                  | vLLM flag mismatch                                | Use the exact `--cmd`; `--disable-flashinfer-autotune`, `--trust-remote-code`, `--speculative-config` are validated for this Qwen4 recipe |
| Tool call is prose/XML in `content`       | Wrong parser or missing tool flags                | Must be `--tool-call-parser qwen4 --reasoning-parser qwen4 --enable-auto-tool-choice`                                                     |
| `enable_auto_tool_choice` ignored warning | Rust frontend ignores the flag                    | Harmless: native calls still returned in verification; record the warning                                                                 |
| Scorecard `401`                           | Wrong `--api-key`                                 | Must be the Modal Proxy Token; verify direct `/v1/models` first                                                                           |
| Full dossier returns empty/timeout        | Frontier reasoning model hit output ceiling       | Use provider `reasoningEffort: "minimal"`, timeout 240 s, never caller `temperature: 0` on SubQ                                           |
| `pytest` says no tests ran in Pi demo     | Remote wrote wrong/missing file or misnamed tests | Fixed extractor labels `## file.py` headings; verifier executes uncollected `test_*`/top-level asserts and fails when nothing ran         |
| `model: local` returns 500 on delegate    | Old forced-local dead end                         | Fixed in 0.3.1: one local-only nudge, then normal 200 completion + `fallback`, zero crossings                                             |
| Wrong model/revision                      | Served name mismatch                              | Config `modelPath` must equal `--served-model-name` (`qwen4-35b-a3b`)                                                                     |

If the model revision is not `96ea0a85…` or the served window is not `262144`,
stop and report the deviation; the run is not the measured Qwen4 worker unless
the changed values are recorded beside the scorecard.

------------------------------------------------------------------------

## 9. Non-Modal fallback — dedicated rented GPU box

Use only if Modal is unavailable. Same pins, same evidence; one dedicated H100
80 GB, 32 vCPU / 128 GB RAM, private IP + SSH only, **no public 8000**,
destroy/replace disk after. On the box, after `nvidia-smi` confirms the GPU:

``` bash
export VLLM_API_KEY="$(openssl rand -hex 24)"
mkdir -p /data/hf /data/vllm
docker run -d --name outfall-worker --restart unless-stopped \
  --gpus all --ipc=host -p 127.0.0.1:8000:8000 \
  -e VLLM_USE_RUST_FRONTEND=1 -e VLLM_NO_USAGE_STATS=1 -e DO_NOT_TRACK=1 \
  -e HF_HOME=/data/hf -v /data/hf:/root/.cache/huggingface -v /data/vllm:/root/.cache/vllm \
  docker.io/vllm/vllm-openai@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286 \
  Qwen/Qwen4-35B-A3B-FP8 --trust-remote-code \
  --revision 96ea0a8503cae69ab63ba4710bce595e50d2998e --served-model-name qwen4-35b-a3b \
  --enable-prefix-caching --tensor-parallel-size 1 --max-model-len 262144 \
  --disable-flashinfer-autotune --kv-cache-dtype nvfp4 --attention-config.indexer_kv_dtype fp8 \
  --enable-auto-tool-choice --tool-call-parser qwen4 --reasoning-parser qwen4 \
  --speculative-config '{"method":"mtp","num_speculative_tokens":3,"index_share_for_mtp_iteration":true}' \
  --api-key "$VLLM_API_KEY" --host 0.0.0.0 --port 8000 --disable-uvicorn-access-log
```

Tunnel `ssh -N -L 8000:127.0.0.1:8000 user@worker-host`, set
`baseUrl: "http://127.0.0.1:8000/v1"`, `apiKey: "<VLLM_API_KEY>"`,
`modelPath: "qwen4-35b-a3b"`, `nCtx: 262144`. The warm-up, scorecard and E2E
checks are the same with that URL. At the end `docker rm -f outfall-worker`,
destroy the disk, and rotate the key. There is no 24 GB claim for Qwen4-35B; use
the laptop llama.cpp path for smaller models.

------------------------------------------------------------------------

## 10. Evidence bundle to hand back

- [ ] Pins: `modal server info outfall-worker/Server --json`, image digest, vLLM
  version, model revision, GPU, `max_model_len`, KV dtype, parser.
- [ ] `/v1/models` response (`qwen4-35b-a3b`, `262144`) and native tool-call
  smoke result.
- [ ] 256k numbers: prompt tokens, completion tokens, elapsed, needle found.
- [ ] Full scorecard baseline + `--required` JSON/MD pairs (and the runtime line
  printed in each).
- [ ] `/api/status` worker block (`ready`, `modelId`, `contextMax`),
  `/api/runners` engine order, E2E results 1–8 + dossier + Pi, crossings CLI vs
  `/api/crossings` agreement.
- [ ] Startup/shutdown excerpt with no prompts/secrets; stop + proxy-token
  deletion confirmation; volume retention; cost summary.
- [ ] Every deviation from this runbook with its exact error.

QA owns the independent verdict; no worker number is published before it. The
measured 2026-12-16 bundle is in
[`../../../../product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md`](../../../../product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md).
