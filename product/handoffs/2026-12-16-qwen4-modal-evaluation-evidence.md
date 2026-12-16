# Outfall Qwen4-on-Modal worker evaluation + hybrid E2E evidence — 2026-12-16 (UTC)

## Verdict

> **Follow-up 2026-12-16 (same day):** the initial FAIL was turn 4 only —
> `model: "local"` prose returning 500 on a DELEGATE-triggering prompt. The fix
> (one local-only nudge, then normal 200 completion with `fallback`, zero crossings)
> is in 0.3.1 and was live-rechecked on the retained Qwen4 Modal volumes: see
> [`2026-12-16-qwen4-recheck-evidence.md`](2026-12-16-qwen4-recheck-evidence.md).
> The initial FAIL line below is preserved as history; every other turn passed.


**FAIL** on one hybrid acceptance turn; all worker evaluation arms and the remaining hybrid turns passed.

- **Passed:** Modal deploy, Proxy Token auth, `/v1/models` warm-up, native tool-call smoke, full 96-row
  scorecard baseline + constrained arms, 256k proof (258,793 prompt tokens), hybrid turns 1/2/3/5/6/7/8
  (turn 8 mid-turn worker stop), full dossier delegate beat with handback, Pi plan/implement beat,
  crossings CLI vs `/api/crossings` agreement.
- **Failed:** E2E turn 4 — `model:"local"` with a DELEGATE-triggering prompt returned HTTP 500
  `{"error":{"message":"Worker could not answer directly.","type":"server_error"}}` instead of the
  required HTTP 200 local answer. It crossed nothing (0 new crossings, 0 new audit rows). This is a
  product bug in the forced-local prose path (see "Bugs vs limits" below).

## Deployment facts

- Modal profile/workspace: `enigma-deb392`; app `outfall-worker`, Server `Server`.
- Server URL: `https://enigma-deb392--outfall-worker-server.us-east.modal.direct`
- Initial eval deploy: app `ap-CuLQfxPYrAQX7dXChCv3qF`, server `fu-yWEN4PvSG9l2KzolyTKRZw`
  (deploy command returned in 3.476 s at 2026-12-16 16:52:39Z).
- Three redeploys were needed to stage a request that was still in flight when the app stopped for
  turn 8: app IDs `ap-E0z5JBbPEeTGmmeJGjdWH2`, `ap-5Q72PHAeJWHZwzsbydcX8w`, final
  `ap-NGjFsxDw4dd1itsuqW0rB6` / server `fu-aPpDRCAayQiFX19pNitD5t`.
  All outfall-worker apps are `stopped`, 0 tasks.
- GPU/region: 1x **H100 80GB**, region `us-east`, CPU 8, memory 65536 MiB, startup timeout 2400 s,
  scaledown window 900 s, `min_containers=1`.
- Image digest: `docker.io/vllm/vllm-openai@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286`
  (Modal image ID `im-ZKSWg5OyKpkExAWs9Kj1xr`).
- Volumes mounted: `outfall-qwen4-hf:/root/.cache/huggingface`,
  `outfall-qwen4-vllm:/root/.cache/vllm` (both retained at cleanup).
- Model: `Qwen/Qwen4-35B-A3B-FP8`, revision `96ea0a8503cae69ab63ba4710bce595e50d2998e`,
  served name `qwen4-35b-a3b`. Env: `VLLM_USE_RUST_FRONTEND=1`, `VLLM_NO_USAGE_STATS=1`,
  `DO_NOT_TRACK=1`.
- Actual vLLM version from logs: **`0.1.dev26393+gf247de72b`** (Rust frontend `vllm-frontend-rs`).
- Served `max_model_len`: **262144** (confirmed `/v1/models` and logs `Using max model len 262144`;
  GPU KV cache 3,767,905 tokens, 14.37x concurrency for 262,144-token requests).
- Auth: **Modal Proxy Token only** (`unauthenticated: false`). Fresh token named
  `outfall-qwen4-eval` created, allowed on `main`, used as Bearer; never printed or written into
  evidence. Deleted at cleanup.
- Startup log summary (no prompts/secrets):
  - `version 0.1.dev26393+gf247de72b`, model/revision and all requested flags accepted.
  - `Using max model len 262144`; `Using nvfp4 data type to store kv cache`; qwen4 tool/reasoning
    parsers loaded; Rust frontend started.
  - Warning: `argument 'enable_auto_tool_choice' currently has no effect in Rust frontend, ignoring`
    (native tool calls nevertheless worked).
  - Warning: slow tokenizer; `--gdn-prefill-backend triton` hint; MoE default config warning.
  - `GPU KV cache size: 3,767,905 tokens, Maximum concurrency for 262,144 tokens per request: 14.37x`;
    `OpenAI server is ready to accept requests ... model="qwen4-35b-a3b"`.
