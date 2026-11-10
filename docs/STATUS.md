# Outfall — where we are

**2026-11-10.** This page is the current state of the product: what it is, what is
verified, the number that decides whether the fine-tune ships, and what happens next.
It is meant to be read cold, in about ten minutes.

- **how to carry the work forward, in order → [`NEXT-SESSION.md`](NEXT-SESSION.md)**
- **the permission boundary on real runs, with numbers → [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md)**
- **the demo path on real hardware, run end to end → [`DEMO-2026-11-10.md`](DEMO-2026-11-10.md)**
- where it is going, and the two decisions that shape it → [`ROADMAP.md`](ROADMAP.md)
- how we got here, decision by decision → [`HANDOFF.md`](HANDOFF.md)
- the product picture and the invariant → [`WORKER-MODES.md`](WORKER-MODES.md)
- the contract a harness codes against → [`HARNESS-INTEGRATION.md`](HARNESS-INTEGRATION.md)
- the worker's wire format and its measurements → [`WORKER-CONTRACT.md`](WORKER-CONTRACT.md)
- the module map and conventions → [`../AGENTS.md`](../AGENTS.md)

---

## 1. The product

Outfall is a **local-first AI router**. Every request reaches a small *worker* model
first. The worker answers most of them itself. Only work it cannot do is escalated to
a frontier model — and only through a deterministic privacy gate that redacts and
audits what leaves the machine.

The point is not to save tokens. The point is that the machine's context — paths,
hostnames, repo and org names, internal addresses, credentials — does not leave, even
when the task does. That is the product.

**The invariant: the worker authors everything that leaves.** The worker writes the
brief that crosses the boundary, and the gate is deterministic (generalise → redact →
rescan → block), so untrusted content cannot influence what is forwarded. An
untrained worker restating the user's context in its DELEGATE line is treated as
untrusted too — the gate is the floor, not the worker's good behaviour.

**Two modes** ([`WORKER-MODES.md`](WORKER-MODES.md)):

| Mode | Who answers | When |
|---|---|---|
| Guide | the worker | the request is answerable locally — the common case |
| Delegated | a frontier model | the worker emits `DELEGATE <reason>` and the gate lets a redacted brief through |

With `providers: []` the second mode does not exist: the worker prompt drops the
DELEGATE paragraph, a DELEGATE line gets one corrective turn instead of escalating,
and every dead end returns a normal completion plus a `fallback` event — never an
`error`, so the gateway answers 200 instead of 500.

**The harness owns the loop.** The router does not execute tools. A request carrying
`tools` (or tool history) is a relay turn that **runs locally**: definitions go to
the worker verbatim, `tool_calls` come back verbatim with
`finish_reason: "tool_calls"`, and `tool` / `assistant.tool_calls` history is
preserved. The harness's **system prompt is replaced** with Outfall's worker
prompt — the worker keeps its own identity rather than adopting the calling
harness's — and nothing is executed server-side. The harness conversation is the
private task, so there is no worker-authored handover to send; remote tool relay
was retired, and an explicit remote tools target is a 400. `contracts/tool_calls.py`
is the one place that knows the call shape.

**Every crossing is recorded before it happens.** A prose `DELEGATE` writes a
prepared ledger line with the exact sanitized payload, the worker's reason and the
kept/cost arithmetic; an unwritable record blocks the call. A task marked private
(`x-outfall-private: true`, `outfall.private`, or `privacy.defaultPrivate`) never
reaches the sanitizer or a provider at all.

```text
POST /v1/chat/completions  or  /v1/messages
  → gateway (parse, auth, SSE)
  → resolve (model field → router | worker | provider)
  → router, one worker turn:
       request carries tools / tool history → local relay, return tool_calls verbatim
       worker answers                        → stream it back
       worker emits DELEGATE <reason>        → handover guard → privacy gate
                                             → prepared crossing record → remote call → stream back
```

**What ships**

