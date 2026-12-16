---
type: reference
description: Independent QA verdict for the Outfall 0.3.1 release candidate: 2026-12-16 follow-up SHIP after fixes; initial NO-SHIP and earlier reports preserved below.
owner: QA
date: 2026-12-16
---

# Follow-up re-review — Outfall 0.3.1 release candidate (2026-12-16)

**Verdict: SHIP.**

The initial NO-SHIP blockers (P0 private prose `ASK` crossing, P1
`model: "local"` prose `ASK` / tool-turn auto-ask crossing, P2 `crossed=false`
on teacher crossings, P2 docs claims) are **closed** in the working-tree
candidate. I re-attacked the repaired paths from the live tree with my own
hermetic direct and gateway harnesses (not just the repo tests), re-ran the full
gates, and re-verified the new wheel/sdist from clean venvs. No open P0/P1
remains. The release is still **uncommitted/unpublished** — tag `v0.3.1`, PyPI
publish and the founder-owned visibility/site actions are pending, and the new
artifact hash has not been live-tested on Modal (the ASK guards are hermetic;
the prior H100 recheck on wheel `0542c3c2…` remains historical).

**Base:** branch `release/0.3.0`, HEAD `c476e0f`, uncommitted working tree (30
modified + untracked files; no commit/tag created). **Environment:** Linux,
Python 3.12.14, pytest 9.1.1, FastAPI 0.141.1, pydantic 2.13.4, httpx 0.28.1, uv
0.13.7. All checks below were re-run by QA from the artifacts; pytest is
hermetic. Read-only network checks: PyPI JSON, `gh repo view`, Modal list
commands.

## What I independently ran

### Direct router harness (`/tmp/opencode/qa031/probe_direct.py`, fresh temp dirs)

- **Private prose `ASK`, `target` = `auto` and `worker-only`**: `FakeLocal`
  replies
  `ASK {"goal":"Plan the private acquisition ... ada@acme.example", ...}`;
  teacher configured. Both modes → `remote.calls == 0`, 1 local turn,
  `private is True`, `crossed is False`, result text is the private fallback (no
  `ASK`, no `goal`, no `Acme` text), `crossings.jsonl` **0 lines**,
  `audit.jsonl` **0 lines**, no `ask_sent`/`ask_result`/`crossing_recorded`
  events.
- **`model: "local"` and worker id (`fake-1.5b` via `resolve_model` →
  `to_target`) prose `ASK`**: `remote.calls == []`, 1 local turn,
  `crossed is False`, `fallback` event, no `error` event, result text is
  `LOCAL_ONLY_FALLBACK` (no `ASK`/goal leak), **0 crossing / 0 audit rows**.
- \*\*Tool turn `model: "local"` and worker id +
  `teacher.autoAsk: "on-tool-error"`
  - failed tool result\*\*: `remote.calls == []`, worker's answer returned
    unchanged, `crossed is False`, **0 crossing / 0 audit rows**, no
    ask/crossing events.
- **Normal router prose auto-ask (non-private)**: 1 teacher call, 2 local turns,
  `crossed is True`, `crossing` summary
  `{kind: ask, provider: deepseek, model: deepseek-chat}`, **2 crossing rows**
  (prepared + result), audit rows written, `ask_sent` event. **Cache attack:** a
  second identical ask on the same router made no additional teacher call (total
  1), reported `crossed is False`, and left crossing rows at 2 — no false
  crossing on the knowledge/cache hit.
- **Normal router tool-turn auto-ask** (`recovery` messages +
  `autoAsk: on-tool-error`): 1 teacher call, `helped is True`,
  `crossed is True`, `crossing.kind == "ask"`, 2 crossing rows, worker's local
  answer returned.
- **Allowed paths retained:** user-triggered `target={"mode":"ask"}` calls the
  teacher once, text starts `[teacher deepseek/deepseek-chat]`, 2 crossing rows;
  private + ask returns status 400 `private mode forbids the teacher path` with
  0 new calls/rows.
- **Forced-local `DELEGATE` regression sanity:** `model: "local"` two `DELEGATE`
  replies → 0 remote calls, 2 local turns, normal local fallback, 0 crossing
  rows; private + local `DELEGATE` → 0 remote calls, `private is True`, private
  fallback, 0 crossing rows (the `_chat_messages` private-before-worker-only
  reorder preserved the private path).

### Gateway harness (`/tmp/opencode/qa031/probe_gateway.py`, live loopback HTTP)

- `model: "local"` and worker id `fake-1.5b`, prose `ASK`, **non-stream and
  stream** on `/v1/chat/completions`: HTTP **200**, local fallback text, no
  `ASK`/goal leak, no error frame/object, `[DONE]` on stream, 0 teacher calls, 0
  crossing/audit rows.
- `x-outfall-private: true` + `model: "router"` and `model: "local"`, prose
  `ASK`, **non-stream and stream**: HTTP **200**, private fallback text, no
  `ASK`/goal leak, `outfall.crossed` false on non-stream, `[DONE]` and no error
  frame on stream, 0 teacher calls, 0 crossing/audit rows.
- `model: "guide"` + `x-outfall-private: true`, **non-stream and stream**: HTTP
  **400**, `application/json`, message `private mode forbids the teacher path`,
  0 teacher calls, 0 crossing/audit rows.
- `model: "guide"` non-private non-stream: HTTP **200**, response starts
  `[teacher deepseek/deepseek-chat]`, 1 teacher call, 2 crossing rows, audit
  row(s), `outfall.route == "guide"`, `outfall.crossed is True`.

### Regression tests and suite

- Targeted subset (`ask_test.py`, `gateway_test.py`, `relay_help_test.py`,
  `router_test.py`, `consult_tool_test.py`, `hybrid_surface_test.py`): **138
  passed** in 10.89 s. Includes the new P0/P1 tests
  (`test_private_prose_ask_never_reaches_teacher_or_ledger` parameterized
  `auto`/`worker-only`,
  `test_forced_local_prose_ask_never_reaches_teacher_or_ledger`,
  `test_forced_local_tool_turn_auto_ask_never_reaches_teacher`,
  `test_local_model_prose_ask_never_crosses_through_gateway`,
  `test_auto_ask_marks_result_crossed_when_teacher_called`) and the updated
  `relay_help_test.py` (`helped` + `crossed` true + crossing summary).

