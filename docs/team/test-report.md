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