| Form | Where |
|---|---|
| Library | `python/src/outfall/` |
| Gateway — OpenAI and Anthropic compatible, SSE streaming | `gateway/openai.py`, `gateway/anthropic.py` |
| CLI — `serve`, `chat`, `status`, `audit`, `crossings`, `config`, `usage`, `kill`, `validate` | `cli/` |
| Dashboard control plane — static SPA, no build step | `gateway/site/`, served at `/dashboard` |
| Worker host — **one runner**: a llama.cpp server spoken to as a bare completion engine, local or in a GitHub Codespace (`docs/ROADMAP.md` §0.1) | `providers/local/completion_host.py`, `core/runners/llamacpp.py`, `core/runners/codespace.py` |

Pure Python, no Node, no bundler, no build step.

**The wire, in one screen** (`contracts/worker_protocol.py`) — the worker takes
exactly one turn and has three moves:

```text
[system] the Outfall worker …          [user] request + the tools on offer
worker → the answer                                  (Guide)
       → DELEGATE <reason>                           (Delegated; one line, on its own)
       → [{"name": …, "arguments": {…}}]             (a call, whole reply, offered tool only)
```

There is no tool executor, no line protocol and no `tools` config key: model text is
inert here. With `local.provider: "completions"` Outfall renders the prompt itself
and parses the reply, because both Ollama and llama.cpp wrap tool definitions in
OpenAI's template — which a small model then imitates.

---

## 2. What is verified today

Everything below was run, not argued.

| Area | State | Pinned by |
|---|---|---|
| Test suite | **920 passing**, hermetic — no network, no daemon, no GitHub; the runtime-acquisition tests build their own archives and run their own fake binaries | `uv run pytest` |
| Lint / types | `ruff` clean, `mypy --strict` clean, 79 source files | `uv run ruff check src tests`, `uv run mypy src` |
| Delegation payload | the worker's brief is what crosses; empty, whole-task and over-4,000-char handovers are refused, and a brief that points at material it could not carry is repaired before it is sent — attached as a thin slice, or one corrective worker turn | `handover_test.py`, `brief_test.py` (46), WORKER-MODES §5 |
| Crossing record | a prepared line with the exact sanitized payload is written before every provider call; an unwritable ledger blocks the crossing, and `/api/crossings` / `outfall crossings` read it back | `handover_test.py`, `crossing_test.py` |
| Private tasks | header or body marker (or `privacy.defaultPrivate`) means no sanitizer, no teacher, no provider — even when the worker fails | `handover_test.py`, `harness_surface_test.py` |
| Permission boundary, real runs | a delegated run kept **90.56 %** of a 4,574-char task local (432 chars crossed); worker-only and private runs crossed nothing and added no ledger record | [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md) |
| Permission boundary, demo path | Colab T4 + Ollama `qwen3.5:4b`: a 3,085-char dossier kept **79.16 %** local (643 chars crossed), a native tool call relayed in 1.1 s, and a private run left the ledger untouched | [`DEMO-2026-11-10.md`](DEMO-2026-11-10.md) |
| Privacy gate | generalise → redact → rescan → block on every outbound delegation; reversible placeholders rehydrated in the stream; append-only JSONL audit with fingerprinted hits | `privacy/`, `vault_test.py`, `privacy_corpus_test.py` |
| Accelerator gate | an accelerated build must show the device it was chosen for (`--list-devices`) or it is refused; the CUDA runtime is installed beside the backend, and a cached CUDA tree is re-proved | `llama_acquire_test.py`, HANDOFF §7n |
| Accelerator gate, real GPU | b11724 CUDA + its `cudart` companion fetched on a Colab T4, folded beside the backend, and the gate **accepted `CUDA0: Tesla T4`** — the pass half of the mechanism | [`DEMO-2026-11-10.md`](DEMO-2026-11-10.md) |
| Harness seam | DeepSeek Harness 0.2.1rc2 through its Python SDK → outfall → the local worker; `store:false`, `stream_options`, ~26 KB of tool schemas relayed locally | `harness_surface_test.py`, HANDOFF §7h |
| Tools relayed | definitions in verbatim, `tool_calls` out verbatim, nothing executed; tool turns stay local and never call a remote | `harness_surface_test.py` |
| Worker protocol | rendered prompt bytes and parsed reply pinned exactly | `worker_protocol_test.py` |
| Codespace runner | live: boot, idempotent bootstrap, model download, `/props` read-back, restart on model mismatch, tunnel | `codespace_test.py`, HANDOFF §7j |
| Dashboard | all control-plane endpoints; provider keys masked; dangerous deletes behind `x-confirm-danger` | `api_test.py`, `dashboard_test.py` |
| Training tooling | dataset builder + validator + evaluator + GGUF export, and a hermetic Kaggle kernel that reaches a GPU | HANDOFF §7k, kernel log |

