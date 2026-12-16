# Test plan — 0.3.0 Hybrid Beta

**Date:** 2026-12-08. **Owner:** Architect. **Verdict owner:** QA. The release
is a measured hybrid on a real worker, not a boundary demo. Every claim below
has a command and an artifact; a claim without one is not a pass.

## 1. The risky assumptions

| #   | Assumption                                                                     | How it is tested                                                                                        | Pass                                                                                                         |
| --- | ------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| A1  | 30B-A3B FP8 fits one 80 GB card at 256k                                        | start vLLM at `--max-model-len 262144`; `/health`; a 200k-token needle                                  | 200 + the needle, no OOM                                                                                     |
| A2  | `qwen3_xml` returns native tool calls for this model                           | one chat request with the six-tool schema                                                               | `tool_calls[0].function.name` is right; `finish_reason: tool_calls`                                          |
| A3  | the worker clears the 80 % bar                                                 | 30-row six-tool fixture, native OpenAI arm; 72-row and 18-seed reported beside it                       | `six_tool_call%` ≥ 80; `no_tool_needed%` / `tool_absent%` unregressed                                        |
| A4  | the speed jump is real                                                         | same prompt, phi4-mini CPU baseline vs vLLM; median of 3                                                | decode ≥ 20×; TTFT ≥ 10×                                                                                     |
| A5  | `model: guide` reaches the teacher on all three surfaces, and Pi can select it | hermetic surface tests + `connect pi` + a live call per surface                                         | 200, `[teacher …]`, one `ask` ledger row; no-teacher is a 200 normal completion; `models.json` lists `guide` |
| A6  | private wins over guide                                                        | private marker **or `privacy.defaultPrivate`**, both stream and non-stream, on Chat/Responses/Anthropic | 400 before SSE; no provider call; no ledger row                                                              |
| A7  | a crossing cannot happen without a receipt                                     | unwritable ledger path + a delegate turn                                                                | provider not called; error event; no row lost                                                                |
| A8  | the hybrid works on a harness                                                  | Pi or opencode on the base URL; one real task                                                           | one delegate crossing + one guide crossing; `outfall crossings` shows both                                   |
| A9  | no remote still works                                                          | remove the provider key; ask a local task; then `model: local`                                          | local answer; no crossing; no 500                                                                            |
| A9b | `model: local` is a promise, not a hint                                        | remote configured + worker emits `DELEGATE` twice on a prose turn                                       | one nudge, then 200 normal completion + `fallback`; 0 remote calls; 0 ledger rows                            |
| A10 | the worker host's trust boundary is stated                                     | read `docs/team/threat-model.md`; site copy check                                                       | the page says "a host you control", not "your laptop"                                                        |
| A11 | the 24 GB fallback is honest                                                   | start 4-bit at 32k; a 32k request                                                                       | 200; the page says 16–32k, never 256k                                                                        |

## 2. Levels

### Hermetic (no network, no GPU) — every commit

``` bash
cd python
uv run pytest -q                 # 1,040
uv run ruff check src tests
uv run mypy src
```

- The new tests: `model: guide` on Chat, Responses and Anthropic shapes;
  precedence (`guide` before a provider of the same name); private + guide =
  400; `/v1/models` lists `guide`; no-provider guide is 200 with a message.
- The eval adapter gets a unit test with a fake OpenAI response: native
  `tool_calls` → the scorer sees the right tool/arguments; prose stays prose.

### Live worker — the box, once

1. **Bring-up** (`operations/runbooks/worker-host.md`): driver, Docker, vLLM,
   `/health`, `/v1/models`, one tool call.
2. **Scorecard**: three arms, 30-row bar + 72-row/18-seed report; raw JSON and
   the runtime line (GPU, driver, image digest, model revision, `max-model-len`,
   KV dtype, parser).
3. **Context**: a 200k-token needle on 80 GB; a 32k check on 24 GB.
4. **Hybrid E2E**: delegate + guide on Pi/opencode; ledger; dashboard agrees.
5. **Failure paths**: private header; no provider; wrong API key; killed vLLM
   mid-turn; unwritable ledger.

### Acceptance — `docs/USER-JOURNEY.md` §6

#1 install → `outfall init` → URL → one answer < 10 min; #2 restart reuses the
config; #3 `outfall connect pi` / one harness answer; #4 remove the provider key
→ local only; #5 status and dashboard agree. This runs on the clean host with
the wheel, not the working tree.

### Release

- The site staging page carries the measured scorecard and the limits; waitlist
  down.
- Release notes carry the promises, the non-promises, the worker number with its
  runtime, and the known gaps.
- No P0/P1 privacy or control issue.

## 3. Evidence format

A verdict names: the commit, the wheel, the runtime (GPU, driver, vLLM image
digest, model revision, `max-model-len`, KV dtype, parser), the command, and the
raw output. R29 applies: a score without its runtime is not a measurement. The
37.5 % demo stays visible as the baseline until the proper run replaces it.

## 4. Go / no-go (2026-12-11)

All four must be true:

1. worker scorecard green (A3, A4), or the measured gap published and the lead
   accepts it;
2. hybrid E2E green on the proper worker (A5–A9);
3. clean wheel + §6 green; PyPI publisher and tag workflow rehearsed;
4. site staging green, no waitlist, the trust wording in A10.

A failure in A6/A7/A8 is a **no-go**, not a note: private mode, the receipt and
the hybrid are the product.

## 5. Execution result — 2026-12-16

Measured on `Qwen/Qwen4-35B-A3B-FP8` (revision
`96ea0a8503cae69ab63ba4710bce595e50d2998e`, vLLM `0.1.dev26393+gf247de72b`, one
H100 80 GB, `max_model_len` 262,144, `nvfp4` KV, `qwen4` parser), full scorecard
baseline and `--required` arms:

- A1/A2: vLLM served 262,144; native structured `tool_calls` verified.
- A3: `six_tool_call%` **87.5** (n=32) clears the ≥80 bar; full bar n=96; rates
  reported with denominators: `tool_result%` 66.7 (24), `no_tool_needed%` 100
  (24), `tool_absent%` 100 (4), `structured_call%` 100 (44), `overall%` 75.0
  (96), `held_out_overall%` 100 (32); baseline = `--required`.
- A4: baseline 155.3 tok/s (54.636 s for 96 calls); the phi4-mini 37.5 % demo
  remains the historical baseline.
- A5–A9: the initial hybrid E2E ran 8 turns; turns 1–3 and 5–8 passed (local,
  delegate prepared+result, guide `ask` rows, private 400 before SSE, no-remote
  200 completion, mid-turn worker stop clean error) while turn 4
  (`model: "local"` prose) returned 500. That bug was fixed with regression
  tests; a separate live recheck then returned 200 local fallback with 0
  crossings/audit rows and 0 remote calls (non-stream, streaming and private).
  Crossings CLI = `/api/crossings`. Pi plan/implement demo exit 0, both files,
  `1 passed`; dossier delegate 200 with `**Worker's read**`.
- A10: threat model/runbook state "a host you control"; Proxy Token auth,
  volumes public weights only, cleanup done (app stopped, token deleted).
- A11: no 24 GB Qwen4 claim; laptop path is llama.cpp with smaller GGUF.
- The initial E2E found one P1: `model: "local"` prose returned 500 on a
  delegate-triggering prompt. Fixed (normal 200 completion + fallback, no
  crossing) with regression tests; live recheck passed on the same worker.
- Evidence: `product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md` and
  `product/handoffs/2026-12-16-qwen4-recheck-evidence.md`; scorecards in
  `packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100*.md`. QA verdict in
  `docs/team/test-report.md`.
