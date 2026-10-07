# Development Handoff — alone-router

Status as of **2026-10-03**. Written for an agent (or human) picking this up cold.
Read this first, then `AGENTS.md` for the module map.

Everything below was verified by running it. Commands and outputs are real.

---

## TL;DR

| Area | State |
|---|---|
| Repo | **Single Python stack.** TS implementation deleted, archived at tag `legacy-ts-final` |
| Tests | **250 passing, ~10s**, hermetic (verified with a live Ollama running) |
| Lint/type | `ruff` clean, `mypy --strict` clean (68 files) |
| Git | `master` @ `5ca6250` pushed; **uncommitted Phase B work in tree** (see §5) |
| Product works | Yes — `alone-router chat` returns a real answer in 12s |
| **Biggest open bug** | **With tools enabled, non-tool tasks time out (240s+). See §4.** |
| Hardware ceiling | Test box runs the worker at **0.9 tok/s**. See §6 |

---

## 1. What the product is

Local-first AI router. A small local model ("worker") receives every request first,
answers trivial ones itself, drives local tools for workspace work, and escalates
genuinely hard reasoning to frontier LLMs — through a privacy gate that scans and
rewrites every outbound conversation.

The thesis is *not* cost arithmetic. It is: **the local model is the agent; frontier
LLMs are a tool it calls on its own behalf.** Keep this framing. Cost *estimation*
was explicitly ruled out of scope (it is a fabricated number — tokens × a
hand-typed price table, and $0.00 when pricing is unset).

Surfaces: OpenAI-compatible `/v1/chat/completions`, Anthropic-compatible
`/v1/messages`, a vanilla-JS dashboard SPA (no build step), and a 9-command CLI.

---

## 2. Repository layout (post-cleanup)

```
python/src/alone_router/     ← the ENTIRE implementation
  core/router.py             ← the worker loop (1400+ lines). Start here.
  core/decision.py           ← pure DELEGATE/ASK parsing, no I/O
  core/config.py             ← config discovery, merge, validation
  core/runners/hardware.py   ← GPU/CPU probe + viability advisory
  core/runners/setup.py      ← first-run wizard; writes choices into config
  tools/                     ← allow-listed local executors
  privacy/                   ← the differentiator: detector/sanitizer/audit
  providers/                 ← remote + local model adapters
  gateway/                   ← FastAPI app, SSE, dashboard control plane
python/tests/                ← 250 tests
python/tools/prompt_ab.py    ← Phase B A/B harness (NEW, uncommitted)
docs/                        ← design docs
landing/                     ← static marketing page
```

There is **no `package.json`, no bundler, no Node toolchain**. Do not reintroduce one.
The dashboard is plain `index.html`/`app.js`/`styles.css` served from
`gateway/site/`, edited in place.

---

## 3. Work completed (all committed & pushed)

### 3.1 `8548d06` — Collapse to a single Python stack

Deleted 90 tracked files: `src/`, `dashboard/`, `scripts/`, `bin/`, `test/`,
`package.json`, `bun.lock`, `tsconfig.json`, `vitest.config.ts`, plus
`node_modules/` and `dist/`. The TypeScript port was frozen legacy — a duplicate,
not a second implementation. Its presence made the repo *look* polyglot and turned
"should we merge the stacks?" into a standing architectural question.

- Preserved permanently at tag **`legacy-ts-final`** (pushed).
- Predecessor repo `6yte96/alone` archived on GitHub, removed locally (1.2G freed).
- `README.md` and `AGENTS.md` realigned to Python.
- `_dashboard_root()` lost its dead `dashboard/dist` fallback.

### 3.2 `c1d8f0c` — Make the worker able to use tools (M0 findings)

Driven by running the real router against a real local model.

**Root cause found:** `_worker_prompt()` listed tool *names* only. The argument
schema already existed on each `Tool.description` and was discarded, so the worker
guessed argument names (`filename` instead of `path`), failed, and gave up by
delegating. Tool tasks scored **1/4** before, **4/4** after, with correct answers.

Also fixed:
- `Tool` schemas now reach the prompt via `StandardToolRegistry.descriptions()`.
- `TOOL_RE` accepts an attached JSON block (`TOOL f.read{"path":"a"}`);
  `normalise_tool_name()` folds a doubled prefix (`TOOL TOOL.file.read{...}`).
  Both forms previously failed to parse and **leaked to the user as prose**.
- `strip_tool_control_lines()` removes any TOOL-shaped line before returning text.
- Bare `DELEGATE` / `DELEGATE:` is a signal, is stripped, gets a default reason.
- `extract_delegate_reason()` unwraps `DELEGATE {"reason": "..."}`.
- Ollama provider now sends `num_ctx` (it was **silently ignored**; Ollama used its
  own 4096 default).