- Cold start: deploy created 16:52:39Z; container startup log 16:53:00Z; warm-up loop saw 17x HTTP
  503 from the proxy, first HTTP 200 `/v1/models` at 16:56:12Z (188.3 s from first poll, 16:53:04Z);
  Modal server stats reported **Startup time 201.20 s**. Later redeploy warm-ups: 177.1 s, 172.3 s,
  213.2 s from first poll.

## Direct worker smoke

- `/v1/models`: model id `qwen4-35b-a3b`, owned by `vllm-frontend-rs`, `max_model_len: 262144`.
- Native tool-call smoke (`tool_choice:"required"`, `parallel_tool_calls:false`,
  `reasoning_effort:"none"`, `get_weather`): HTTP **200**, 1.41 s, `finish_reason: "tool_calls"`,
  `get_weather` args `{"city": "Karachi"}`, prompt 187 / completion 27 / reasoning_tokens 0.

## Scorecards (full, no --limit)

Both arms exited **0** with no row errors/timeouts. Runtime lines:

- Baseline: `Runtime: gpu=H100 vllm=0.1.dev26393+gf247de72b revision=96ea0a8503cae69ab63ba4710bce595e50d2998e max_model_len=262144 kv_dtype=nvfp4 parser=qwen4`
- Required: same runtime line, constrained arm `--required` (yes).

Reported rates (identical in both arms):

| Rate | Bar value | Bar n | Six-only value | Six-only n |
|---|---:|---:|---:|---:|
| `six_tool_call%` | 87.5 | 32 | 87.5 | 32 |
| `tool_call%` | 63.6 | 44 | 62.5 | 32 |
| `tool_result%` | 66.7 | 24 | 60.0 | 20 |
| `no_tool_needed%` | 100.0 | 24 | 100.0 | 20 |
| `tool_absent%` | 100.0 | 4 | — | — |
| `structured_call%` | 100.0 | 44 | 100.0 | 32 |
| `exact_call%` | 63.6 | 44 | 62.5 | 32 |
| `overall%` | 75.0 | 96 | 72.2 | 72 |
| `held_out_overall%` | 100.0 | 32 | 100.0 | 24 |

- `score_worker.py` does not emit a `required_absent%` key; absent-tool behavior is reported as
  `tool_absent% 100.0` over n=4. Full bar n=96 rows; six-tool fixture n=72 rows.
- Per-seed six-tool calls: 7/8 seeds at 100% (4/4 each); `call-write-small-config` 0/4.
- Timing baseline: 96 calls, 8484 completion tokens, **54.636 s**, 155.3 tok/s.
- Timing required: 96 calls, 8484 completion tokens, **55.845 s**, 151.9 tok/s.
- Outputs: `/tmp/opencode/qwen4-eval/scorecard-baseline.json`,
  `/tmp/opencode/qwen4-eval/SCORECARD-baseline.md`,
  `/tmp/opencode/qwen4-eval/scorecard-required.json`,
  `/tmp/opencode/qwen4-eval/SCORECARD-required.md`.

## 256k proof (live worker, direct endpoint)

- Served window: `max_model_len = 262144` from `/v1/models`.
- `/tokenize` is exposed, but large responses (~1.1 MB+ token arrays) are truncated by the proxy
  (`IncompleteRead`); calibrated with small samples (12 tokens per 63-char filler repeat).
- A pre-calibration attempt with an arithmetic bug sent only 5,003 prompt tokens (HTTP 200, refusal,
  64 completion tokens) — not the 256k proof. Corrected calibration then ran the actual proof once:
- **HTTP 200**, **prompt_tokens = 258,793**, **completion_tokens = 13**, **elapsed = 8.95 s**,
  `finish_reason: "stop"`, answer `ORANGE-7-DELTA-9421`, **needle found = yes**. No OOM, no 503.
  Needle was placed near the end of the filler and the request asked for the code only.

## Hybrid E2E (gateway local, temp config 0600)

