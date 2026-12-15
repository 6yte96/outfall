---
type: reference
description: Independent QA verdict for the 0.3.0 Hybrid Beta code shots (BE-1 guide, BE-3 OpenAI eval adapter).
owner: QA
date: 2026-12-09
---

# Test report — 0.3.0 Hybrid Beta code shots

**Verdict: SHIP** (code shots only; the worker gate and release execution are
separate release gates). Independent QA, fresh context. The builders' summaries
were not trusted; every result below was re-run from the artifacts.

**Follow-up 2026-12-09:** every P2/P3 finding from the first pass was fixed and
independently re-checked; the final verdict remains **SHIP**. See [Follow-up —
P2/P3 closure](#follow-up--p2p3-closure-2026-12-09).

**Base:** `097d4fe` plus the uncommitted working-tree code shots (no commit, no
tag). **Environment:** Linux, Python 3.12.14, pytest 9.1.1, respx 0.23.1,
`uv`-managed `.venv`. **No network used.**

## Scope under review

Code: `gateway/resolve.py`, `gateway/gateway.py`, `core/router.py`,
`cli/connect.py`, `tools/rewrite_dataset/evaluate.py`; tests
`connect_pi_test.py`, `hybrid_surface_test.py` (new), `evaluate_openai_test.py`
(new). Pre-existing working-tree docs changes are not part of this verdict.

## Gate table

| #   | Gate                         | Result | Command                                                            | Evidence                                                                                                                                                                                                                                                                     |
| --- | ---------------------------- | ------ | ------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | Full suite                   | PASS   | `cd python && uv run pytest -q`                                    | `1025 passed, 1 warning in 62.30s`; the warning is the pre-existing FastAPI/Starlette `httpx` deprecation. 1,014 existing + 11 new.                                                                                                                                          |
| 1   | Lint                         | PASS   | `uv run ruff check src tests tools`                                | `All checks passed!` (exit 0)                                                                                                                                                                                                                                                |
| 1   | Types                        | PASS   | `uv run mypy src`                                                  | `Success: no issues found in 87 source files` (exit 0)                                                                                                                                                                                                                       |
| 2   | `guide` resolves             | PASS   | targeted tests + real-router probe                                 | `resolve_model("guide"                                                                                                                                                                                                                                                       |
| 2   | `/v1/models` advertises      | PASS   | `tests/hybrid_surface_test.py::test_models_lists_guide`            | `guide` present in the catalog; catalog round-trip test passes.                                                                                                                                                                                                              |
| 3   | Chat consult                 | PASS   | targeted test + independent harness                                | HTTP 200; text `[teacher deepseek/deepseek-chat]`; 1 provider call; 1 prepared + 1 result `kind="ask"` ledger row.                                                                                                                                                           |
| 3   | Anthropic consult            | PASS   | targeted test + independent harness                                | HTTP 200; text `[teacher …]`; 1 call; 1 prepared ask row.                                                                                                                                                                                                                    |
| 3   | Responses consult            | PASS   | targeted test + independent harness                                | HTTP 200; output text `[teacher …]`; 1 call; 1 prepared ask row.                                                                                                                                                                                                             |
| 3   | Ledger ordering              | PASS   | instrumented `FakeRemote` reads the ledger at call time            | The `prepared` ask row exists **before** the provider is invoked; a `result` row follows. Matches `privacy/crossing.py` and `_ask_help`.                                                                                                                                     |
| 4   | Private + guide (non-stream) | PASS   | independent harness, all three surfaces                            | HTTP **400** on chat/messages/responses; message `private mode forbids the teacher path`; 0 provider calls; 0 ask ledger rows; task text absent from the body. Body marker `{"outfall":{"private":true}}` also 400.                                                          |
| 4   | `error` event                | PASS   | code inspection `core/router.py` ask branch; `gateway/util.py:129` | The dedicated 400 carries one `error` event whose data is only the conflict message (no task text). `result_error()` requires that event for the gateway to surface `result.status`; the change is scoped to the ask+private branch, the delegate `_stay` path is untouched. |
| 5   | No-teacher path              | PASS   | independent harness                                                | Provider-but-no-teacher -> HTTP 200, 0 calls, 0 ledger rows; no provider -> HTTP 200. **A teacher chain that was tried and failed keeps the error shape: HTTP 500**, provider called once, prepared + `result(ok=false)` rows kept. No false 200.                            |
| 6   | Pi default                   | PASS   | real CLI in `mktemp -d`                                            | `models.json` ids `["router","local","guide"]`; label `Outfall guide (frontier consult)`; base URL `…/v1`; file owner-only.                                                                                                                                                  |
| 6   | Pi explicit override         | PASS   | real CLI with `--model router --model local`                       | ids `["router","local"]`; the operator's list wins.                                                                                                                                                                                                                          |
| 7   | Chat selector                | PASS   | selector probe + test                                              | 96 chat rows; **32 six-tool rows**; all carry a rendered `prompt` and are excluded by `_select_rows(rendered=False)`; `run_openai` uses `_select_chat_rows`.                                                                                                                 |
| 7   | Native call scoring          | PASS   | `tests/evaluate_openai_test.py`                                    | Native `tool_calls` -> bare `[{"name":…,"arguments":{…}}]`; scorer passes `structured/selected/call`.                                                                                                                                                                        |
| 7   | Prose stays prose            | PASS   | same test                                                          | `tool_choice` is `auto` on a prose row even with `--required`; parser sees text.                                                                                                                                                                                             |
| 7   | `--required` scope           | PASS   | same test                                                          | `required` only on `tool_call` rows; prose rows stay `auto`.                                                                                                                                                                                                                 |
| 7   | `--grammar` rejected         | PASS   | `python -m rewrite_dataset.evaluate --provider openai --grammar`   | exit 2: "`--grammar` only applies to `--provider completions`".                                                                                                                                                                                                              |
| 7   | Auth + telemetry             | PASS   | same test                                                          | `Authorization: Bearer sk-test`; `prompt_tokens`, `completion_tokens`, `elapsed_ms` recorded.                                                                                                                                                                                |
| 7   | Hermetic                     | PASS   | respx mock                                                         | No network: matched requests only; the test suite runs offline.                                                                                                                                                                                                              |
| 8   | Scope                        | PASS   | `git status --short -- python/`, `git diff --stat`                 | Only 4 src files (all Shot 1), `evaluate.py`, 3 test files. `pyproject.toml`/`uv.lock` untouched; version stays `0.3.0`; no new dependency (httpx/respx pre-declared).                                                                                                       |
| 8   | Shot 2 isolation             | PASS   | same                                                               | Shot 2 changed `tools/rewrite_dataset/evaluate.py` + its test only; `src/outfall` bears only Shot 1.                                                                                                                                                                         |
| 8   | Regression                   | PASS   | full suite + catalog test                                          | 1,014 existing tests still green (`1025 = 1014 + 11`); `harness_surface_test.py::test_model_catalog_advertises_the_worker_and_remotes` and `providers_api_test.py::test_catalog_shape` green.                                                                                |

## Defects

No P0/P1 found. The following do **not** block.

### [P2] Streaming `private + guide` returns HTTP 200 with an SSE error frame, not HTTP 400

- Environment: chat/messages/responses with `stream: true`.
- Expected: the contract says private + guide is a 400.
- Actual: HTTP 200; the body is an SSE error frame naming the conflict. The
  privacy boundary still holds: 0 provider calls, 0 ask ledger rows, no task
  text in the frame.
- Evidence: independent harness. The **same** framing applies to a pre-existing
  router-level 400 (worker context too large): non-stream 400, stream 200 +
  error frame. So this is the gateway's established SSE convention, not a Shot-1
  regression; the new suite does not cover the streaming case that
  `product/plans/2026-12-09-architecture-implementation-plan.md` §7 asked to
  test.
- Smallest fix: either return the 400 before the stream starts when the router's
  private+ask conflict is known, or state in `contracts.md` that streaming
  surfaces the 400 as an SSE error frame and add a test.

### [P2] No-teacher `guide` returns an error-shaped JSON body with HTTP 200

- Environment: provider configured but no teacher target, or no provider.
- Actual: HTTP 200 (as the contract requires) but the body is `{"error": {...}}`
  on all three surfaces, not a completion. The message is present; a harness
  reading `choices[0].message.content` finds no completion.
- Evidence: independent harness. This is the pre-existing gateway mapping of an
  `error` event to the response body, now paired with a 200 status.
- Smallest fix: emit the no-teacher message as normal completion text (keep the
  `error` event), or document the error-body shape in `contracts.md`.

### [P3] Duplicate `guide` ids in a pathological catalog config

- When a provider model or the worker model id is literally named `guide`,
  `/v1/models` lists `guide` more than once (capability + worker + provider).
  Routing still resolves to the consult capability. Cosmetic for a harness
  picker. The contract only requires that the capability not be shadowed.

### [P3] Eval adapter aborts on malformed native arguments

- `_tool_calls_as_text` does `json.loads(function.arguments)`. A vLLM
  constrained call should be valid JSON, but one malformed call would abort the
  eval run rather than score that row as a miss. The plan specified this shape;
  a defensive fallback would make the scorecard more robust.

## Attack matrix (code-shot surface)

| Area        | Result                                                                                                                                            |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Core flow   | PASS — guide resolves, reaches the teacher on all three surfaces, one prepared ask receipt before the call.                                       |
| Auth        | PASS — `/v1/models` and the surfaces stay auth-gated; Anthropic `x-api-key` path exercised; Pi writes owner-only.                                 |
| Input       | PASS — body private marker validated (non-bool/unknown keys rejected); invalid private header values rejected. Malformed eval arguments noted P3. |
| Data        | N/A — no migration or persisted schema in the shots; ledger format unchanged.                                                                     |
| Concurrency | N/A for the shots (teacher path writes prepared then result; not re-architected).                                                                 |
| Network     | PASS (hermetic) — no network in tests; provider failure keeps the error shape and a `result(ok=false)` receipt.                                   |
| Device      | N/A — server/CLI only.                                                                                                                            |
| Security    | PASS — private wins with 400, no provider call, no ledger row; no task text in the refusal; no new deps.                                          |
| Privacy     | PASS — prepared ledger receipt before every guide crossing; private path does not cross.                                                          |
| Performance | N/A — no hot-path change; the eval adapter is offline tooling.                                                                                    |
| Release     | Rollback is a checkout of the five code files + tests; no migration, no config/state change; `097d4fe` stays releasable.                          |

## Could not verify (needs the GPU worker box)

- A1 256k needle on 80 GB; A11 24 GB at 16–32k.
- A2 native `qwen3_xml` tool calls on the real vLLM/Qwen3-Coder host.
- A3 six_tool_call% ≥ 80 (30-row fixture) and the 72-row/18-seed report.
- A4 decode ≥ 20× / TTFT ≥ 10× the CPU baseline.
- A8 live hybrid E2E on Pi/opencode with a real worker (delegate + guide on one
  task; `outfall crossings` and the dashboard agree).
- Killed-vLLM-mid-turn clean return; wrong-key path.
- The eval adapter against a real vLLM (only the respx fake was verified).
- Clean wheel + `USER-JOURNEY` §6 #1–#5; PyPI publisher, tag, and site staging.
- Index/SEO checks: this repository has no public indexable surface; the public
  site is the separate `outfall-site` repo and was not in this review scope
  (marked unverified/N/A here).

## Rollback

Revert `gateway/resolve.py`, `gateway/gateway.py`, `core/router.py`,
`cli/connect.py`, `tools/rewrite_dataset/evaluate.py`, and the three test files.
No migration, config, or persisted state changes; the release branch is
releasable at `097d4fe`.

## Follow-up — P2/P3 closure (2026-12-09)

The P2/P3 findings from the first pass were fixed and independently re-checked
from the artifacts. This section supersedes the P2/P3 notes above; the original
context and verdict are kept. Re-run on the same `097d4fe` base with the
follow-up working-tree changes; no network.

### Follow-up gate table

| Gate                                       | Result | Command                                                               | Evidence                                                                                                                                                                                                                                                    |
| ------------------------------------------ | ------ | --------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Full suite                                 | PASS   | `cd python && uv run pytest -q`                                       | `1037 passed, 1 warning in 61.42s`; the warning is the pre-existing FastAPI/Starlette `httpx` deprecation. 1,014 + 11 + 12 = 1,037.                                                                                                                         |
| Lint                                       | PASS   | `uv run ruff check src tests tools`                                   | `All checks passed!` (exit 0)                                                                                                                                                                                                                               |
| Types                                      | PASS   | `uv run mypy src`                                                     | `Success: no issues found in 87 source files` (exit 0)                                                                                                                                                                                                      |
| P2-1 stream, marker                        | PASS   | independent harness                                                   | 400 JSON (`content-type: application/json`, no `text/event-stream`) on Chat/Responses/Anthropic; message names the conflict; 0 provider calls; 0 ask rows; task text absent.                                                                                |
| P2-1 stream, `defaultPrivate`              | PASS   | independent harness                                                   | Same 400 JSON on all three surfaces with **no** request marker; 0 calls; 0 rows.                                                                                                                                                                            |
| P2-1 stream, body marker                   | PASS   | independent harness                                                   | `{"outfall":{"private":true}}` → 400 JSON on all three.                                                                                                                                                                                                     |
| P2-1 non-stream, marker + `defaultPrivate` | PASS   | independent harness                                                   | 400 JSON on all three for both sources; 0 calls; 0 rows.                                                                                                                                                                                                    |
| P2-2 no-teacher                            | PASS   | independent harness                                                   | 200 normal completion on Chat/Responses/Anthropic; `ASK failed …` in the assistant content; no `error` key in the body; `fallback` event, no `error` event; 0 calls; 0 rows.                                                                                |
| P2-2 failed teacher                        | PASS   | independent harness                                                   | A tried-and-failed teacher chain still returns **500** with the error shape; 1 call; prepared + `result(ok=false)` rows kept.                                                                                                                               |
| P3-1 catalog dedupe                        | PASS   | independent harness                                                   | Provider model named `guide` → `/v1/models` ids contain `guide` exactly once; provider **and** worker both named `guide` → `['router','guide']`; `resolve_model("guide")` is `ask` and the request answers `[teacher guide/guide]`.                         |
| P3-2 malformed args                        | PASS   | independent harness (respx)                                           | Native `arguments: "{not valid json"` → no exception; the row is a scored miss (`call_ok=False`, `passed=False`), output `invalid tool call: read_file returned malformed arguments`.                                                                       |
| Regression: guide ×3                       | PASS   | independent harness                                                   | 200, `[teacher …]`, 1 call, 1 prepared row on Chat/Responses/Anthropic.                                                                                                                                                                                     |
| Regression: receipt ordering               | PASS   | instrumented provider                                                 | The prepared `kind="ask"` row is visible at provider-call time (1), then the result row follows.                                                                                                                                                            |
| Regression: streaming success              | PASS   | independent harness                                                   | Non-private `stream: true` guide still 200 and streams `[teacher deepseek/deepseek-chat] …`.                                                                                                                                                                |
| Regression: Pi                             | PASS   | real CLI in `mktemp -d`                                               | Default `["router","local","guide"]` + `Outfall guide (frontier consult)`; explicit `--model router --model local` still `["router","local"]`.                                                                                                              |
| Regression: adapter                        | PASS   | `pytest tests/{hybrid_surface,connect_pi,evaluate_openai}_test.py -q` | `38 passed`; `--grammar --provider openai` still exits 2 with the provider error.                                                                                                                                                                           |
| Scope                                      | PASS   | `git status`, `git diff --stat`                                       | `pyproject.toml`/`uv.lock` untouched; version `0.3.0`; no site/PyPI/runbook change in the Python diff; changed files are the expected Shot-1 + shared pre-check + catalog/router/evaluator. Shot 2 did not touch `src/outfall` beyond the shared pre-check. |

### P2/P3 closure

| Finding                          | State      | Evidence                                                                                                                    |
| -------------------------------- | ---------- | --------------------------------------------------------------------------------------------------------------------------- |
| P2-1 streaming private+guide 200 | **Closed** | 400 JSON before SSE on all three surfaces, marker / body marker / `defaultPrivate`, stream and non-stream; 0 calls; 0 rows. |
| P2-2 no-teacher error-shaped 200 | **Closed** | Normal 200 completion text + `fallback` event, no error body; failed teacher still 500.                                     |
| P3-1 duplicate `guide` id        | **Closed** | First-occurrence dedupe; one `guide` id with a provider/worker of that name.                                                |
| P3-2 malformed native arguments  | **Closed** | Caught; scored as a miss, run continues.                                                                                    |

No P0/P1 found in the follow-up.

## Verdict

**SHIP** — no open P0/P1 on the code shots. The guide route, `/v1/models`,
`connect pi`, the private 400 (non-stream), the prepared-before-call ledger, the
no-teacher path (with a real teacher failure still erroring), and the OpenAI
eval adapter all pass with evidence. The P2 notes (streaming status framing,
no-teacher body shape) should be fixed or documented before the tag but do not
block the code verdict. The worker scorecard and release execution remain
release gates outside this review.

**Final verdict after follow-up: SHIP** — every P2 and P3 is closed, no P0/P1,
the earlier gates still pass, and the scope is unchanged. The worker scorecard
and release execution remain release gates outside this review.

------------------------------------------------------------------------

# Consult tool follow-up (2026-12-14)

**Commit:** `25a6058`
(`feat(hybrid): outfall_consult tool injected and intercepted at the router`).
**Verdict: NO-SHIP** — two open P1s, one of them a privacy-boundary breach.
Independent QA, fresh context; the builder's summary and tests were not trusted.

**Environment:** Linux, Python 3.12.14, pytest 9.1.1, `uv`-managed `.venv`, no
network. The main working tree was dirty and changing during the review (an
unrelated provider-retry change in `providers/remote/openai_compat.py`,
`core/router.py:873` and `tests/providers_test.py`), so the commit was checked
out in an isolated worktree (`/tmp/opencode/outfall-qa`) and every number below
is from that pinned checkout. The dirty tree's two ruff findings and its
intermittent `test_registry_multi_account_failover` failure belong to that
uncommitted retry work, not to `25a6058`.

**Method:** an independent harness (not the builder's tests): a scripted local
worker, a recording remote, and a remote that snapshots the crossing ledger at
provider-call time. 27 checks, 24 pass, 3 fail.

## Gate table

| Gate                                          | Result   | Evidence                                                                                                                                                                                                                                                 |
| --------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Full suite at the commit                      | PASS     | `uv run pytest -q` in the worktree with `PYTHONPATH=<worktree>/python/src`: `1080 passed, 1 warning`. `python/tools/data/worker_identity.jsonl` is gitignored and had to be copied in from the main checkout; without it two unrelated eval tests error. |
| Lint at the commit                            | PASS     | `python -m ruff check src tests tools` → `All checks passed!`                                                                                                                                                                                            |
| Types at the commit                           | PASS     | `python -m mypy src` → `Success: no issues found in 88 source files`                                                                                                                                                                                     |
| Scope                                         | PASS     | `git show --name-only 25a6058` → exactly `core/consult.py`, `core/router.py`, `tests/consult_tool_test.py`. No Pi/version/PyPI/site/runbook change.                                                                                                      |
| Authorship: consult-only batch                | PASS     | Harness sees `tool_calls=None`; final text is the worker's second answer; exactly one teacher call.                                                                                                                                                      |
| Authorship: mixed batch (consult + real call) | PASS     | Only `bash` is relayed; the consult crosses once.                                                                                                                                                                                                        |
| Authorship: second consult after retry        | PASS     | One crossing; refused call is not relayed.                                                                                                                                                                                                               |
| Authorship: two consults in **one** batch     | **FAIL** | The second `outfall_consult` call is relayed to the harness. See Defect 1.                                                                                                                                                                               |
| Receipt ordering                              | PASS     | Ledger at provider-call time: `['prepared']`; after: `['prepared', 'result']`.                                                                                                                                                                           |
| No recursion                                  | PASS     | The consult provider call carries `options.tools is None`; its messages are `system` + `user` only.                                                                                                                                                      |
| Suppression: private                          | PASS     | Worker's tool list is `['bash']` (FakeLocal's recorded options).                                                                                                                                                                                         |
| Suppression: `model: local`                   | PASS     | `['bash']`.                                                                                                                                                                                                                                              |
| Suppression: no teacher                       | PASS     | `['bash']`.                                                                                                                                                                                                                                              |
| Budget: task-wide cap                         | PASS     | Cap 1, two turns sharing a `task_id`: exactly one crossing; the refusal writes no second `ask` row.                                                                                                                                                      |
| Budget: shared with the guide path            | PASS     | A failed-tool guide ask spends the one ask; the following consult is refused (one crossing total).                                                                                                                                                       |
| Invalid arguments                             | PASS     | No crossing; a validation tool result reaches the worker; no crash; worker's answer returned.                                                                                                                                                            |
| Procedure round-trip                          | PASS     | The procedure arrives as a `tool` message; the final text is the worker's own answer.                                                                                                                                                                    |
| Private / `model: local` interception         | **FAIL** | A worker-emitted consult crosses in both modes. See Defect 2.                                                                                                                                                                                            |
| Regression: guide on three surfaces           | PASS     | `tests/hybrid_surface_test.py` (52 targeted tests pass).                                                                                                                                                                                                 |
| Regression: private 400 before SSE            | PASS     | Same file: marker, body marker and `defaultPrivate`, stream and non-stream.                                                                                                                                                                              |
| Regression: 24h usage window                  | PASS     | `tests/request_events_test.py`.                                                                                                                                                                                                                          |
| Regression: priming flag default-off          | PASS     | `router_test.py::test_worker_examples_default_off_leaves_the_prompt_byte_identical`.                                                                                                                                                                     |

## Defects

### [P1] A second `outfall_consult` in one worker batch is relayed to the harness

**File:** `python/src/outfall/core/router.py:2174-2184`, `2260-2261`,
`2319-2322`

**Repro:** a local worker returns one `GenerateResult` whose `tool_calls` holds
two calls named `outfall_consult` (ids `c1`, `c2`), with a harness tool turn
(`opts.tools=[bash]`) and a teacher configured. Harness:
`/tmp/opencode/qa_consult_attack.py`, scenario `s_two_consults_one_batch`:

``` bash
cd /tmp/opencode && PYTHONPATH=/tmp/opencode/outfall-qa/python/src \
  /home/byte/Area_51/out-fall/outfall/python/.venv/bin/python qa_consult_attack.py
```

**Expected:** `ChatResult.tool_calls` is `None` (the harness never sees the
router's own affordance), and at most one consult crosses. **Actual:**
`tool_calls=[{'id': 'c2', 'function': {'name': 'outfall_consult', 'arguments': '{"question": "second"}'}}]`;
one crossing. **Cause:** `next(...)` selects one consult call and line 2184
removes only that object from `relay_calls`; the remaining consult call makes
`if not relay_calls: continue` false, falls through, and
`decide_tool_turn(..., has_tool_calls=True)` returns `relay`, so line 2321
returns it to the harness. **Impact:** the harness receives a tool call it never
offered and may try to execute it, or echo it back into the conversation (which
feeds Defect 2). A model that emits parallel calls, or a malformed one that
emits two, triggers it. **Smallest fix:** drop every call named
`outfall_consult` from `relay_calls`, not only the selected one, and handle each
consult call under the same one-per-turn rule.

### [P1] Private mode and `model: local` still cross when the worker emits `outfall_consult`

**File:** `python/src/outfall/core/router.py:2174-2261` (the interception is not
gated by `offer_consult`/`can_delegate`; `offer_consult` at 2042-2050 only
controls the tool surface), `_ask_help` at `3334` (no private check)

**Repro:** `private=True` (or `target={"mode": "worker-only"}`), a teacher
configured, and the local worker returns one `outfall_consult` call. Harness:
`qa_consult_attack.py`, scenario `s_boundary_interception`; evidence capture
`qa_consult_evidence.py`.

**Expected:** 0 provider calls, 0 `ask` ledger rows, no teacher text in the
private conversation (`docs/team/contracts.md` §7: private mode means no
provider call and no ledger row; `/v1/capabilities` promises no delegation for
`model: local`). **Actual:** 1 provider call; `ask prepared` + `ask result`
ledger rows, both with `private=false`; the teacher's procedure is injected into
the private turn and the worker answers from it. The teacher received the
sanitized envelope (`{"goal":"[project]", ...}`), so the gate did run; the
private promise did not. **Impact:** the boundary holds only while the model
behaves. A worker can emit this call under prompt injection from a tool result
(threat model T6), after seeing the name in an earlier turn, or when the harness
itself defines a tool with this name (the module docstring says the router's
copy wins). Defect 1 can put the call into the harness conversation, which the
worker then sees. **Smallest fix:** only intercept a consult call when
`offer_consult` is true; otherwise relay it as an ordinary harness call (or
return a refusal), and add the private check to `_ask_help` as the floor under
both.

## P2/P3 notes (do not block on their own)

- **P2** — an invalid consult call batched with a real harness call drops the
  real call: `router.py:2189-2203` `continue`s unconditionally, so
  `ChatResult.tool_calls` is `None` and the worker is asked again. Evidence:
  `qa_consult_secondary.py` (`relayed to harness: None`,
  `worker called again: True`).
- **P3** — the ask ledger records `private=false` even on the private crossing
  (`_ask_help` never passes the mode to `CrossingRecord.prepared`).
- **P3** — `ChatResult.crossed` stays `False` after a consult crossing, so a
  consumer reading it under-reports the turn.
- **P3** — `maxAsksPerTask` is per-request when the harness sends no `task_id`,
  because `chat_messages` mints one per call (`router.py:1023-1024`); the "per
  task" cap is per turn in practice. Pre-existing for the guide path.
- **P2, pre-existing, same root cause** — `_relay_guide` (`router.py:1850-1910`)
  also has no private-mode check, so private + failed tool +
  `autoAsk: on-tool-error` can cross. Out of this commit's scope, but the same
  guard should cover both paths.

## Not verified without a real worker model

The worker was scripted in every scenario. Unverified: whether a real
Qwen3-Coder worker ever emits `outfall_consult` (spontaneously, after a
procedure, or under injection), whether it applies the returned procedure, and
whether the consult improves pass@1. A live provider crossing was not possible
(no network). The two-consult batch needs the model to emit parallel calls; I
proved the router's handling, not the model's likelihood.

## Verdict

**NO-SHIP.** Two open P1s: a consult call reaches the harness, and a
worker-emitted consult crosses in private mode and under `model: local`. Both
are on the release gate's veto list. The full suite, lint and types are green at
the commit, the receipt ordering, suppression of the offer, recursion, budget
and invalid-argument paths are correct, and the earlier gates still pass; the
defects are in the interception's guard and batch handling, not in the consult's
normal path. Fix, add a regression test that fails now and passes after, and
re-run this review.

------------------------------------------------------------------------

# Consult tool re-run (2026-12-14)

**Commit:** `70cb33a` on top of `25a6058`. **Verdict: SHIP** — both P1s are
closed, the P2 and the private auto-ask hole are closed, and no P0/P1 remains.
One new P3 was found (telemetry, not blocking).

**Environment:** same as the first review (Linux, Python 3.12.14, `uv` venv, no
network), checked out in the isolated worktree at the commit. **Method:** the
same independent harness, extended to 43 checks (41 pass, 1 new P3, and the
full-suite run below); the builder's tests were not used as evidence.

## Gate table

| Gate                     | Result | Evidence                                                                                                                                   |
| ------------------------ | ------ | ------------------------------------------------------------------------------------------------------------------------------------------ |
| Full suite at the commit | PASS   | `pytest -q` → `1088 passed, 1 warning`                                                                                                     |
| Lint at the commit       | PASS   | `ruff check src tests tools` → `All checks passed!`                                                                                        |
| Types at the commit      | PASS   | `mypy src` → `Success: no issues found in 88 source files`                                                                                 |
| Scope                    | PASS   | `70cb33a` changes `core/router.py` + `tests/consult_tool_test.py`; `consult.py` is from `25a6058`. No Pi/version/PyPI/site/runbook change. |

## P1 closure

| #   | P1 from the first review                                           | State      | Evidence (independent harness)                                                                                                                                                                                                                                                                                                                   |
| --- | ------------------------------------------------------------------ | ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 1   | A second `outfall_consult` in one batch was relayed to the harness | **CLOSED** | Two consult calls in one `GenerateResult`: `ChatResult.tool_calls=None`; exactly 1 crossing; the second call gets a `not available again` tool result; the worker runs a second turn and its answer is returned; `crossed=True`. Regression test present: `consult_tool_test.py::test_two_consults_in_one_batch_are_both_kept_from_the_harness`. |
| 2a  | A worker-emitted consult crossed in private mode                   | **CLOSED** | `private=True`: 0 provider calls, 0 `ask` ledger rows, consult not relayed, worker gets a `not available in this mode` refusal, `ChatResult.private=True`. Regression test: `test_private_mode_never_crosses_for_a_worker_emitted_consult`.                                                                                                      |
| 2b  | The same under `model: local`                                      | **CLOSED** | `target={"mode":"worker-only"}`: 0 calls, 0 ask rows, not relayed, refusal tool result. Regression test: `test_model_local_never_crosses_for_a_worker_emitted_consult`.                                                                                                                                                                          |

## P2/P3 from the first review

| Finding                                         | State         | Evidence                                                                                                    |
| ----------------------------------------------- | ------------- | ----------------------------------------------------------------------------------------------------------- |
| P2: invalid consult dropped a sibling real call | **CLOSED**    | Invalid consult + `bash` in one batch: `tool_calls=['bash']`, 0 crossings. Regression test present.         |
| P2: `_relay_guide` crossed in private mode      | **CLOSED**    | `autoAsk: on-tool-error` + failed tool result + `private=True`: 0 teacher calls. Regression test present.   |
| P3: ledger `private` flag                       | **MOOT**      | No private crossing can be recorded now; the field is never set true, but the guarded path cannot reach it. |
| P3: `ChatResult.crossed`                        | **PARTIAL**   | Now true on a real consult crossing (correct), but false-positive on a cache-served consult — see below.    |
| P3: budget is per-request without a `task_id`   | **UNCHANGED** | Pre-existing; not part of this commit.                                                                      |

## Regression of the first review's passes

All still pass: consult-only (no consult in the result, worker's answer), mixed
batch (only `bash` relayed), retry (one crossing), receipt ordering (prepared
row visible at provider-call time, result after), no recursion (no tools in the
consult provider request), suppression (private / `model: local` / no teacher),
budget (task cap and shared with the guide path), invalid arguments, and the
procedure round-trip.

## New defect

### [P3] `ChatResult.crossed` is true when the consult was served from the knowledge cache

**File:** `python/src/outfall/core/router.py:2335`
(`crossed=… or consult_used`), with `consult_used` set at `2226` before
`_ask_help` decides whether to cross.

**Repro:** consult the same question twice with the same tools; the second is
served from the knowledge cache. Harness: `qa_consult_attack.py`, scenario
`s_cache_serves_no_crossing`.

**Expected:** `crossed` is "True only when a prepared crossing record was
written and the provider was called" (the field's own contract); the second turn
has no new ledger row. **Actual:** one provider call in total, one prepared
`ask` row, but the second `ChatResult.crossed` is `True`. The same expression
also covers an ask that was blocked before the provider call (not separately
reproduced). **Impact:** a consumer of `crossed` over-reports a crossing. No
privacy effect. **Smallest fix:** have `_ask_help` return whether a provider was
actually called (or set `crossed` from a per-turn flag set only after a
successful provider call), not from `consult_used`.

## Not verified without a real worker model

The worker is still scripted: whether a real worker emits `outfall_consult`,
emits two calls in one batch, or applies the procedure is unverified, and no
live provider crossing was possible (no network). The router's handling is what
this review proves.

## Verdict

**SHIP.** No open P0/P1. Both P1s are closed with independent evidence and a
regression test in the suite, the P2 and the private auto-ask hole are closed,
the earlier gates still pass, and the one new finding is a P3 telemetry
inaccuracy that does not block.