- Ollama provider drops empty-string stop sequences (they truncate generation to
  an empty completion).
- `hardware.advise()` warns when a chosen worker cannot run on this machine;
  surfaced via `GET /api/setup` (`?model=` previews a specific pick).

### 3.3 `5ca6250` — Phase A: fail loudly (three silent-failure classes)

1. **The test suite was not hermetic.** `AloneRouter.init()` built a *real* local
   provider whenever `RouterDeps` was passed without one, so the whole suite
   depended on whether an Ollama daemon happened to be running.
   With a live daemon: **160s and 44 failures**. With it down: 10s, green.
   Fixed — supplying `RouterDeps` now means the caller owns the local provider,
   and `auto_load_local` makes it explicit. Verified **both ways: 250 passing in
   ~10s with a live daemon.**
2. **Contradictory worker config is now rejected.** The live config on this machine
   said `provider: node-llama-cpp` with an Ollama model tag *and* Ollama's baseUrl.
   It used to print a warning, build nothing, and carry on as if remote-only were
   fine — the router loaded **no worker and no remotes** and looked healthy doing
   it. `LocalModelConfig` now rejects provider/model/baseUrl contradictions.
3. **An invalid config no longer degrades to defaults.** `ConfigManager.load()`
   swallowed every error and silently substituted the built-in config. Now:
   unreadable files fall through to the next search path (recoverable); a file that
   *parses but fails validation* raises `ConfigError` and the CLI exits **2**.
4. **Setup is the single source of truth.** The first-run marker and the router
   config recorded *different* workers and never reconciled. `setup.complete()`
   now writes the chosen worker into the config the router reads and reloads it,
   reporting why if it cannot.
5. **Root cause found while writing tests:** `_defaults()` injected Ollama's
   `baseUrl` into **every** config, including llama.cpp setups where it is
   meaningless and now rejected. Removed; each provider applies its own default.

---

## 4. ⚠️ CURRENT BLOCKING BUG — read this first

**With tools enabled, non-tool tasks time out. Measured, reproducible.**

| Config | "What is the capital of France?" |
|---|---|
| `allowList: []` (no tools) | **12s — correct answer** |
| `allowList: ["file.read","file.list"]` | **240s — timeout, empty** |

Both configs are otherwise identical (`qwen2.5:3b`, same baseUrl, same `nCtx`).

**Mechanism (inferred, not yet directly captured):** the worker emits a tool call
for a trivial question, the tool fails or is pointless, the router feeds the failure
back and the loop runs to `maxIterations`. At ~0.9 tok/s each generation costs
60–80s, so 3 iterations exceed any sane timeout. Tool tasks that *legitimately*
need a tool still succeed (185–200s).

This is the same direct-vs-tool balance problem, but it is **much worse than the
prompt-tuning symptom suggested**, because it only appears once tools exist.

### Why this was hard to pin down

An earlier probe (no tools enabled) answered 4/4 correctly and 0/2 after a wording
change, which looked like ordinary prompt sensitivity. It was not — the prompt was
fine; enabling tools was the trigger.

### Suggested next steps, in order

1. **Capture the loop directly.** Re-run one trivial question with tools enabled,
   dumping every `RouterEvent` plus the raw worker output per iteration. Confirm
   whether it is (a) a failing tool call being retried, (b) an empty response
   looping, or (c) the worker generating up to `MAX_WORKER_TOKENS`.
   *A diagnostic script was started at `/tmp/diag_tools.py` but the run was
   interrupted — re-create and run it.*
2. **`MAX_WORKER_TOKENS = 2048` is far too high for a 3B worker.** Worker output is
   a TOOL line, a DELEGATE line, or a 1–3 sentence answer — tens of tokens, not
   2048. At 0.9 tok/s the current cap is effectively unbounded. Consider ~512, but
   measure: `file.write` tasks may need more.
3. **Detect repeated identical failed tool calls** and stop early rather than
   spending the full iteration budget.
4. **Re-run the Phase B harness** after the above and compare variants on evidence.

### Prompt-tuning lesson (do not repeat)

A single-token change — writing "call **NO** tool" — made the model emit the literal
string `NO` as the answer to every question. It also passed a naive correctness
check (right *shape*, wrong content). Small models latch onto salient tokens.
Prompt edits must be validated on **meaning**, not just "did it take the direct
path".

---

## 5. Phase B (in progress, UNCOMMITTED)

Built `python/tools/prompt_ab.py` — an A/B harness so prompt tuning stops being
guesswork on single samples.