Config: `local` openai (`qwen4-35b-a3b`, nCtx 262144, baseUrl `<server>/v1`, Bearer proxy token,
`reasoningEffort:"none"`); provider `subq` openai-compat (`https://api.subq.ai/v1`,
`subq-savant-1.4`, temperature 1.0, `reasoningEffort:"minimal"`, enabled); delegation targets [],
fallback subq/subq-savant-1.4, defaults `{maxCost:0.5,maxIterations:3,timeoutSec:240}`,
`handback:true`; `teacher.targets=[subq/subq-savant-1.4]`, `maxOutputTokens:2048`, `autoAsk:off`
(needed for the guide path); privacy enabled redact/blockOnCritical; audit/crossing/request/decision
logs absolute under temp dir.

Gateway `/api/status`: worker `status=ready`, `modelId=qwen4-35b-a3b`, `contextMax=262144`,
gate active no warnings, provider `subq`. `/api/runners`: rank 1 vLLM target `server`
(available false/running false locally), rank 2 llama.cpp target `laptop` (available false/running
false locally), third unsloth; worker block `loaded`, activeModel `qwen4-35b-a3b`, alive true,
phase ready.

| # | Request | HTTP | Elapsed | Route | Crossed | Ledger deltas |
|---|---|---|---:|---|---|---|
| 1 | `model:"router"` "Say OK" | 200 | 0.74 s | worker `qwen4-35b-a3b` | false | crossings 0, audit 0; content `OK` |
| 2 | `model:"router"` hard delegate prompt | 200 | 23.62 s | remote `subq/subq-savant-1.4` | true | crossings +2 (1 prepared + 1 result, kind delegation, ok true), audit +1; handover keptFraction 0.0, taskChars 155, crossedChars 181, tokens 193/187; content 3121 chars |
| 3 | `model:"guide"` rotate-key question | 200 | 8.07 s | guide `subq/subq-savant-1.4` | true | crossings +2 (1 prepared + 1 result, kind ask, ok true), audit +2; content starts `[teacher subq/subq-savant-1.4]` |
| 4 | `model:"local"` DELEGATE-trigger prompt | **500** | 0.94 s | error; message `Worker could not answer directly.` | false | crossings 0, audit 0 |
| 5 | `model:"guide"` + `x-outfall-private: true` + stream | 400 | 0.0 s | JSON error before SSE: `private mode forbids the teacher path` | n/a | crossings 0, audit 0, requests 0, decisions 0 |
| 6 | `model:"local"` + `x-outfall-private: true` | 200 | 0.31 s | worker `qwen4-35b-a3b`, private true | false | crossings 0, audit 0; content `OK` |
| 7 | providers [] / no fallback, delegate-trigger prompt | 200 | 0.91 s | worker `qwen4-35b-a3b` | false | crossings 0, audit 0; normal local completion 895 chars (no 500) |
| 8 | Long in-flight request through gateway, `modal app stop outfall-worker -y` | 200 SSE + error frame | 10.81 s | upstream worker stopped | false | crossings 0, audit 0; `Worker error: ReadError` error frame, `[DONE]`; gateway alive, `/api/status` 200 (worker `status:"error"`), no traceback |

Turn-level notes:

- Turn 2: worker-authored DELEGATE crossed via gate with a sanitized brief; exactly one prepared and
  one result delegation record. No caller temperature sent (provider temperature 1.0).
- Turn 4: failed as above; `model:"local"` crossed nothing and added no ledger rows, but did not
  return a local completion.
- Turn 7: local-only gateway on port 8787 with `providers: []`, fallback [], teacher targets [];
  `model:"router"` produced a normal local answer (no error, no crossings).
- Turn 8: the stop was issued 0.51 s after request start while the request was in flight; the app stop
  call returned rc 0 in 1.57 s and the request ended at 10.81 s with an SSE error frame
  (`data: {"error":{"message":"Worker error: ReadError","type":"server_error","param":null,"code":null}}`).
  Gateway process stayed alive; `/api/status` still returned 200; no traceback in the gateway log.
  Earlier staging attempts did not catch an in-flight request (one hit the turn-4 500 bug before the
  stop; two completed before/around stop), so the worker was redeployed for the final stop. Recovery
  after this stop was not retried to save cost.

### Dossier delegate beat (addition)

- `python/tools/demo_dossier.txt` (3102 chars) sent to `model:"router"` with provider
  `reasoningEffort:"minimal"` from startup, timeout 240 s, no caller temperature:
  **HTTP 200**, **128.53 s**, route remote `subq/subq-savant-1.4`, `crossed=true`, content 3445 chars,
  `**Worker's read**` present = true, usage prompt 1844 / completion 4496.