## Gate table (new artifact)

| Gate                      | Result                      | Command / evidence                                                                                                                                                                                                                                                                                                                                                                             |
| ------------------------- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Full suite                | PASS                        | `cd python && uv run pytest -q` → **1131 passed, 1 warning in 76.72s** (the warning is the pre-existing Starlette/httpx deprecation).                                                                                                                                                                                                                                                          |
| Lint                      | PASS                        | `uv run ruff check src tests tools` → `All checks passed!`                                                                                                                                                                                                                                                                                                                                     |
| Types                     | PASS                        | `uv run mypy src` → `Success: no issues found in 90 source files` (strict 90 files).                                                                                                                                                                                                                                                                                                           |
| Lock                      | PASS                        | `uv lock --check` → `Resolved 102 packages in 6ms` (exit 0).                                                                                                                                                                                                                                                                                                                                   |
| Whitespace                | PASS                        | `git diff --check` → no output (exit 0).                                                                                                                                                                                                                                                                                                                                                       |
| Artifact hashes           | PASS                        | `python/dist/outfall-0.3.1-py3-none-any.whl` sha256 `87c1d35bb299c6f4b0d49b56e1fc0cbc067e302a70377b6065ad5c46011530c6`; `outfall-0.3.1.tar.gz` sha256 `ff6d0aa6739e3ca7d7ed017691667d5648402f89e84ef7f8166b36965791710c` — both match the new hashes given to QA (old `0542c3c2` was the forced-local live-recheck wheel only).                                                                |
| Twine                     | PASS                        | `uvx twine check python/dist/outfall-0.3.1-py3-none-any.whl python/dist/outfall-0.3.1.tar.gz` → PASSED both.                                                                                                                                                                                                                                                                                   |
| Wheel contents            | PASS                        | 100 files; `outfall/py.typed`, `gateway/site/{index.html,app.js,styles.css}`, `dist-info/licenses/{LICENSE,NOTICE}` present; no `tests/`, `tools/`, `__pycache__`, `.pyc`.                                                                                                                                                                                                                     |
| Sdist contents            | PASS                        | 100 entries; includes `outfall-0.3.1/LICENSE`, `NOTICE`, dashboard assets; no `tests/`/`tools/`/`__pycache__`.                                                                                                                                                                                                                                                                                 |
| Clean venv — wheel        | PASS                        | Fresh `uv venv /tmp/opencode/qa031/venv-wheel2 --python 3.12`; installed wheel path only; from `/tmp/opencode/qa031` `outfall --help` OK; `outfall.__version__` and metadata `Version` = `0.3.1`; `License-Expression: Apache-2.0`; `License-File: ['LICENSE','NOTICE']`; dashboard assets + `py.typed` readable.                                                                              |
| Clean venv — sdist        | PASS                        | Fresh `/tmp/opencode/qa031/venv-sdist2`; `outfall --help` OK; version `0.3.1`, `License-Expression: Apache-2.0`.                                                                                                                                                                                                                                                                               |
| License files             | PASS                        | `cmp python/LICENSE LICENSE` and `cmp python/NOTICE NOTICE` both identical.                                                                                                                                                                                                                                                                                                                    |
| Version consistency       | PASS                        | `python/pyproject.toml` 0.3.1, `src/outfall/__init__.py` fallback 0.3.1, dashboard `index.html` `v0.3.1`, `python/uv.lock` outfall 0.3.1; wheel METADATA `Version: 0.3.1`, `License-Expression: Apache-2.0`.                                                                                                                                                                                   |
| Tags / PyPI / repo        | PASS (expected pre-publish) | `git tag --list v0.3.1` empty; PyPI JSON latest `0.3.0`, releases only `0.3.0`, both files `yanked: true` (reason `wrong`), no `0.3.1`; `gh repo view`: `6yte96/outfall`, `PRIVATE`.                                                                                                                                                                                                           |
| Modal cleanup (read-only) | PASS                        | `modal app list --json`: **5 `outfall-worker` apps, all `stopped`**; `modal container list`: no active containers; `modal workspace proxy-tokens list`: empty; `modal volume list`: only retained `outfall-qwen4-hf` and `outfall-qwen4-vllm`. No new spend/resources during QA.                                                                                                               |
| Secrets scan              | PASS                        | No real `wk-…`/`ws-…`/`sk-…` token values or Bearer tokens in changed docs/tests/tools/evidence/release notes. Only pre-existing test fixtures/placeholders (`sk-test-123456` in `gateway_test.py:720,727`, `sk-x`, etc.); no secrets printed.                                                                                                                                                 |
| Docs counts/claims        | PASS (one residual P3 note) | `README.md`, `python/README.md`, `docs/STATUS.md`, `docs/team/releases/0.3.1.md`, `product/releases/2026-12-16-release-notes-0.3.1.md`, runbook, `product.md`, `state.md` all say **1,131** tests; no stale `1,125` except historical handoff. `docs/team/state.md` gates now `deploy: pending`, `ship: pending`, phase says re-review pending — correct for lead to finalize after this SHIP. |
| Release workflow          | PASS (reviewed, unchanged)  | `.github/workflows/release.yml` still validates tag `v0.3.1` vs pyproject and publishes via trusted publishing; no `v0.3.1` tag yet.                                                                                                                                                                                                                                                           |

## Initial findings — closure status