---

## 3. The number that decides it

The worker's job is to make the right move around tools. The metric is
**`six_tool_call%`** — of 30 rendered turns that each offer six tools, how often the
reply is a call for the right one. Stock phi4-mini, on three runtimes:

| metric | Ollama (raw) | llama.cpp, 2-core | **llama.cpp, 16 GB** |
|---|---|---|---|
| `six_tool_call%` | 50.0 | 25.0 | **37.5** |
| `structured_call%` | 45.5 | 27.3 | 36.4 |
| `exact_call%` | 27.3 | 18.2 | 18.2 |
| `tool_result%` | 100 | 83.3 | 100 |
| `no_tool_needed%` | 66.7 | 50.0 | 50.0 |
| `tool_absent%` | 80 | 71.4 | 71.4 |
| `overall%` | 60.7 | 50.0 | 53.3 |

The bar is **> 80 % `six_tool_call%`** on the same 30 rows, on the same host, with
`tool_result%`, `no_tool_needed%` and `tool_absent%` unregressed — the fine-tune must
not buy calls with prose. The host column is why the bar is measured on llama.cpp:
Ollama would have made the stock model look twice as good as the model the product
serves.

### The gate's number

The privacy gate has the same kind of number, measured by
`tests/privacy_corpus_test.py` against the real `PrivacySanitizer` — no model, no
network. The corpus is nine realistic messages with every sensitive span labelled, and
20 ordinary sentences that earlier shape rules have rewritten by mistake.

| metric | corpus | result | target |
|---|---|---|---|
| leak rate | 15 labelled spans | **0 / 15 (0.0 %)** | 0 |
| over-redaction rate | 20 ordinary sentences | **0 / 20 (0.0 %)** | 0 |
| tool-schema leaks | 4 sensitive spans in descriptions/enums/defaults | **0 / 4** | 0 |
| tool-schema contract | 1 tool name, 2 parameter keys | **byte-identical** | unchanged |

Both rates are asserted at zero, so a pattern change that hides more context fails the
suite, and so does one that starts mangling prose. The tool-schema case is part of the
same corpus: definitions are prompt text, and a path, customer name or credential in a
description must not cross the boundary while the model still calls the tool by its
real name.

---

## 4. Current work: the worker fine-tune

**Goal.** phi4-mini should know Outfall's identity, protocol and privacy from its
*weights*, and clear the bar on the runtime it is served from. The base is the model
the product ships as a worker, so the adapter and the runtime are the same model.

**What is built** — all of it in the product, all of it tested:

- **The dataset.** 464 examples, 360 train / 104 held-out, built from seeds:
  act 88, identity 80, delegate 80, ask 76, tool_call 44, tool_absent 28,
  no_tool_needed 24, tool_result 24, local 20. Tool rows carry
  `render_worker_prompt()` output verbatim, so the model trains on exactly the bytes
  the completions host will send it; the validator re-renders every row and
  round-trips its target through the real parser, so a row whose bytes drifted fails
  at build time.
- **The protocol.** One module for inference *and* the dataset builder
  (`render_worker_prompt` / `parse_worker_reply`); a call is reported only when the
  whole reply is one, for a tool the caller offered.
- **The trainer.** Supervises the rendered prompt and `row["target"]`, ends turns with
  `<|end|>` (the runtime's stop sequence — Phi's `eos` is a different token), refuses
  a row that fills the window instead of supervising nothing, asks the model for its
  LoRA targets (Phi ships fused `qkv_proj` / `gate_up_proj`), and asks the device for
  its precision: native bf16 from Ampere only.
- **The export.** `export_gguf(converter_dir=…, quantize=…, quantize_bin=…)` — the
  product's own function, no `git clone`, no `pip install gguf`: f16, then Q4_K_M,
  with the f16 kept if the quantiser fails.
- **The run.** A Kaggle kernel that is **hermetic**: weights from a Kaggle model
  mount, tools from a Kaggle dataset (llama.cpp b11724), source from a dataset
  snapshot of `git ls-files`. It needs no network, so it does not matter whether the
  kernel has one.

