# Outfall status

**2026-11-28.** The state of the product, what is verified, the two numbers that
decide the next step, and what to do in order. Read this page cold; the deep
references are linked at the end. History is in [`history/`](history/README.md)
and is not maintained.

## What it is

A local-first AI router. A small **worker** model answers every request first and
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
| suite | **1014 passing**, hermetic: no network, no daemon, no GitHub | `uv run pytest` |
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

**Worker: `six_tool_call%` = 37.5** on stock phi4-mini (llama.cpp, 16 GB, 30 rows).
The bar is **> 80 %** on the same rows and host, with `tool_result%`,
`no_tool_needed%` and `tool_absent%` unregressed. Ollama scores the same model at
50.0, which is why the bar is measured on the runtime the product serves.

**Gate: 0 leaks and 0 over-redactions** on the privacy corpus, both asserted at
zero. A pattern change that hides more context fails the suite; so does one that
starts mangling prose.

## Current work: the worker fine-tune

Goal: phi4-mini should know Outfall's identity, protocol and privacy from its
weights and clear the 80 % bar on llama.cpp.

Built and tested: the dataset (464 rows, 360 train / 104 held-out, rows carry
`render_worker_prompt()` output verbatim), the protocol module shared by inference
and the dataset builder, the trainer (rendered prompt + target, `<|end|>` stop,
device-derived precision, nf4 weights on a 16 GB card), GGUF export, and a
hermetic Kaggle kernel (weights from a model mount, tools from a dataset, source
from `git ls-files`; no network needed).

The fourth and fifth runs trained (`never leaks machine 75.0 → 91.7`) and then died
in conversion; the adapter from the fifth was recovered. The sixth run carries the
tokenizer-description fix and prints the runtime's `tokenizer_class` in its first
minute. There is **no tuned adapter yet**; the worker today is stock at 37.5.

The two end stages are reproducible without a GPU: `python -m
rewrite_dataset.build 4` regenerates exactly 464 rows (360 / 104), and
`rewrite_dataset.evaluate` scores any completion host through the router's own
parser. So the bar is one command once an adapter exists; training, export and
the real score still need the 16 GB card.

Then, in order:

1. download `out/`, publish the GGUF publicly, fetch it anonymously and compare
   byte for byte (`kaggle/publish_worker.sh`);
2. boot the 16 GB codespace with the new `modelUrl` and read `servedModel` back;
3. score the same 30 rows against 37.5; pass = > 80 with the other rates intact;
4. rerun the six-tool turn through the gateway against the tuned worker.

Every trap that path has already paid for is in [`FAILURES.md`](FAILURES.md), with
the probe that now stands in front of it. Read that page before touching it.

## Repo state

- Branch **`architecture`**, ahead of `master` and pushed, not merged.
- **1014 tests**, `ruff` clean, `mypy --strict` clean.
- CI runs in `python/` (the old workflow ran at the repo root and failed before a
  test); `.github/workflows/release.yml` builds and verifies the wheel on a `v*`
  tag, and refuses a tag that disagrees with `pyproject.toml`.
- The Kaggle snapshot is `git ls-files`: commit the module you intend to train
  before starting a run.
- State is single-process files (quota, audit, request log, decision log,
  crossings). Fine for one gateway.

## Next, in order

1. **Open a PR for `architecture`** (pushed) stacked on PR #1
   (`one-runner-llamacpp`), or merge #1 first and rebase. Run the suite before
   pushing.
2. **Demo the product** with [`DEMO.md`](DEMO.md): local worker, gateway,
   dashboard, one delegated turn, the crossing ledger.
3. **Take Phase 2's measurement** (the GBNF grammar is built, not measured); the
   runbook is [`history/COLAB-MEASURE.md`](history/COLAB-MEASURE.md). Check the
   `dev` line from `outfall init` names `CUDA0: Tesla T4`; if not, the gate
   refused and nothing should be scored.
4. **Decide the fine-tune from that number**, not before it.
5. **Publish** after the merge: PyPI trusted publisher, tag, `brew
   update-python-resources`.
6. **Then** M12 (agent-to-agent layer, message bus, MCP) and the prompt-side half
   of brief self-sufficiency, both of which want a known-good worker first.

Needs a human: merging PR #1 and the stacked PR, the PyPI trusted publisher, the
Homebrew tap, and any key that may have been shared.

## Known gaps

- No tuned adapter; the worker is stock at 37.5. The runtime now fits the tool
  surface and supplies call/result state, which removes the context failures
  around the model — it does not make the model choose the right tool. That is
  still the fine-tune's measurement.
- Transparent tool-turn delegation is wired (`core/tool_plan.py`), but it needs
  the worker to emit the `DELEGATE` line. A stock model often will not; the
  dataset needs tool-turn delegation rows before the tuned worker can use it
  reliably.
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

## Commands

```bash
cd python
uv run pytest -q                 # 1014 passed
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
