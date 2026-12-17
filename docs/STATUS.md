# Outfall status

**2026-12-16.** The state of the product, what is verified, the two numbers that
decide the next step, and what to do in order. The live team state is
[`team/state.md`](team/state.md); this page is the product/engineering summary.
History is in [`history/`](history/README.md) and is not maintained.

## What it is

A local-first AI agent with a frontier boundary. A small **worker** model answers
every request first and only work it cannot do is escalated to a frontier model,
through a deterministic privacy gate that generalises machine context, redacts
credentials, rescans and blocks. Every crossing is written to a ledger **before**
the provider is called.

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
a normal completion plus a `fallback` event, never a 500. `model: "local"` is the
same promise with providers configured: one local-only nudge, then a normal 200
completion + `fallback`, zero crossings.

**The harness owns the loop.** The router executes nothing. A request carrying
`tools` is a local relay turn: definitions are compacted for the worker's window,
`tool_calls` come back verbatim; the harness conversation never crosses, though a
stuck worker may borrow a plan with its own brief (remote tool relay is retired; a
remote tools target is a 400). All three wire surfaces relay — OpenAI Chat,
OpenAI Responses (stateless) and Anthropic Messages. The harness's system prompt
is kept as a bounded caller-context excerpt, and the worker also gets a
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
| suite | **1,136 passing**, hermetic: no network, no daemon, no GitHub | `uv run pytest` |
| lint / types | `ruff` clean, `mypy --strict` clean, 91 source files | `ruff check src tests tools`, `mypy src` |
| cloud worker (0.3.1) | Qwen4-35B-A3B-FP8 on 1× H100, vLLM `0.1.dev26393+gf247de72b`: `six_tool_call%` **87.5** (n=32; bar n=96), `structured_call%` 100, `no_tool_needed%` 100, `tool_absent%` 100, `overall%` 75.0; 155.3 tok/s baseline | `packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100.md` + `-required` |
| 256k proof | **258,793 prompt tokens**, 13 completion tokens, **8.95 s**, needle found; served window 262,144 | `product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md` |
| hybrid E2E | local, delegate, guide, private 400, local-only 200 fallback (live-rechecked non-stream/stream/private: 200, zero crossings, zero remote calls), no-remote completion, mid-turn worker stop; crossings CLI = `/api/crossings`; Pi plan/implement 1 passed; dossier delegate 200 with `**Worker's read**` | `product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md`, `product/handoffs/2026-12-16-qwen4-recheck-evidence.md` |
| permission boundary | the worker's brief is what crosses; empty, whole-task and >4,000-char handovers are refused; a brief pointing at uncarried material is repaired or refused | `handover_test.py`, `brief_test.py` |
| crossing record | prepared line with the exact sanitized payload before every call; an unwritable ledger blocks the crossing | `crossing_test.py` |
| private tasks | header, body marker or `privacy.defaultPrivate`: no sanitizer, no teacher, no provider, even when the worker emits `DELEGATE` or `ASK` or fails | `handover_test.py`, `ask_test.py`, `consult_tool_test.py`, `harness_surface_test.py` |
| local is local | `model: "local"` never borrows a plan on a tool turn and never uses a teacher on prose `ASK`/failed-tool auto-ask/consult; prose `DELEGATE` gets one nudge then a normal 200 completion, never a crossing or a 500 | `tool_plan_test.py`, `gateway_test.py`, `router_test.py`, `ask_test.py` |
| demo tooling | Markdown file headings / JSON plans extract to the right files; the verifier only passes after a real test/assert executes | `demo_tooling_test.py` |
| real demo run | Colab T4 + Ollama `qwen3.5:4b`: **79.16 %** of a 3,085-char task stayed local (643 chars crossed); native tool call relayed | [`DEMO.md`](DEMO.md) |
| privacy gate | generalise → redact → rescan → block; corpus: **0/23 leaks**, **0/25 over-redactions**, 0/4 tool-schema leaks, schema byte-identical | `privacy_corpus_test.py` |
| worker identity | a local worker is never an Ollama cloud tag: `:cloud` / `-cloud` and a reported `remote_host` are refused in both detection paths; an explicitly configured one is kept **with a warning** that prompts leave the machine | `up_test.py` |
| accelerator gate | an accelerated build must show its device (`--list-devices`) or acquisition refuses; the CUDA companion is folded beside the backend; accepted `CUDA0: Tesla T4` on a real T4 | `llama_acquire_test.py`, [`DEMO.md`](DEMO.md) |
| harness seam | OpenAI Chat, OpenAI Responses (stateless) and Anthropic relay (`tools` / `tool_use` / `tool_result` / `function_call` / Codex custom tools); `tool_choice` and `parallel_tool_calls` enforced; unsupported fields 400 rather than being dropped | `harness_surface_test.py`, `responses_test.py` |
| worker context | deterministic current-state block, group-aware history compaction, bounded tool results and schema compaction/narrowing; the live request is never truncated | `context_pack_test.py`, `tool_surface_test.py` |
| tool-turn delegation | a stuck worker writes one brief; the router borrows a remote plan, injects it locally and retries; the harness sees one normal tool call. Private/no-remote/`model: local` never cross | `tool_plan_decision_test.py`, `tool_plan_test.py` |
| worker protocol | rendered prompt bytes and parsed reply pinned exactly | `worker_protocol_test.py` |
| dashboard | control plane endpoints; keys masked; dangerous deletes behind `x-confirm-danger`; usage CLI and HTTP share one parser | `dashboard_test.py` |
| usage | request rows and call rows in one JSONL; `outfall usage` and `/api/usage` return the same numbers; `POST /api/usage/reset` archives and zeroes | `request_events_test.py` |
| training tooling | dataset builder, validator, evaluator, GGUF export, hermetic Kaggle kernel | `rewrite_dataset_test.py` |
| docs | every current page indexed and link-checked, every archived page indexed, every repo path a current page names exists | `docs_test.py` |