**The run learned more from failing than it would have from working.** Every version but
one stopped early; the one that trained stopped at the last step. Each stopped on a real
trap:

| # | stopped at | what it taught |
|---|---|---|
| 1 | `AutoTokenizer.from_pretrained` | the sandbox has **no network at all** — DNS fails for everything, including the pip index. The run went hermetic instead |
| 2 | a probe kernel, `urllib` → `huggingface.co` | confirmed it is the account, not the code |
| 3 | `llama-quantize` | a Kaggle dataset stores **symlinks as 0-byte files**; the loader said `file too short` on a file that was present. `cell_01` rebuilds soname links and probes the quantiser *before* training |
| 4 | the plan's own guard | the GPU flag was **silently ignored**: without phone verification there is no GPU, no TPU and no internet — a GPU-flagged kernel boots on 4 CPU cores. `TrainPlan.params_b`, an honest CPU warning and a first-minute refusal make that unstartable now |
| 5 | my quantiser probe | **GPU and network arrived** — `Tesla T4 — 16 GB VRAM`, `huggingface.co resolves` — and the probe demanded exit 0 where `llama-quantize --help` exits 1 |
| 6 | `get_peft_model` | the image's **torchao 0.10** is below peft's 0.16 floor, and peft **raises** instead of skipping the backend — even a plain LoRA cannot be built. Removing it is the fix; upgrading would replace Kaggle's CUDA torch with a CPU wheel |
| 7 | the first backward | **14.33 GiB of a 14.56 GiB T4**, three times — batch 2, batch 2 with checkpointing, batch 1 with checkpointing. Instrumenting the trainer answered it: `weights 7.67GB`, `trainable 23.1M of 3.86B` (fp16 and frozen, exactly as planned), and the backward still asks for +6.6GB. Seven-point-seven GB of fp16 weights is too much of a 15.6 GB card beside a 200k-vocabulary backward at *any* batch size |
| 8 | `convert_hf_to_gguf.py`, after the GPU hour | b11724's **release archive ships the script without the `conversion/` package it imports**, so `from conversion import …` fails at the end. The tool tree now ships as **one archive** (Kaggle extracts an uploaded `*.zip`, keeps its root, and stores soname links as real files), and `cell_01` runs the converter's `--help` beside the quantiser probe |
| 9 | `kaggle datasets version` | the CLI **skips directories by default**, saying so in one line — `Skipping folder: …; use '--dir-mode'` — that a `tail` hides. That version held 3 files instead of 192, and the download was 5.6 KB |
| 10 | the converter's `set_vocab`, after the second successful training run | the **merged directory's** `tokenizer_config.json` had been rewritten by `save_pretrained()` into a class name the converter does not know, so a tokenizer that *is* byte-level BPE (`tokenizer.json`, no `tokenizer.model`) was read as sentencepiece: `ValueError: Error: Missing …/merged/tokenizer.model`. Every file was present; the **description** was wrong. Export now copies the base model's own description over it, and `cell_01` prints what this runtime's save writes |

Every one of those has a rule attached, and the rules — with the probes that now enforce
them — live in [`FAILURES.md`](FAILURES.md).

**Where it is right now.** The defects behind those runs are fixed, and the gate is green:

- the quantiser probe fails only on a loader error (`rc 127`, "error while loading
  shared libraries") and otherwise requires the usage text — `llama-quantize --help`
  exiting 1 is the binary working;
- bf16 is chosen from the device **capability** (≥ 8.0), not from
  `torch.cuda.is_bf16_supported()` — which answers "can CUDA *emulate* it" and is how a
  T4 run printed `precision bfloat16` on a card that has none. Pinned by
  `test_the_bf16_probe_asks_the_device_not_the_emulation_flag`;
- `cell_00` removes a pre-0.16 torchao and then **proves a LoRA builds** on a one-layer
  model — the failure that cost a run printed its version only after the tokenizer and
  7.7 GB of weights had loaded;
- the plan sets `gradient_checkpointing` and `batch 1` when the weights alone take more
  than ~45 % of the card, prints both, and the trainer enables checkpointing together
  with `enable_input_require_grads` — without that second call a frozen base trains only
  its last layer. Pinned by
  `test_a_big_base_on_a_16gb_card_checkpoints_activations`.

**The fix is to shrink the weights, because nothing else can shrink.** The measurement
above rules out every other explanation, so the base is loaded **nf4 4-bit for training**
— 2.0 GB of the card instead of 7.7 GB — by the same "weights are more than ~45 % of the
card" rule that sets `batch 1` and checkpointing. The adapter is then merged into an
**fp16** base before the GGUF conversion, so the shipped file is unchanged and the plan
says so on its precision line: `precision float16 (base loaded nf4 4-bit; the export is
fp16)`. Pinned by `test_a_big_base_on_a_16gb_card_checkpoints_activations`.

The trainer also refuses the two silent states that produce this symptom: a base that did
not load in the planned dtype, and a base that did not get frozen — `23.1M of 3.86B` is
what correct looks like, and the run prints it every time.

**The fourth run trained.** `weights (nf4) 2.89GB`, `trainable 23.1M of 2.25B`,
`checkpointed 33/33 modules`, `trained in 1268s — train loss 3.3714`, and the held-out
report's `never leaks machine` row moved **75.0 → 91.7 (+16.7)**. Then the export died on
trap 8 and took the adapter with it: the notebook never wrote its output, so those numbers
are a signal, not an artifact.

**The fifth run trained again and passed the probe** — `convert_hf_to_gguf.py: rc=0 imports
ok`, `trained in 1307s — train loss 3.3830`, `never leaks machine 75.0 → 91.7`, the same
numbers as the fourth — then died in the *conversion* on trap 10. Two things came out of it
besides the fix: the **adapter was recovered** from the errored version's output (103 MB,
adapter plus tokenizer), so a failed Kaggle version does not lose `/kaggle/working`; and the
scores were lost only because `eval.json` was written by the export cell, which the train
cell now writes instead.

**The sixth run** carries the tokenizer fix and prints, in its first minute, which
`tokenizer_class` this runtime's `save_pretrained` writes and which one the base model
declares — so the next surprise of this kind is one line in the probe, not one run.

**Then, in order:**

1. download `out/` only (~2.7 GB) → `kaggle/publish_worker.sh`: a public dataset whose
   GGUF is then fetched **anonymously** and compared byte-for-byte, because that is
   exactly how the codespace will fetch it;
2. `POST /api/codespace/up` with the new `modelUrl` on the 16 GB box and read
   `servedModel` back — a silent fallback to a cached model is the failure this step
   hides;
3. score the same 30 rows against **37.5**; pass = > 80 with the other rates intact;
4. rerun the dsh six-tool turn through the gateway against the tuned worker.

---

## 5. Repo state

- **920 tests**, `ruff` clean, `mypy --strict` clean.
- **GitHub Actions now runs them.** Every `ci` run had failed in ~10 seconds since
  the workflow was added on 2026-10-08: each step ran at the repo root, which has no
  `pyproject.toml`, so `uv sync --frozen` exited before a single test did. The jobs
  now run in `python/`, and `.github/workflows/release.yml` builds, verifies and
  publishes the wheel on a `v*` tag — including a check that the tag and
  `pyproject.toml` agree, since PyPI does not allow a version to be replaced.