| Initial finding                                                                         | Status                                 | Independent evidence                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| --------------------------------------------------------------------------------------- | -------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **[P0] Private prose `ASK` crosses to teacher/provider and writes crossing/audit rows** | **CLOSED**                             | `_auto_ask` now guards `state.private or state.worker_only` (`router.py` ~3389-3402) and returns None; `_chat_messages` private branch before worker-only returns private fallback. Direct + gateway (non-stream/stream, `auto`/`worker-only`) probes: 0 teacher calls, 0 crossing/audit rows, no ASK/goal leak, private result; new tests in `ask_test.py` and `gateway_test.py` pass.                                                                                                 |
| **[P1] `model: "local"` / worker id prose `ASK` and tool-turn `autoAsk` cross teacher** | **CLOSED**                             | `_auto_ask` guard + `_relay_guide` refuses `forced_local` (now computed before `_relay_guide` in `_relay_local`). Direct + gateway probes for `model: local` and `fake-1.5b`: prose non-stream/stream 200 local fallback, 0 calls/rows; tool turn with `autoAsk: on-tool-error` + failed tool result: 0 calls/rows, worker answer returned, `crossed=False`. New tests pass.                                                                                                            |
| **[P2] Normal auto-ask reported `crossed=false` despite a teacher crossing**            | **CLOSED**                             | `_ask_help` success returns `crossed: True` + `crossing` summary; `_auto_ask` copies onto recovered `ChatResult`; `_relay_guide`/`_relay_local` propagate guide/consult crossing. Direct normal auto-ask probe: 1 call, `crossed is True`, crossing summary kind `ask`, 2 rows, audit rows; cached second ask: total calls 1, second `crossed False`, rows still 2. Normal relay guide probe and updated `relay_help_test.py`: `helped=True`, `crossed=True`, crossing summary, 2 rows. |
| **[P2] Public docs stated private/local never cross / stale auto-ask wording**          | **CLOSED**                             | README Mode 1 now lists three entry points and private/local exclusions; `python/README.md`, `docs/STATUS.md` private/local rows, `docs/HARNESS-INTEGRATION.md` local row, `docs/WORKER-MODES.md`, `docs/team/contracts.md` model/errors/limits rows, `docs/team/test-plan.md` §5, `ADR-002`, `docs/team/releases/0.3.1.md` updated; claims match probes. Minor residual `docs/WHAT-IS-OUTFALL.md` wording noted below (P3, non-blocking).                                              |
| **[P3] Stale scorecard title / E2E wording**                                            | **CLOSED (generator) / residual note** | `python/tools/score_worker.py:176` now emits `# Worker scorecard {OUTFALL_VERSION}`; test-plan/ADR-002/release-note E2E precision fixed. The already-generated 2026-12-16 raw MDs keep `# Worker scorecard 0.3.0` as historical artifacts (acceptable residual P3), and the tool's default output paths still say `scorecard-0.3.0`/`SCORECARD-0.3.0.md` (minor, fix opportunistically).                                                                                                |

## Residual non-blocking notes

- **Historical scorecard MD title / default paths (P3):**
  `packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100*.md` still open with
  `# Worker scorecard 0.3.0` (generated before the generator fix);
  values/runtime labels are correct and repo copies match the raw evidence.
  `tools/score_worker.py` now uses package version in the title, but its
  `DEFAULT_OUT`/`DEFAULT_MD` still point at `scorecard-0.3.0.*`; update later.
- **Stale product-story wording (P3):** `docs/WHAT-IS-OUTFALL.md:319` still says
  "The teacher path is requested explicitly today; the worker does not yet ask
  unprompted" and line ~325 says tool accuracy is below the bar; code/README/
  WORKER-MODES now document bounded prose auto-ask and the measured cloud worker
  clears 87.5% (laptop models remain model-dependent). Update in a docs pass;
  not a product/privacy blocker.
- **New wheel not live-H100 rechecked:** wheel `87c1d35b…` / sdist `ff6d0aa6…`
  contain the hermetic ASK guards and crossing-flag fix; the earlier live Modal
  recheck used wheel `0542c3c2…` and remains historical evidence. No new Modal
  spend was needed; if desired, run a tiny smoke before/after publish — judged
  non-blocking because the changed paths are local guards and the hermetic suite
  \+ independent probes cover them.
- **Release mechanics still pending:** working tree is uncommitted (30 modified
  - untracked files); required new files (`python/tests/demo_tooling_test.py`,
    `docs/team/architecture/ADR-002-qwen4-worker.md`,
    `docs/team/releases/0.3.1.md`,
    `packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100*.md` + JSON,
    `product/handoffs/2026-12-16-qwen4-*-evidence.md`,
    `product/releases/2026-12-16-release-notes-0.3.1.md`) are untracked and must
    be staged; internal untracked notes (`llm-fundamentals-guide.*`,
    `docs/team/research/*`) remain unstaged and should stay out of public
    history. Lead must commit/push, tag `v0.3.1`, verify workflow/PyPI clean
    install, GitHub release, update `state.md` gate rows, and founder flips repo
    visibility / `outfall-site` swap.
- **Out-of-scope / not re-verified in this follow-up:** new live H100 run,
  billing re-query (old evidence $5.72/billed $0.00 remains historical),
  `outfall-site` copy/index (separate repo), post-publish PyPI install.

## Follow-up verdict

**VERDICT: SHIP** — no open P0/P1/P2; P0/P1 fixes independently reproduced
closed; regression tests present and green; new wheel/sdist hashes verified,
twine PASS, clean-venv smoke pass, 1,131 tests / ruff / mypy strict / lock
clean; docs and `state.md` counts/claims consistent with code (minor P3
WHAT-IS-OUTFALL/title notes only). Release readiness: **QA-approved candidate;
tag/publish still pending** — lead commits and tags `v0.3.1`, publishes via
trusted publishing, verifies PyPI clean install/metadata, records evidence and
updates gate rows; founder owns repo visibility flip and `outfall-site` swap.

------------------------------------------------------------------------

# Initial report (preserved as history) — Outfall 0.3.1 release candidate (2026-12-16; NO-SHIP)

**Verdict: NO-SHIP.**