- Handover: attempt 1, keptFraction 0.378143, taskChars 3102, crossedChars 1929, tokensCrossed 630,
  tokensFull 924. Ledger delta: +2 (one prepared + one result delegation, ok true, latency 119312 ms,
  tokensIn 556, tokensOut 4096), audit +1. The crossing payload was the worker-authored brief, not
  the full dossier (raw dossier text not present in payload).

### Pi plan/implement beat (addition)

- `pi` present at `/home/byte/.bun/bin/pi`; existing `~/.pi/agent/models.json` already had the
  `outfall` provider at `http://127.0.0.1:8787/v1` with `$OUTFALL_API_KEY` and router/local/guide
  models (200000 window, 16384 maxTokens); no re-merge was needed. Temp gateway key supplied only
  via env and never printed.
- Ran `./tools/pi_demo.sh tools/agent_loop_task.txt /tmp/opencode/qwen4-eval/pi-demo`:
  **exit 0**, phase 1 plan **236 chars**, extracted files `greeting.py` (46 chars) and
  `test_greeting.py` (88 chars). Phase 2 ran; verification output `1 passed in 0.00s` and
  `VERIFICATION: PASS`. Both `greeting.py` and `test_greeting.py` exist in the workspace; an
  independent `pytest -q` in the workspace also reported `1 passed in 0.00s`. No crossings were
  added by the Pi run.

### Crossings CLI vs API and ledger contents

- `uv run outfall --config <temp> crossings --json --limit 500` exit 0; `/api/crossings` and CLI
  summaries identical: **6 records, 3 prepared, 3 results, 3 crossings, 0 failed, payloadChars 4049,
  taskChars 3321**. TaskId/order/event/kind/ok/provider/model/chars markers matched exactly.
- Ledger: 3 prepared+result pairs, all `ok=true` — 2 `delegation` (turn 2, dossier) and 1 `ask`
  (turn 3). Every prepared payload has 2 messages (`system`, `user`) and is the worker-authored/
  sanitized brief or teacher ask; no full harness conversation, no full dossier, and no private-request
  rows crossed. Turn 5/6 private requests and turn 4/7/8 added no ledger rows.

## Bugs vs model/config limits

- **Product bug (turn 4):** on a prose turn with `model:"local"` (target mode `worker-only`) and a
  provider configured, when the worker emits a DELEGATE signal the forced-local branch returns
  `ChatResult(text="Worker could not answer directly.")` without a status, producing HTTP 500. The
  no-remotes path has a solo nudge/fallback returning a normal completion; the worker-only path with
  remotes present does not. Expected per acceptance: HTTP 200 local answer, crossed false, 0 crossings
  (it did have 0 crossings). Exact error:
  `{"error":{"message":"Worker could not answer directly.","type":"server_error","param":null,"code":null}}`.
- **Model/config observation:** SubQ dossier succeeded with provider `reasoningEffort:"minimal"` and
  cap 4096 in 128.53 s (completion 4496 incl. handback); no timeout/empty answer this run.
- **Endpoint quirk (not product):** direct vLLM `/tokenize` large responses (~1.1 MB+) were truncated
  by the Modal proxy (`IncompleteRead`); small-sample calibration worked and completion usage reported
  actual prompt tokens.

## Cleanup

- Local gateway processes stopped; ports 8787/8788 free; no `outfall serve` process remains.
- `modal app stop outfall-worker -y` completed (final stop during turn 8); `modal app list` shows all
  four outfall-worker apps `stopped`, 0 tasks; `modal container list` shows no active containers.
- Proxy token `outfall-qwen4-eval` deleted (`delete` exit 0); token list contains no such token name.
- Volumes `outfall-qwen4-hf` and `outfall-qwen4-vllm` remain (not deleted).
- `modal billing summary`: Metered Cost `$5.48` (Deployed Apps `$5.38`, Network Egress `$0.10`),
  Credits `-$5.38`, Network Egress Allowance `-$0.10`, Billed Cost `$0.00`.
- Temp secret/config/log/workspace files removed from `/tmp/opencode/qwen4-eval/`; kept only this
  sanitized `evidence.md` and the two scorecard `.json`/`.md` pairs.
- No repo files were written by this run. The working tree contained the lead's concurrent
  modifications (`python/tools/agent_loop.py`, `python/tools/pi_demo.sh`, etc.) noted in the addendum;
  those were not edited by this evaluation.
