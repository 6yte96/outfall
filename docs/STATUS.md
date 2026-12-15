# Outfall status

**2026-12-07.** The state of the product, what is verified, the two numbers that
decide the next step, and what to do in order. The live team state is
[`team/state.md`](team/state.md); this page is the product/engineering summary.
History is in [`history/`](history/README.md) and is not maintained.

## What it is

A local-first AI agent with a frontier boundary. A small **worker** model answers every request first and
only work it cannot do is escalated to a frontier model, through a deterministic
privacy gate that generalises machine context, redacts credentials, rescans and
blocks. Every crossing is written to a ledger **before** the provider is called.

**The invariant: the worker authors everything that leaves.** The worker writes
the brief that crosses; the gate is the floor, not the worker's good behaviour.
A private task never reaches the sanitizer or a provider at all.

**Two modes** ([`WORKER-MODES.md`](WORKER-MODES.md)):

| mode | who answers | when |
|---|---|---|
| Guide | the worker | the request is answerable locally, the common case |
| Delegated | a frontier model | the worker emits `DELEGATE <brief>` and the gate lets a redacted brief through |

With `providers: []` delegation does not exist: the worker prompt drops the
DELEGATE paragraph, a DELEGATE line gets one corrective turn, and dead ends return
a normal completion plus a `fallback` event, never a 500.

**The harness owns the loop.** The router executes nothing. A request carrying
`tools` is a local relay turn: definitions are compacted for the worker's window,
`tool_calls` come back verbatim; the harness conversation never crosses, though a
stuck worker may borrow a plan with its own brief (remote tool relay is retired; a
remote tools target is a 400). All three wire surfaces
relay — OpenAI Chat `tools`, OpenAI Responses `function_call` / Codex custom
tools, and Anthropic `tool_use` / `tool_result`. The harness's system prompt is
kept as a bounded caller-context excerpt, and the worker also gets a
deterministic current-state block (goal, progress, last result, working
directory). Large turns are compacted before they are refused.