One **P0 privacy-boundary breach** and one **P1 promise breach** were reproduced
in the working-tree candidate. Both are in the prose/tool `ASK` auto-ask paths,
not in the `DELEGATE` path that 0.3.1 fixed. The P0 report in this file is not
satisfied by "private + guide 400" or by the forced-local `DELEGATE` recheck:
with a teacher configured, a private or `model: "local"` request whose worker
emits `ASK` calls the teacher remote and writes prepared + result crossing rows.
No regression test covers these paths yet. Because the release has not been
tagged or published, rollback is trivial — do not tag `v0.3.1` until fixed,
re-tested and re-built (wheel hashes will change).

**Base:** branch `release/0.3.0`, HEAD `c476e0f` plus the dirty working tree
containing the 0.3.1 candidate (25 modified + untracked files; no commit/tag
created). **Environment:** Linux, Python 3.12.14, pytest 9.1.1, FastAPI 0.141.1,
pydantic 2.13.4, httpx 0.28.1, uv 0.13.7. All checks below were re-run from the
artifacts; builders' summaries were not trusted. No network was used for pytest
(hermetic); only read-only PyPI JSON, `gh repo view` and read-only Modal list
commands touched the network.

## Blocking findings

### [P0] Private request crosses to the teacher when the worker emits `ASK` in a prose turn

- **Environment:** repo working tree, Python 3.12.14; independent FakeLocal /
  FakeRemote harness (no network), teacher target configured
  (`providers: [deepseek]`, `teacher.targets: [deepseek/deepseek-chat]`,
  `privacy: {enabled: true, mode: redact, blockOnCritical: true}`).
- **Steps:** 1. Start `Outfall` with a `FakeLocal` whose first reply is
  `ASK {"goal":"Plan the private acquisition of Acme Corp for 4.2 million dollars; contact ada@acme.example","tools":["bash"],...}`
  (second reply `"final local answer"`). 2. Call
  `router.chat_messages([{"role":"user","content":TASK}], ChatMessagesOptions(target={"mode":"auto"}, private=True))`.
  Repeat with `target={"mode":"worker-only"}` (private + local).
- **Expected:** private mode never reaches the sanitizer, teacher or provider;
  zero provider calls; zero crossing/audit rows (docs/STATUS.md:62 and the
  private-mode contract). The worker's `ASK` line is protocol syntax and must
  not become an outbound call.
- **Actual:** **1 teacher remote call** in both cases; remote payload contains
  the worker's goal with the email redacted but the rest of the private task
  (`Plan the private acquisition of Acme Corp for 4.2 million dollars`); the
  privacy sanitizer runs (`outcome: generalised`); `crossings.jsonl` gets **2
  rows** (`prepared` + `result`, `kind: "ask"`, `private: false`) and
  `audit.jsonl` gets **2 rows**; the crossing row's `reason` stores the raw goal
  including `ada@acme.example`; `ChatResult.crossed` is still **False**.
- **Code:** `python/src/outfall/core/router.py:1575` calls `_auto_ask`
  unconditionally; `_auto_ask` (`router.py:3361-3391`) checks neither
  `state.private` nor `state.worker_only`; `_ask_help` writes the crossing at
  `router.py:3574-3588` and calls the teacher.
- **Impact:** a private request's worker-authored goal can be sent to a
  third-party provider and persisted in the crossing ledger; the core promise "A
  private task never reaches the sanitizer or a provider at all" is false even
  with `blockOnCritical: true`. Existing tests cover private + consult on a tool
  turn (`consult_tool_test.py`), private + guide 400, and private `DELEGATE`,
  but not private prose `ASK`.
- **Smallest fix:** skip `_auto_ask` when `state.private` (and do not let the
  raw `ASK` line fall through to prose); return the private fallback / local
  completion instead. Keep the user-triggered `model: guide` path, which already
  refuses private with 400.
- **Regression test:** new test: teacher configured, private=True, prose worker
  replies `ASK ...`; assert 0 remote calls, no crossing/audit rows, no `ASK`
  text leak, private fallback text, `ChatResult.private is True`.

### [P1] `model: "local"` still leaves the machine on worker `ASK` (prose) and auto-ask (tool turn)

- **Environment:** same hermetic harness; provider + teacher targets configured;
  `teacher.autoAsk: "on-tool-error"` for the tool-turn case.
- **Steps:**
  1. **Prose:** `target={"mode":"worker-only"}` (and worker model id
     `fake-1.5b`, resolved by `resolve_model` to `worker-only`), worker reply
     `ASK {"goal":"Plan the private acquisition ...","tools":["bash"],...}`.
  2. **Tool turn:** `tools=[bash]`, `target={"mode":"worker-only"}`,
     conversation includes a failed tool result
     (`{"role":"tool","content":"Traceback: boom"}`),
     `teacher.autoAsk: "on-tool-error"`, worker replies
     `"I will handle it myself."`.
- **Expected:** `model: "local"` / worker model id never crosses — no teacher
  call, zero crossing/audit rows, no use of sanitizer; docs say "never leaves
  the machine" (`python/README.md:74`), `Crosses? never` (`contracts.md` table),
  and `/v1/capabilities` advertises no delegation.
- **Actual:**
  - Prose: **1 teacher remote call**, **2 crossing rows** (`private: false`),
    `crossed=False`, response is the nudged local answer. Both `model: "local"`
    and worker model id reproduced.
  - Tool turn: **1 teacher remote call**, **2 crossing rows**; `res.crossed` is
    **False**. `_relay_guide` (`router.py:1932-1938`) checks only private and
    `autoAsk`, not the forced-local target; the call at `router.py:2098` runs
    before `forced_local` is computed at `router.py:2106`.
- **Impact:** a caller choosing `model: "local"` specifically to keep data on
  the machine can still have a teacher crossing triggered by model output or a
  failed tool result. This is the same "promise, not a hint" class the 0.3.1
  `DELEGATE` fix addressed, left open on the `ASK` paths.
- **Smallest fix:** treat `worker_only` like `private` for auto-ask/guide: guard
  `_auto_ask` when `state.worker_only` and return the local-only fallback (no
  raw `ASK` line); guard the `_relay_guide` call (or compute `forced_local`
  before it and return `None` for worker-only turns), leaving user-invoked
  `model: "guide"` unchanged (that is explicitly a teacher request).