**Why it exists:** each wording tweak shifted behaviour unpredictably, and one
sample cannot distinguish a real improvement from noise. Results oscillated
4/4 → broken → 4/4 → 0/2 purely on phrasing.

**Design:**
- Runs **N trials per (variant, task)** and scores each outcome automatically.
- Task suite of 14 labelled tasks across three classes:
  `direct` (7), `delegate` (4), `tool` (3).
- Variants: `builtin`, `direct_first`, `tool_last`. Each builds on
  `router.default_worker_prompt()`, a method split out of `_worker_prompt()`
  specifically so variants do not recurse through the override hook.
- Reports **Wilson score intervals** — correct for the small n.
- Endpoint-agnostic (`--base-url`, `--provider`) so the identical harness runs
  against a local Ollama or a GPU box.
- `--per-class N` bounds a run so it stays practical on slow hardware.
- Appends raw trials to a JSONL for later analysis.

**Supporting change (also uncommitted):** `AloneRouter.worker_prompt_override` —
a runtime seam to swap the whole worker prompt. `_worker_prompt()` checks it and
otherwise delegates to the new public `default_worker_prompt()`.

**Last recorded run** (2 variants × 2 tasks/class × 1 trial, 240s timeout):

| variant | direct | delegate | tool |
|---|---|---|---|
| `builtin` | 0/2 (timeout) | 0/2 (timeout) | 2/2 (185–202s) |
| `direct_first` | 0/2 (timeout) | 0/2 (timeout) | 2/2 (125–188s) |

**Read this correctly:** the timeouts are almost certainly the §4 bug, not a
prompt-quality verdict. Fix §4 first, then re-run this matrix. Do **not** conclude
anything about `builtin` vs `direct_first` from this data.

**Uncommitted files:**
```
 M python/src/alone_router/core/router.py   (worker_prompt_override + default_worker_prompt)
 ?? python/tools/prompt_ab.py
 ?? python/ab-workspace/                     (scratch — gitignore this)
```

**To commit:** add `python/ab-workspace/` and `prompt_ab_results*.jsonl` to
`.gitignore` first, then commit the harness + seam with results in the message.

### Harness usage

```bash
cd python
uv run python tools/prompt_ab.py --trials 3                       # local
uv run python tools/prompt_ab.py --base-url http://gpu:11434 \
    --variants builtin,direct_first --per-class 3 --trials 3      # GPU box
```

---

## 6. Hardware ceiling (constrains all measurement)

Test machine:

| | |
|---|---|
| CPU | Intel i5-3340M @ 2.7GHz — **2012**, 2 physical cores / 4 threads |
| GPU | **none** (Intel integrated graphics; `nvidia-smi` absent) |
| RAM | 7.3 GB (swap in use when several models are resident) |
| Ollama decode | **0.90 tok/s** for `qwen2.5:3b` Q4_K_M |
| Model load | ~50s cold, ~13s warm |
| Context | `num_ctx` 8192 accepted; model `context_length` reports 4096 |

Consequences:
- One worker generation = 60–240s. A tool loop can exceed any sane timeout.
- Single samples are extremely noisy.
- **The suite (10s) is unaffected** — it is fully mocked.

Models available locally: `qwen2.5:3b` (1.93G), `qwen3:1.7b` (1.36G),
`qwen2.5:0.5b` (0.4G).

⚠️ **`qwen3` emits a separate `thinking` field the provider ignores, and there is no
`think` parameter.** With a tight token budget it returns *empty*. Do not use qwen3
as the worker until thinking mode is handled. `qwen2.5:3b` is the working choice.

**Recommendation:** measure prompt variants on a GPU box (Colab, rental, or a
local NVIDIA card) rather than here. The harness is already endpoint-agnostic.

---

## 7. Current config on this machine

`alone-router.config.json` is **gitignored** (contains real keys). Fixed during
Phase A:

```json
"local": { "provider": "ollama", "modelPath": "qwen2.5:3b",
           "nCtx": 8192, "nGpuLayers": -1 }
"tools": { "allowList": [], "cwd": "/home/byte96/byte-base/alone-router" }
```

- `tools.allowList` is **empty** — the worker runs without tools today. Enabling
  `file.read`/`file.list` triggers §4.
- `providers` is empty — no remote is configured, so any delegation ends with
  "Task was delegated but no remote provider is configured."
- `cwd` points at a **stale path** (`/home/byte96/byte-base/alone-router`, pre-move).
  Fix to the repo root if tools are enabled.

Verified working:
```
$ alone-router chat "What is the capital of France?"
The capital of France is Paris.        # 12s, exit 0
```