**Delegation, end to end:** worker turn → handover guard (`core/handover.py`,
`core/brief.py`) → privacy gate → prepared crossing record → provider chain →
answer. Optional `delegation.handback: true` gives the worker one short turn to
read the specialist's answer back, appended as `**Worker's read**`, so a delegated
turn reads as brief → remote result → what the worker understood.

## Verified

Everything below was run, not argued.

| area | state | pinned by |
|---|---|---|
| suite | **1,046 passing**, hermetic: no network, no daemon, no GitHub | `uv run pytest` |
| lint / types | `ruff` clean, `mypy --strict` clean, 87 source files | `ruff check src tests`, `mypy src` |
| permission boundary | the worker's brief is what crosses; empty, whole-task and over-4,000-char handovers are refused; a brief pointing at uncarried material is repaired or refused | `handover_test.py`, `brief_test.py` |
| crossing record | prepared line with the exact sanitized payload before every call; an unwritable ledger blocks the crossing | `crossing_test.py` |
| private tasks | header, body marker or `privacy.defaultPrivate`: no sanitizer, no teacher, no provider, even when the worker fails | `handover_test.py`, `harness_surface_test.py` |
| real delegated run | **90.56 %** of a 4,574-char task stayed local (432 chars crossed); worker-only and private runs crossed nothing | [`DEMO.md`](DEMO.md) |
| real demo run | Colab T4 + Ollama `qwen3.5:4b`: **79.16 %** of a 3,085-char task stayed local (643 chars crossed); native tool call relayed | [`DEMO.md`](DEMO.md) |
| privacy gate | generalise → redact → rescan → block; corpus: **0/23 leaks**, **0/25 over-redactions**, 0/4 tool-schema leaks, schema byte-identical | `privacy_corpus_test.py` |
| gate coverage | Stripe, Slack, Google, Hugging Face and npm tokens, and the `DB_PASSWORD=` shape (a prefix no longer hides the key name), are each a corpus case | `privacy_corpus_test.py`, `privacy_test.py` |
| worker identity | a local worker is never an Ollama cloud tag: `:cloud` / `-cloud` and a reported `remote_host` are refused in both detection paths; an explicitly configured one is kept **with a warning** that prompts leave the machine | `up_test.py` |
| local is local | `model: "local"` never borrows a plan on a tool turn, even when the worker emits `DELEGATE`; `model: "router"` still does, once | `tool_plan_test.py` |
| accelerator gate | an accelerated build must show its device (`--list-devices`) or acquisition refuses; the CUDA companion is folded beside the backend; accepted `CUDA0: Tesla T4` on a real T4 | `llama_acquire_test.py`, [`DEMO.md`](DEMO.md) |
| harness seam | OpenAI Chat, OpenAI Responses (stateless) and Anthropic tool relay (`tools` / `tool_use` / `tool_result` / `function_call` / Codex custom tools); `tool_choice` and `parallel_tool_calls` enforced; unsupported fields 400 rather than being dropped | `harness_surface_test.py`, `responses_test.py` |
| worker context | deterministic current-state block, group-aware history compaction, bounded tool results and schema compaction/narrowing; the live request is never truncated | `context_pack_test.py`, `tool_surface_test.py` |
| tool-turn delegation | a stuck worker writes one brief; the router borrows a remote plan, injects it locally and retries; the harness sees one normal tool call. Private/no-remote give a nudge, never a crossing | `tool_plan_decision_test.py`, `tool_plan_test.py` |
| worker protocol | rendered prompt bytes and parsed reply pinned exactly | `worker_protocol_test.py` |
| dashboard | control plane endpoints; keys masked; dangerous deletes behind `x-confirm-danger`; usage CLI and HTTP share one parser | `dashboard_test.py` |
| usage | request rows and call rows in one JSONL; `outfall usage` and `/api/usage` return the same numbers; `POST /api/usage/reset` archives and zeroes | `request_events_test.py` |
| training tooling | dataset builder, validator, evaluator, GGUF export, hermetic Kaggle kernel | `rewrite_dataset_test.py` |
| docs | every current page indexed and link-checked, every archived page indexed, every repo path a current page names exists | `docs_test.py` |

## The two numbers

**Worker: `six_tool_call%` = 37.5** on the demo worker — stock phi4-mini
(llama.cpp, 16 GB, 30 rows). The beta re-measures on the proper worker
(Qwen3-Coder-30B-A3B on vLLM); the bar stays **> 80 %** on the same rows, with
`tool_result%`, `no_tool_needed%` and `tool_absent%` unregressed. The demo
number stays published until the proper run replaces it
(`product/handoffs/2026-12-08-proper-worker-scorecard.md`).

**Gate: 0 leaks and 0 over-redactions** on the privacy corpus, both asserted at
zero. A pattern change that hides more context fails the suite; so does one that
starts mangling prose.

## Current work: 0.3.0 — the Hybrid Beta, wheel-first

The release is the **installable hybrid**: the boundary, a real worker on vLLM
(Qwen3-Coder-30B-A3B), and consult/delegate on one base URL. The worker
fine-tune is a separate bet; the stock proper worker's measured score gates
0.3.0's quality claim. The lead's direction is in `docs/team/state.md`; the
release lock is `product/releases/2026-12-08-0.3.0-lock.md` and the worker
scorecard is `product/handoffs/2026-12-08-proper-worker-scorecard.md`.

Shipped into the release branch:

- version `0.3.0` and the 3.14 classifier; `uv.lock`, package `__init__`,
  dashboard version, packaging examples;
- PR #2 merged (`ac57443`), PR #3 (`6b6250d`), PR #4 (`e610a30`); `master` green;
- the wheel was built and clean-installed: 95 files, `outfall --help`,
  `outfall.__version__ == 0.3.0`;
- the installed-wheel demo: dashboard 200 (40,956 bytes), the handover guard
  refused a whole-task brief, the crossing ledger wrote prepared + result rows,
  and the audit row was written.

Still before the tag:

1. **The proper worker scorecard** — vLLM + Qwen3-Coder-30B-A3B; six-tool
   ≥ 80 %, other rates unregressed, ≥ 20× tok/s; runtime named.
2. **The hybrid E2E** — `model: guide` + delegate on one harness, with the
   ledger; `product/plans/2026-12-08-hybrid-beta-contract.md`.
3. **PyPI pending publisher** — the lead owns the account; runbook in
   `product/handoffs/2026-12-06-pypi-publisher-runbook.md`.
4. **Clean-machine QA acceptance** on the wheel — `docs/USER-JOURNEY.md` §6
   #1–#5.
5. **The site swap** — `outfall-site` moves from the waitlist to the install
   action; `product/handoffs/2026-12-06-0.3.0-wheel-first-handoff.md`.
6. **The release call and `v0.3.0` tag** — only after the verdict and the
   publisher exist.

## Repo state

- Branch **`release/0.3.0`**; `master` is green.
- **1,046 tests**, `ruff` clean, `mypy --strict` clean.
- CI runs in `python/`: 3.12/3.13/3.14 + build green on PRs #3/#4.
  `.github/workflows/release.yml` builds and verifies the wheel on a `v*` tag,
  and refuses a tag that disagrees with `pyproject.toml`.
- The Kaggle snapshot is `git ls-files`; the fine-tune is off the release path.
- State is single-process files (quota, audit, request log, decision log,
  crossings). Fine for one gateway.
- Wheel proof is in `product/releases/0.3.0.md` and `docs/team/state.md`; the
  Python suite is the same hermetic 1,046-test suite.

## Next, in order

1. **PyPI pending publisher** — the lead adds it; the runbook is
   `product/handoffs/2026-12-06-pypi-publisher-runbook.md`.
2. **Clean-machine QA verdict** — run `docs/USER-JOURNEY.md` §6 #1–#5 on the
   `0.3.0` wheel; the verdict names the command and its output.
3. **Site swap** — `outfall-site` moves from the waitlist to the install action,
   then removes the invite-only copy.
4. **Tag and publish** — `v0.3.0` only after the verdict and publisher exist;
   then the 7-day review.
5. **The worker fine-tune** — a separate bet. There is no tuned adapter; the
   beta runs the stock proper worker and must clear the scorecard. The release
   does not wait for a tuned adapter.
6. **Then** M12 (agent-to-agent layer, message bus, MCP) and the prompt-side half
   of brief self-sufficiency.

Needs a human: the PyPI publisher, the clean-machine run, the site swap, and the
release call.

## Known gaps

- The 0.3.0 wheel is not published yet: the PyPI pending publisher, the
  clean-machine QA verdict, and the site swap are still open.
- The live site still asks for a waitlist and says invite-only until the T+0
  swap.
- The full `USER-JOURNEY` §6 acceptance run needs a real worker/host; the wheel
  half is green, the worker half is not run.
- No tuned adapter; the demo worker was 37.5; the beta runs the stock proper
  worker and measures it. The runtime fits the tool
  surface and supplies call/result state, but it does not make the model choose
  the right tool.
- Transparent tool-turn delegation is wired (`core/tool_plan.py`), but it needs
  the worker to emit the `DELEGATE` line. The dataset needs tool-turn delegation
  rows before the tuned worker can use it reliably.
- Vision/file inputs are refused and OpenAI-hosted tools are reported as
  ignored. The worker is text-only; an MCP client harness can execute its own
  tools and send the results back.
- The permission boundary has **one real delegated run** behind it, not a
  distribution; the kept fraction is a character ratio, not a savings claim.
- The dashboard's own CUDA acquisition path has not been observed accepting on a
  CUDA host (the gate itself has: on a T4, by hand).
- Small models cannot write a usable brief. `0.8B` echoed the placeholder, `2B`
  copied the example, `4B` wrote the task faithfully. Use 4B-class for demos.
- `nCtx` changes the worker: above 4096 llama.cpp swaps Phi's long-rope factors
  and calls come back as prose (15/15 at 4096, 0/20 at 8192).
- M12 is planned, not started.
- The phase-1 architecture is not decided: the tool-turn role, worker competence
  as a single point, the missing lessons loop, and single-tenant evidence storage
  are open questions in `docs/team/state.md`, not yet a blueprint.

## Commands

```bash
cd python
uv run pytest -q                 # 1,046 passed
uv run ruff check src tests
uv run mypy src                  # strict

uv run outfall serve --config ../outfall.config.json --port 8787 --api-key <token>
uv run outfall usage             # same numbers as the dashboard Usage tab
```

Fine-tune runbook (Kaggle must be phone-verified or the GPU is silently withheld):

```bash
kaggle/publish_dataset.sh                         # git ls-files snapshot, byte-verified
python kaggle/worker_kernel/build.py              # regenerate and push the notebook
kaggle kernels status byte96/outfall-worker-lora-fine-tune
kaggle kernels output … --file-pattern '^out/'
kaggle/publish_worker.sh <out-dir>                # public + anonymous fetch verified
```

## Docs

[`README.md`](README.md) is the index. The short reading path:
[`WORKER-MODES.md`](WORKER-MODES.md) (product),
[`ARCHITECTURE-LENS.md`](ARCHITECTURE-LENS.md) (why),
[`HARNESS-INTEGRATION.md`](HARNESS-INTEGRATION.md) (contract a harness codes
against), [`WORKER-CONTRACT.md`](WORKER-CONTRACT.md) (wire format),
[`../AGENTS.md`](../AGENTS.md) (module map and conventions).