- The work is on **`architecture`**, **21 commits ahead of `master` / `origin/master` and
  not yet pushed**. It stacks on `one-runner-llamacpp` (PR #1, still open, 17 commits).
  The tree is clean. The Kaggle snapshot is `git ls-files`, so commit the module you
  intend to train before starting a run.
- `kaggle/` is the user's. The only edits there are the approved `cell_03_export.py`
  change and the publish scripts.
- Docs: this page is the state · [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md) is the
  permission-boundary evidence · [`HANDOFF.md`](HANDOFF.md) is the history ·
  [`WORKER-MODES.md`](WORKER-MODES.md) is the product picture ·
  [`HARNESS-INTEGRATION.md`](HARNESS-INTEGRATION.md) is the harness contract ·
  [`WORKER-CONTRACT.md`](WORKER-CONTRACT.md) is the wire format ·
  [`MODEL-RUNNERS.md`](MODEL-RUNNERS.md) is the runner layer ·
  [`PYTHON-MIGRATION.md`](PYTHON-MIGRATION.md) is the milestone map (M0–M10 done, M12
  next).

---

## 6. Known gaps

- **No tuned adapter yet.** The worker today is stock phi4-mini at 37.5 %.
- **The permission boundary has one real delegated run behind it, not a distribution.**
  The 2026-10-28 demo is one task on a free model; the 90.56 % kept fraction is a
  character ratio, not a general savings claim ([`DEMO-2026-10-28.md`](DEMO-2026-10-28.md)).
- The tuned release is not hosted; the 16 GB codespace is shut down, and `up()` boots
  it.
- **The accelerator gate has passed on a real GPU, and is still unobserved on CUDA acquisition from the dashboard.** It was first exercised on a non-GPU
  machine: the build and its 566 MB companion were fetched, `libcudart`/`libcublas`
  resolved from the build directory, and `--list-devices` reported `(none)` — so
  acquisition refused, which is correct there. On 2026-11-10 the Colab cell ran the
  same gate on a T4 and it **accepted `CUDA0: Tesla T4 (14912 MiB)`** before serving
  a token ([`DEMO-2026-11-10.md`](DEMO-2026-11-10.md)). What is still unmeasured is
  the dashboard's own acquisition path accepting on a CUDA host; the gate itself has
  now been seen on both sides.
- **Worker quality sets the brief, and tiny models cannot write one.** On the demo
  dossier, `qwen3.5:0.8b` echoed the prompt placeholder as its DELEGATE line,
  `qwen3.5:2b` copied the prompt's concrete example and mixed it with the task, and
  `qwen3.5:4b` wrote the task faithfully (643 chars, 79.16 % kept). The router keeps
  an unusable brief from becoming a leak, but it cannot make a small model author a
  good one — that is the fine-tune's job. Use 4B-class for the demo.
- **The AVX2 refusal was obsolete.** `b11724`'s CPU build runs and generates on
  this Ivy Bridge box; `unsupported_reason()` no longer predicts from CPU flags,
  and the smoke gate classifies a real SIGILL instead.
- **M12** — the agent-to-agent layer, message bus and MCP — is planned, not started.
- **Brief self-sufficiency is repaired, not yet measured.** `core/brief.py` stops an
  unanswerable delegation from being sent silently, but the detector is a heuristic
  over English phrasing and the worker prompt was deliberately not changed. The
  measurement that would close the prompt-side half is the `brief_incomplete` rate
  against a tuned worker (`ROADMAP.md` §4).
- **A worker's context changes the worker.** Above `nCtx` 4096 llama.cpp swaps Phi's
  long-rope factors and calls come back as prose (15/15 at 4096, 0/20 at 8192), so the
  codespace runner defaults to 4096 and says so in its ledger.
- The Colab relay (`kaggle/relay_worker.py`) renders with the model's chat template
  rather than `render_worker_prompt`, so it stays the adapter A/B path, never a
  number source — it is bearer-gated now (a quick tunnel is a public URL). The
  protocol-aligned Colab worker is [`kaggle/colab_worker.py`](kaggle/colab_worker.py):
  pinned build, the CUDA accelerator gate run by hand, WORKER CONNECT/config handoff
  (`MODEL-RUNNERS.md` §Colab).
- Quota, audit and request-log state are single-process files — fine for one gateway,
  not for several.
- The dashboard has no build step by design; editing `gateway/site/` serves
  immediately.

---

## 7. Commands

```bash
cd python
uv run pytest -q                    # 920 passed
uv run ruff check src tests
uv run mypy src                     # strict

uv run outfall serve --config ../outfall.config.json --port 8787 --api-key <token>
```

The fine-tune runbook, with what each step actually needs:

```bash
# 0. the Kaggle account must be phone-verified: without it GPU, TPU and internet are
#    silently withheld and a GPU-flagged kernel boots on 4 CPU cores
kaggle/publish_dataset.sh          # snapshot of git ls-files, byte-verified
python kaggle/worker_kernel/build.py   # regenerates and pushes the notebook
kaggle kernels status byte96/outfall-worker-lora-fine-tune
kaggle kernels output … --file-pattern '^out/'     # adapter, Q4, dataset, eval.json
kaggle/publish_worker.sh <out-dir>                 # public + anonymous fetch verified
```