- **Regression test:** two tests: (a) prose `model: "local"` + `ASK` + teacher
  configured → 0 teacher calls, 0 crossing/audit rows, 200 local fallback; (b)
  tool turn `model: "local"` + `autoAsk: on-tool-error` + failed tool result → 0
  teacher calls, 0 crossing/audit rows, worker answer returned.

## Non-blocking findings

### [P2] Auto-ask crossings report `ChatResult.crossed = False` on a normal router turn

- **Environment:** hermetic harness with teacher configured, `model: "router"`
  (`target={"mode":"auto"}`), non-private, worker reply `ASK {...}` then
  `final answer`.
- **Steps:** call `chat_messages(...)`; inspect remote calls, crossing ledger,
  and `res.crossed`.
- **Expected:** per the field contract (`core/router.py:472`, "True only when a
  prepared crossing record was written and the provider was called"), `crossed`
  is True when the teacher is called.
- **Actual:** 1 teacher call, 2 crossing rows, `res.crossed == False`. The
  `_ask_help` path does not set the result's crossing flag. No privacy effect,
  but a harness reading `crossed` is told nothing left when something did.
- **Smallest fix:** have `_ask_help` report whether a provider was actually
  called (or set a per-turn flag) and populate `ChatResult.crossed`/`crossing`
  on the auto-ask recovery turn.
- **Regression test:** non-private router prose `ASK` with a teacher: assert
  `crossed is True` and one prepared crossing record.

### [P2] Public docs state behavior contradicted by the reproduced P0/P1

- `README.md:34-36` says "The worker does not yet ask unprompted in a prose turn
  — that needs a turn boundary"; the router does auto-ask in prose
  (`router.py:1575`,
  `ask_test.py::test_worker_auto_asks_and_gets_one_recovery_turn`),
  `docs/WORKER-MODES.md:161` already says auto-ask is shipped in prose, and the
  probes above prove it fires. This stale claim is why the path had no private /
  local-only guard.
- `docs/STATUS.md:62` says private tasks reach "no sanitizer, no teacher, no
  provider"; `python/README.md:74` and `docs/HARNESS-INTEGRATION.md` say
  `model: "local"` never leaves the machine; `docs/team/contracts.md` says
  `Crosses? never`. All are false on the `ASK` paths above until the P0/P1 fixes
  land.
- Update these strings with the fix, and keep the release notes' limits section
  (rented host, no 24 GB Qwen4, no tuned adapter, no price/savings claim) in
  sync.

### [P3] Stale scorecard title and E2E wording

- `python/tools/score_worker.py:171` hardcodes `# Worker scorecard 0.3.0`; the
  2026-12-16 0.3.1 scorecards in `packaging/` therefore carry a 0.3.0 title.
  Values/runtime labels are correct (see gate table); only the generated title
  is stale.
- `docs/team/test-plan.md` §5 says A5–A9 "hybrid E2E ran 8 turns ... local-only
  200 fallback", but the initial 8-turn run's turn 4 was the 500; the 200
  local-only result came from the separate forced-local live recheck after the
  fix. Release notes and handoff state this correctly (initial fail + recheck);
  make the test-plan sentence equally explicit. Same precision for
  `docs/team/releases/0.3.1.md` and ADR-002's E2E line.

## Local gates and build evidence (all PASS)

| Gate                | Result          | Command / evidence                                                                                                                                                                                                                                                                                                                                                      |
| ------------------- | --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Full suite          | PASS            | `cd python && uv run pytest -q` → `1125 passed, 1 warning in 75.45s`; warning is pre-existing Starlette/httpx deprecation.                                                                                                                                                                                                                                              |
| Lint                | PASS            | `uv run ruff check src tests tools` → `All checks passed!`                                                                                                                                                                                                                                                                                                              |
| Types               | PASS            | `uv run mypy src` → `Success: no issues found in 90 source files` (strict).                                                                                                                                                                                                                                                                                             |
| Lock                | PASS            | `uv lock --check` → `Resolved 102 packages in 6ms` (exit 0).                                                                                                                                                                                                                                                                                                            |
| Artifact hashes     | PASS            | `dist/` is at `python/dist/`: wheel `outfall-0.3.1-py3-none-any.whl` sha256 `0542c3c22027c7aca7582217ecf86de10f7a54ad580c4fb5e7a678cd0d35cd2d`; sdist `outfall-0.3.1.tar.gz` sha256 `b0b745d8337094e6d1dc2d73783916d55e426439e7b55cbe8b62481691b6bb40` — both match the recorded hashes.                                                                                |
| Twine               | PASS            | `uvx twine check python/dist/outfall-0.3.1-py3-none-any.whl python/dist/outfall-0.3.1.tar.gz` → PASSED both.                                                                                                                                                                                                                                                            |
| Wheel contents      | PASS            | 100 files; `outfall/py.typed`, `gateway/site/{index.html,app.js,styles.css}`, `dist-info/licenses/{LICENSE,NOTICE}` present; no `tests/`, `tools/`, `__pycache__`, `.pyc`.                                                                                                                                                                                              |
| Sdist contents      | PASS            | 100 entries; includes `outfall-0.3.1/LICENSE`, `NOTICE`, dashboard assets; no `tests/`/`tools/`/`__pycache__`.                                                                                                                                                                                                                                                          |
| Clean venv — wheel  | PASS            | `uv venv /tmp/opencode/qa031/venv-wheel --python 3.12`; installed from the wheel path only; from `/tmp/opencode/qa031` ran `outfall --help` (usage printed), `outfall.__version__ == 0.3.1`, metadata `Version: 0.3.1`, `License-Expression: Apache-2.0`, `License-File: ['LICENSE','NOTICE']`, dashboard assets + `py.typed` readable.                                 |
| Clean venv — sdist  | PASS            | Same in `/tmp/opencode/qa031/venv-sdist`: `outfall --help` OK, version `0.3.1`, metadata `Apache-2.0`, dashboard assets present.                                                                                                                                                                                                                                        |
| License files       | PASS            | `cmp python/LICENSE LICENSE` and `cmp python/NOTICE NOTICE` both identical; `NOTICE` = "Outfall / Copyright 2026 Outfall contributors".                                                                                                                                                                                                                                 |
| Version consistency | PASS            | `python/pyproject.toml` = `0.3.1`; `src/outfall/__init__.py` fallback = `0.3.1`; `dashboard index.html` = `v0.3.1`; `python/uv.lock` outfall = `0.3.1`; wheel METADATA contains only 0.3.1 version references.                                                                                                                                                          |
| Release workflow    | PASS (reviewed) | `.github/workflows/release.yml`: tag `v*` → tag value must equal `pyproject` version; `uv build`; `twine check`; wheel/sdist required-file checks; clean isolated wheel/sdist smoke; publish job `environment: pypi`, `permissions: id-token: write, contents: read`, `uv publish --trusted-publishing always`. `git tag --list v0.3.1` is empty (expected before tag). |
| PyPI state          | PASS (expected) | `https://pypi.org/pypi/outfall/json`: releases only `0.3.0`; both files `yanked: true` (reason `wrong`); no `0.3.1` yet.                                                                                                                                                                                                                                                |
| Repo state          | NOTE            | `gh repo view`: `6yte96/outfall`, `visibility: PRIVATE`, `isPrivate: true` (founder visibility flip pending). `outfall-site` is a separate repo, not in this tree (founder action, not verified here).                                                                                                                                                                  |

## 0.3.1 code fixes verified

### Forced-local `DELEGATE` path — PASS

- `core/router.py`: `worker_only` is set from `target.mode == "worker-only"`;
  `default_worker_prompt(..., local_only=True)` omits delegation; the forced
  local branch in `_run_worker` emits `crossing_skipped` + one nudge, retries
  once, then returns `LOCAL_ONLY_FALLBACK` + `fallback`; the outer
  `_chat_messages` no-worker-answer branch returns `LOCAL_ONLY_FALLBACK` +
  `fallback` (never the old 500 error). Private branch is checked before
  forced-local, so private + local takes the private path.
- Existing tests re-run: `tests/demo_tooling_test.py`, `tests/gateway_test.py`,
  `tests/router_test.py` → 56 passed. The old test that asserted HTTP 500 was
  replaced with a 200+nudge test (nudge text contains `local-only`, 2 local
  turns, 0 remote calls); two new tests cover streaming dead-end 200 and
  still-delegating 200; `router_test.py` pins the local-only prompt.
- The streamed error-frame test now uses `_BrokenLocal` (raises
  `RuntimeError("worker socket closed")`) and asserts the error frame carries
  `socket closed` while assistant content does not; it exercises a real raised
  worker error, not the forced-local dead end; it passes.
- **Independent probe** (not in repo): resolved `model: "local"` and worker id
  `fake-1.5b` both → `resolve_model.kind == "worker"`,
  `target.mode == "worker-only"`; two `DELEGATE` replies → HTTP/router 200
  fallback text, `turns == 2`, **0 remote calls**, **0 crossing/audit files**
  (only `decisions.jsonl`); private + local → private fallback text,
  `private == True`, 0 remote calls, 0 crossing/audit files. Does not validate
  the separate `ASK`-triggered findings above.

### Demo tooling — PASS

- `tests/demo_tooling_test.py` re-run within the 56-test subset: all pass.
  Manual `FAILED_PLAN` probe: `extract_files` returns exactly
  `["greeting.py", "test_greeting.py"]`, the bash command and expected-output
  blocks are skipped; `verify_workspace` on a workspace with a helper-only
  `test_greeting.py` (no test function/assert) returns `False` with "no test
  functions or module-level asserts"; a real pytest workspace passes.
- `bash -n python/tools/pi_demo.sh` → OK. `pi_demo.sh` now calls
  `agent_loop.verify_workspace` via an inline Python loader.
- `docs/DEMO.md` troubleshooting row and `docs/HARNESS-INTEGRATION.md` `local`
  row match the new behavior (except the broader local-crossing promise broken
  by the P1 above).

## Qwen4 measured-worker evidence — read raw files, verified against repo copies

Files read:
`/tmp/opencode/qwen4-eval/{evidence.md,scorecard-baseline.json,scorecard-required.json,SCORECARD-baseline.md,SCORECARD-required.md}`,
`/tmp/opencode/qwen4-recheck/recheck-evidence.md`, repo copies under
`packaging/` and `product/handoffs/`, plus `ADR-002`. `sha256sum`: `/tmp`
scorecard-baseline.json ==
`packaging/scorecard-2026-12-16-qwen4-35b-a3b-vllm-h100.json` (`1b89478a…`),
required JSON equal (`4268722b…`); MD copies diff clean. Repo evaluation handoff
differs from `/tmp/opencode/qwen4-eval/evidence.md` only by the added 8-line
follow-up block; recheck handoff is byte-identical to
`/tmp/opencode/qwen4-recheck/recheck-evidence.md`.

| Claim                                         | Result                                    | Evidence                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| --------------------------------------------- | ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Runtime labels                                | PASS                                      | JSON runtime and MD line: `gpu=H100 vllm=0.1.dev26393+gf247de72b revision=96ea0a8503cae69ab63ba4710bce595e50d2998e max_model_len=262144 kv_dtype=nvfp4 parser=qwen4`; model `qwen4-35b-a3b`.                                                                                                                                                                                                                                                                                                                                      |
| Full run n=96 / six-only n=72                 | PASS                                      | JSON `arms.bar.n=96`, `arms.six_only.n=72`.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| `six_tool_call%` ≥80                          | PASS                                      | 87.5, n=32 (28/32; per-seed 7/8 at 4/4, one seed 0/4).                                                                                                                                                                                                                                                                                                                                                                                                                                                                            |
| Baseline vs `--required` identical            | PASS                                      | All bar/six-only rates identical; only `required` flag and timing differ.                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Other rates                                   | PASS                                      | `tool_call%` 63.6 (44) / 62.5 (32); `tool_result%` 66.7 (24) / 60.0 (20); `no_tool_needed%` 100 (24 or 20); `tool_absent%` 100 (4); `structured_call%` 100 (44/32); `exact_call%` 63.6 (44) / 62.5 (32); `overall%` 75.0 (96) / 72.2 (72); `held_out_overall%` 100 (32/24). 155.3 tok/s baseline (54.636 s), 151.9 tok/s required (55.845 s).                                                                                                                                                                                     |
| No row errors/timeouts; no API key in outputs | PASS (evidence-level)                     | Evidence states both arms exited 0 with no row errors/timeouts; JSON carries no error rows. Targeted secret scan of evidence/scorecards/handoffs/release docs/runbook/README/STATUS/DEMO/HARNESS/ADR-002 and changed repo files found no `wk-…`/`ws-…`/`sk-…` real token values or Bearer tokens; only the redacted marker `wk-<redacted-token-id>` and pre-existing test/placeholder keys (`sk-x`, `sk-placeholder…`, `sk-or-v1-REPLACE_ME`). Raw per-row scores were not retained in `/tmp` beyond the JSON/MD summaries.       |
| 256k proof                                    | PASS (evidence-level)                     | Evidence: HTTP 200, `prompt_tokens = 258,793` (≥ 256,000), `completion_tokens = 13`, 8.95 s, needle `ORANGE-7-DELTA-9421` found, no OOM/503; served `max_model_len = 262144`. No live GPU rerun by QA (apps stopped); raw token calibration logs were cleaned.                                                                                                                                                                                                                                                                    |
| Hybrid E2E 1–8, only initial failure turn 4   | PASS (evidence-level)                     | Evidence table: turns 1/2/3/5/6/7/8 passed; turn 4 `model:"local"` 500 `Worker could not answer directly.`, 0 crossings/audit; turn 5 private+guide stream 400 before SSE, 0 requests/decisions; turn 6 private+local 200; turn 7 no-provider 200; turn 8 mid-turn worker stop clean SSE error `Worker error: ReadError`, `[DONE]`, gateway alive, `/api/status` 200.                                                                                                                                                             |
| Dossier delegate                              | PASS (evidence-level)                     | 200, 128.53 s, remote `subq/subq-savant-1.4`, `crossed=true`, 3445 chars, `**Worker's read**` present, +2 ledger rows (prepared+result, ok true), audit +1; payload was sanitized brief, not full dossier.                                                                                                                                                                                                                                                                                                                        |
| Pi demo                                       | PASS (evidence-level)                     | `pi_demo.sh` exit 0, plan 236 chars, files `greeting.py` (46 chars) + `test_greeting.py` (88 chars), phase 2 and verification `1 passed in 0.00s`, `VERIFICATION: PASS`; independent `pytest -q` in workspace `1 passed`; both files exist; no crossings added.                                                                                                                                                                                                                                                                   |
| Crossings CLI vs `/api/crossings`             | PASS (evidence-level)                     | Both summaries identical: 6 records, 3 prepared, 3 results, 3 crossings, 0 failed, payloadChars 4049, taskChars 3321; taskId/order/kind/ok/provider/model/chars matched; 3 successful pairs (2 delegation, 1 ask), no private-request rows in that run.                                                                                                                                                                                                                                                                           |
| Forced-local live recheck                     | PASS (evidence-level)                     | Wheel sha `0542c3c2…` (matches our artifact); clean Python 3.12 venv; version 0.3.1/Apache-2.0; gateway with `qwen4-35b-a3b` + dummy provider: non-stream, streaming, private, and `Say OK` all HTTP 200, route `worker`, `crossed=false`; `crossing.jsonl` 0 lines, `audit.jsonl` 0 lines, `/api/crossings` all zeros, `requests.jsonl` 8 rows (4 worker + 4 request, provider null), 4 decisions, zero remote rows; no error JSON/frame.                                                                                        |
| Cleanup claims                                | PASS (read-only Modal commands run by QA) | `modal profile current` = `enigma-deb392`; `modal app list` shows all `outfall-worker` apps `stopped` with 0 tasks (including final `ap-u7IFKtEX…`, `ap-NGjFsxDw…`, `ap-5Q72PHAe…`, `ap-E0z5JBb…`, `ap-CuLQfxPY…`, earlier `ap-JuMu8M7…`); `modal container list` has 0 active containers; `modal workspace proxy-tokens list` is empty; `modal volume list` shows retained `outfall-qwen4-hf` and `outfall-qwen4-vllm` only. Billing totals (`$5.72`, billed `$0.00`) were not re-queried (out of allowed read-only list scope). |
| Secrets / untracked notes                     | PASS with note                            | No real secrets found in evidence or changed repo files (scan above). Untracked internal notes `llm-fundamentals-guide.md`, `llm-fundamentals-guide.pdf`, `docs/team/research/*` are not staged; `.env.local` is gitignored. Required new release files (`python/tests/demo_tooling_test.py`, ADR-002, release notes, scorecards, handoffs, `docs/team/releases/0.3.1.md`) are also untracked and must be staged by the lead; no changes are staged yet.                                                                          |

## Docs / claims vs evidence (other 0.3.1 claims)

| Claim                                                                                          | Result                | Notes                                                                                                                                                                                                |
| ---------------------------------------------------------------------------------------------- | --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 87.5 %, n=32, full n=96, 155.3/151.9 tok/s, baseline = required                                | PASS                  | `README.md`, `docs/STATUS.md`, `ADR-002`, `contracts.md`, `test-plan.md`, release notes, runbook all carry the measured numbers; README gives n=32 and links STATUS (which carries full bar n=96).   |
| 258,793 prompt tokens, 8.95 s, Qwen4/H100/vLLM pin                                             | PASS                  | Consistent across STATUS, ADR-002, contracts, runbook, release notes, handoff.                                                                                                                       |
| Apache-2.0, version 0.3.1                                                                      | PASS                  | Metadata/README/LICENSE/NOTICE/dashboard/lock match the wheel; 0.3.0 remains MIT/yanked; no stale 0.3.0 title in wheel metadata.                                                                     |
| No 24 GB Qwen4 claim; rented/controlled host wording; no tuned adapter; no price/savings claim | PASS                  | STATUS/ADR-002/contracts/release notes/runbook say H100/H200 80 GB, "a host you control" not laptop, stock Qwen4, kept-fraction not savings; no 24 GB Qwen4 assertion found.                         |
| `model: "local"` never leaves the machine; private no teacher/provider; auto-ask wording       | **FAIL (docs claim)** | Contradicted by the P0/P1 repro above; README also says prose unprompted ASK is not shipped while code/tests/WORKER-MODES/repro show it is. See P2.                                                  |
| Scorecard title / test-plan E2E wording                                                        | Minor                 | `score_worker.py:171` emits "Worker scorecard 0.3.0" into the 2026-12-16 0.3.1 evidence MDs; test-plan §5's 8-turn wording blends the initial run (turn 4 failed) with the separate recheck. See P3. |

## Attack matrix

| Area        | Result                                                                                                                                                                                                    |
| ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Core flow   | PASS for forced-local `DELEGATE` (200 fallback, one nudge, no crossing/call); FAIL for `ASK` paths (P0/P1).                                                                                               |
| Auth        | PASS — no auth surface changed; release workflow uses trusted publishing with OIDC/environment `pypi`, `contents: read`; no token in repo/evidence (redacted marker only).                                |
| Input       | PASS — demo tooling extraction handles Markdown headings, JSON `files`, unlabelled fence returns `None`, shell blocks skipped, missing/wrong test fails verification; forced-local prompt/getters tested. |
| Data        | N/A (no migration or persisted schema change); crossing ledger schema unchanged; untracked/working-tree state noted for lead staging.                                                                     |
| Concurrency | N/A for this candidate's changed code; single-process file state unchanged.                                                                                                                               |
| Network     | PASS (hermetic suite; respx/no network) — Modal read-only checks confirm no active apps/containers; 0 proxy tokens remain.                                                                                |
| Device      | N/A (server/CLI/library; dashboard static asset version updated; no new UI code).                                                                                                                         |
| Security    | PASS on build/release/secrets; FAIL on privacy boundary (P0/P1).                                                                                                                                          |
| Privacy     | **FAIL** — private prose `ASK` reaches sanitizer/teacher/provider and writes crossing/audit; local-only `ASK`/tool auto-ask crosses; `crossed=false` false negative.                                      |
| Performance | PASS/N/A — no hot-path change in 0.3.1; measured worker evidence: 155.3 tok/s baseline, 8.95 s 256k needle.                                                                                               |
| Release     | **NO-SHIP** — local gates/artifacts/hashes/venv/metadata all pass, but open P0/P1 block tagging; wheel hashes will change after the fix; 0.3.1 not published, so rollback = do not tag/publish.           |

## Rollback

The candidate is uncommitted working-tree state on `release/0.3.0`; no `v0.3.1`
tag exists and PyPI has no `0.3.1` (only yanked `0.3.0`). Rollback is simply not
tagging/publishing `v0.3.1` and continuing from HEAD `c476e0f` (discard/rework
the dirty tree) — no database/data migration or published artifact to recall.
After the P0/P1 fixes, rebuild the wheel/sdist (new hashes), re-run the full
suite/lint/mypy and clean-venv checks, add the regression tests, and have QA
re-verify before tagging.

## Unverified / limitations

- No live Modal GPU rerun by QA: apps are stopped and evidence files were read
  instead; 256k, E2E, dossier, Pi and recheck results are verified at the
  evidence-file + repo-copy level, not re-executed on the H100.
- Raw per-row scorecard data and raw 256k/E2E HTTP logs were not retained in
  `/tmp/opencode/qwen4-eval/` beyond the summaries/JSON scorecards; row-error
  absence is evidence-reported.
- Modal billing summary (`$5.72`, billed `$0.00`) not re-queried; cleanup was
  verified with the four allowed read-only list commands.
- `outfall-site` is a separate repository; site copy/index/hosted checks are
  founder-owned and not verifiable in this checkout. Repo visibility is
  confirmed `PRIVATE` via `gh`; the visibility flip remains founder-owned.
- PyPI `outfall 0.3.1` is absent as expected; post-publish clean install from
  PyPI is a lead action.
- `docs/team/state.md` (lead-owned; updated concurrently during this review)
  currently lists `ship` as `approved` dated 2026-12-09 with evidence citing a
  2026-12-16 QA verdict and says `deploy` is pending; that is premature against
  this **NO-SHIP** verdict and must be corrected by the lead at phase close (not
  a product defect, but do not treat the ship gate as approved).

## Verdict

**VERDICT: NO-SHIP**

- **Blockers:** P0 private prose `ASK` crosses to teacher/provider and writes
  crossing/audit rows; P1 `model: "local"` prose `ASK` and tool-turn `autoAsk`
  cross to teacher and write crossing rows. Both need fixes plus regression
  tests (none exist); rebuild/re-verify artifacts after the fix.
- **Accepted risks:** none for the blockers; non-blocking P2/P3 above.
- **Unverified:** live H100 re-run, raw row-level logs, billing re-query,
  `outfall-site` and post-publish PyPI install.
- **Next action:** Builder fixes `_auto_ask`/`_run_worker` and `_relay_guide`
  guards; QA re-runs the suite, adds/reviews regression tests, rebuilds and
  re-checks the wheel/sdist (new hashes), updates docs/claims and `state.md`;
  only then lead tags `v0.3.1` and publishes via trusted publishing.

------------------------------------------------------------------------

# Earlier QA reports (historical — preserved below)

> The 2026-12-09 0.3.0 code-shot report and the 2026-12-14 consult follow-up
> below are retained as history; they are superseded by the 2026-12-16 0.3.1
> verdict above.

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