## The two numbers

**Worker: `six_tool_call%` = 87.5** on the measured cloud worker —
`Qwen4-35B-A3B-FP8` on one H100 80 GB with vLLM
(`0.1.dev26393+gf247de72b`, `qwen4` parser, `nvfp4` KV, 262,144 served context;
n=32 six-tool calls, full bar n=96). The bar is **≥ 80 %**; `no_tool_needed%` 100,
`tool_absent%` 100, `structured_call%` 100, `overall%` 75.0, `held_out_overall%`
100. Baseline and `--required` arms were identical. The phi4-mini 37.5 % demo
stays the historical baseline; laptop workers remain model-dependent.

**Gate: 0 leaks and 0 over-redactions** on the privacy corpus, both asserted at
zero. A pattern change that hides more context fails the suite; so does one that
starts mangling prose.

## Current work: 0.3.1 — Apache-2.0 engine + measured worker

- **License:** engine relicensed **Apache-2.0** (`LICENSE` + `NOTICE`, metadata
  `license = "Apache-2.0"`, `license-files`); `0.3.0` stays MIT and is yanked on
  PyPI. Version bumped to **0.3.1** (pyproject, `__init__`, lock, dashboard).
- **Measured worker:** Qwen4-35B-A3B-FP8 on one H100 with the Qwen4 vLLM image;
  Modal Server + Proxy Token auth, per the
  [runbook](team/operations/runbooks/worker-host.md) and
  [ADR-002](team/architecture/ADR-002-qwen4-worker.md). Scorecard baseline and
  `--required` (full 96 rows), 256k proof (258,793 prompt tokens), hybrid E2E,
  dossier delegate, and Pi plan/implement all recorded.
- **Engine placement:** vLLM is the server / cloud GPU engine (managed rank 1,
  `provider: "openai"`); llama.cpp is the laptop / local engine (rank 2,
  `provider: "completions"`); Ollama stays `outfall init`'s zero-install host.
  Worker probes carry `local.apiKey` for authenticated vLLM/Modal hosts.
- **Fixes in 0.3.1:** forced-local `model: "local"` prose dead ends return a
  normal 200 fallback instead of a 500; `pi_demo.sh` / `agent_loop.py` extract
  plain Markdown file headings and JSON plans and only pass verification after a
  real test or assert executes.
