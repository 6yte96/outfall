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
| A10 | the worker host's trust boundary is stated                                     | read `docs/team/threat-model.md`; site copy check                                                       | the page says "a host you control", not "your laptop"                                                        |
| A11 | the 24 GB fallback is honest                                                   | start 4-bit at 32k; a 32k request                                                                       | 200; the page says 16–32k, never 256k                                                                        |

## 2. Levels

### Hermetic (no network, no GPU) — every commit

``` bash
cd python
uv run pytest -q                 # 1,014 + the new guide surface tests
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