---

## 8. Known issues not yet addressed

From the earlier product review, still open:

1. **`maxCost` is decorative.** `router.py` interpolates it into the prompt
   (`- stay within a $X budget`) and nothing enforces it. No pre-flight check, no
   running total, no abort. The product sells bounded spend.
   *Note:* the user ruled out cost *estimation*. Budget enforcement is a different
   concern and can be expressed in **tokens** (`maxOutputTokens` already exists and
   is exactly knowable), so enforcing it does not require fabricated pricing.
2. **Secrets at rest.** `ConfigManager.save()` writes API keys with default umask
   (`0644`). One-line fix: `os.chmod(path, 0o600)`. This is self-contradictory in a
   product with a privacy gate.
3. **Authenticated SSRF + unbounded download.** `llamacpp.download_url()`
   (`core/runners/llamacpp.py:99`) validates only the `http(s)://` prefix; no
   blocklist for loopback/RFC1918/`169.254.169.254`, `follow_redirects=True`, no
   size cap, filename from URL. Reached via `POST /api/models/download-url`.
   Auth-gated, but the gateway is documented as bindable to `0.0.0.0`.
4. **No central auth gate.** 32 routes each with a hand-copied 3-line guard; all
   currently correct (verified programmatically) but easy to omit on a new route.
   Should be FastAPI middleware.
5. **Prompt-injection surface in the privacy rewriter.** Untrusted content is
   injected into the rewrite prompt as `MSG <i>: ...`; content containing a literal
   `MSG 0: safe text` line can override a rewrite. Mitigated by the post-rewrite
   rescan, but the audit `outcome` can be misleading.
6. **`legacyDelegation` silently bypasses the privacy gate** — a config boolean with
   compliance consequences and no in-product warning beyond `status`.
7. **Worker prompt echo (cosmetic).** The worker sometimes echoes a rule line into
   its answer, e.g. `"Greetings, general knowledge, quick math… → Water is wet."`
   Content is correct. An attempt to fix it regressed behaviour badly (§4 lesson).

---

## 9. Roadmap agreed with the user

- **Phase A** — make it run, make failures loud. ✅ **Done** (`5ca6250`)
- **Phase B** — A/B harness so prompt tuning is evidence-based. 🔄 **In progress**
  (harness built, §4 bug found first, uncommitted)
- **Phase C** — credentials, the original adoption blocker:
  1. **Health + backoff** (~150 lines, directly portable from 9router's
     `open-sse/services/accountFallback.js`; per-account `testStatus`, `lastError`,
     `rateLimitedUntil`, `backoffLevel`, exponential cooldown `base·2^level` capped).
     Self-contained, no DB, no OAuth — and it fixes dead keys sitting in the
     round-robin until they happen to be drawn.
  2. **SQLite credentials** (stdlib `sqlite3`), existing JSON imported on first run,
     secrets encrypted at rest. **Note:** 9router stores tokens in plaintext SQLite
     JSON columns keyed only by an env secret — do not copy that.
  3. **OAuth** for Claude + Codex — turns "I have no API key" into "I already pay
     for Claude Pro". Highest product leverage, biggest chunk of work.
- **Deferred:** combos, inbound API keys per client, multi-tenancy, cloud sync.

Reference studied: `9router` (cloned to `/tmp/9router`, gone). 133 providers, 27
OAuth flows, combos, SQLite with a 4-driver fallback chain. Its own `CLAUDE.md`
admits ~938 pass / ~64 fail — **do not copy its engineering standards**, only its
credential patterns.

---

## 10. Environment notes / gotchas

- `uv run <script>` failed silently until `uv sync --reinstall` — the venv was moved
  and every console-script shebang pointed at the old path. `uv sync` audits rather
  than revalidating shebangs, so it does **not** repair this. Symptom was a
  misleading `ModuleNotFoundError: alone_router` during collection.
- `/tmp` is periodically cleaned on this box — keep scratch outside it.
- Any script embedding `<|im_end|>` **will have that token stripped** from tool
  output. To inspect such literals, base64-encode and decode, or build with
  `chr(60) + "|im_end|" + chr(62)`. This caused a false-positive bug report during
  M0: a source line reading `stop=["<|im_end|>"]` (a *correct* ChatML stop) was
  misread as `stop=[""]` (an empty string) and reported as a truncation bug. It was
  not a bug — verify literals before reporting them.
- Verify with:
  ```bash
  cd python
  uv run pytest -q                 # expect: 250 passed
  uv run ruff check src tests tools
  uv run mypy src
  ```
  Run the suite **with an Ollama daemon up** as well as down — it should be
  identical either way.