- **Build:** `outfall-0.3.1-py3-none-any.whl` and `outfall-0.3.1.tar.gz` pass
  `twine check`; clean-venv wheel + sdist smoke pass; metadata `Apache-2.0`,
  version `0.3.1`; 1,136 tests, ruff/mypy clean. Built artifacts live in the
  gitignored dist directory under python; PyPI is the distribution channel.
- **Release status:** **0.3.1 released 2026-12-17 via GitHub release `v0.3.1`**
  with the verified wheel + sdist assets (hashes match the tag workflow; clean
  install tested); QA **SHIP** (`docs/team/test-report.md`). The PyPI channel
  is still pending: Actions run `49868810277` verify green, publish failed 403
  twice (`The given token isn't allowed to upload to project 'outfall'`); PyPI
  still has only yanked `0.3.0`. Founder restores trusted publisher/token and
  re-runs `gh run rerun 49868810277 --failed`; see
  `product/handoffs/2026-12-16-0.3.1-publish-blocked-pypi.md`. The site
  (`outfall-site`) swap and repository visibility remain founder-owned actions.

## Next, in order

1. **Founder: restore the PyPI trusted publisher** for owner `6yte96`, repo
   `outfall`, workflow `release.yml`, environment `pypi` (or supply a token)
   and re-run `gh run rerun 49868810277 --failed`; verify PyPI shows `0.3.1`
   Apache-2.0 and clean `pip install outfall==0.3.1` + `outfall --help`.
   GitHub release `v0.3.1` assets install 0.3.1 now once the repo is public.
2. **Site swap** in the separate `outfall-site` repo (waitlist → demo/install
   copy, limits block with 87.5 % + runtime, GitHub release/PyPI install);
   stage first, flip when public.
3. **Repo visibility / history boundary** — founder review of internal
   `product/` and `docs/team/` material and untracked notes before making the
   GitHub repo public.
4. **0.4.0 is started:** slice A = base URL onboarding + harness conformance
   (ADR-004; Pi optional); slice B = Knowledge Box/Quick learning (ADR-003);
   0.5.0 adapters.
5. **0.4.0 slice A (now)** — base URL onboarding + harness conformance/recipes
   (ADR-004; Pi optional, not required). **Slice B** — general **Knowledge Box +
   own learning wheel** (ADR-003; 0.4.0 Quick, 0.5.0 eval-gated adapters);
   packaged Pi client, context export, fine-tuned worker, MCP follow; none are
   in 0.3.1.

## Known gaps

- No tuned adapter; the shipped worker quality is the stock Qwen4 model measured
  above, and laptop workers depend on the local model chosen.
- Qwen4-35B-FP8 needs an 80 GB H100/H200; there is no 24 GB Qwen4 claim. Small
  laptops use the llama.cpp GGUF path.
- Guide/consult is invoked by the user/harness; bounded auto-ask exists for a
  worker `ASK` on a prose turn and `teacher.autoAsk` on a failed tool result
  (off by default), never for private or `model: "local"` turns.
- Single operator, one process; file-based state, no multi-user/SSO/hosted
  service.
- Vision/file inputs are refused; the worker is text-only. MCP is planned, not
  built.
- The worker host is a trust boundary: a rented Modal host is "a host you
  control", not a laptop.
- Retained Modal volumes `outfall-qwen4-hf` and `outfall-qwen4-vllm` hold public
  weights/caches only; delete them when no re-run is planned.
- `0.3.0` on PyPI is yanked; `0.3.1` is released via GitHub release assets but
  not on PyPI until the founder restores the trusted publisher / token and the
  publish job runs green. Current PyPI installs of `outfall` still resolve to
  no non-yanked release; use the GitHub release wheel/sdist asset meanwhile.
- The site still shows the pre-release waitlist until the site swap lands.

## Commands

```bash
cd python
uv run pytest -q                 # 1,136 passed
uv run ruff check src tests tools
uv run mypy src                  # strict (90 files)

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
