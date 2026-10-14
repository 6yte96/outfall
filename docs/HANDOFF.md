# Development Handoff — outfall

Status as of **2026-10-03**. Written for an agent (or human) picking this up cold.
Read this first, then `AGENTS.md` for the module map.

Everything below was verified by running it. Commands and outputs are real.

> **The product picture is `docs/WORKER-MODES.md`** — the two modes, the invariant
> that makes them work, and a known bug that currently stops Mode 2 from working as
> described. Read that before §1 here; this document is the build log underneath it.

---

## TL;DR

| Area | State |
|---|---|
| Repo | **Single Python stack.** TS implementation deleted, archived at tag `legacy-ts-final` |
| Tests | **374 passing, ~18s**, hermetic (verified with a live Ollama running) |
| Lint/type | `ruff` clean, `mypy --strict` clean (62 files) |
| Architecture | **Pure router.** No agent loop, no tool surface. An external harness drives it over a documented contract. See §7b + §7c |
| Product works | Yes — `Paris` in ~16s, one worker turn, 2 tokens |
| Previous blocker | **§4 timeout: RESOLVED** (was a missing stop mechanism, not a prompt bug) |
| Hardware ceiling | Test box runs the worker at **0.9 tok/s**. See §6 |

---

## 1. What the product is

Local-first AI router. A small local model ("worker") receives every request first,
answers trivial ones itself, drives local tools for workspace work, and escalates
genuinely hard reasoning to frontier LLMs — through a privacy gate that scans and
rewrites every outbound conversation.

**Full picture, with the two modes and the invariant that ties them together, is in
`docs/WORKER-MODES.md`.** In short: *the worker authors every byte that leaves the
machine*, and there are two ways a task gets done — the worker borrows a **guide**
and does the work itself (Mode 1, shipped), or the worker writes a **brief** and
runs a frontier model against it (Mode 2, currently blocked on a bug).

The thesis is *not* cost arithmetic. It is: **the local model is the agent; frontier
LLMs are a tool it calls on its own behalf.** Keep this framing. Cost *estimation*
was explicitly ruled out of scope (it is a fabricated number — tokens × a
hand-typed price table, and $0.00 when pricing is unset).

⚠️ The privacy gate is the **floor under** worker authorship, not the mechanism.
A story that leads with "we regex your prompt" describes a scrubber — the part we
could have bought off the shelf. The worker's rewriting is the part that is ours.
See `WORKER-MODES.md` §0 and §5.

Surfaces: OpenAI-compatible `/v1/chat/completions`, Anthropic-compatible
`/v1/messages`, a vanilla-JS dashboard SPA (no build step), and a 9-command CLI.

---

## 2. Repository layout (post-cleanup)

```
python/src/outfall/     ← the ENTIRE implementation
  core/router.py             ← worker-first routing, single-turn worker. Start here.
  core/decision.py           ← pure DELEGATE/ASK parsing, no I/O
  core/config.py             ← config discovery, merge, validation
  core/runners/hardware.py   ← GPU/CPU probe + viability advisory
  core/runners/setup.py      ← first-run wizard; writes choices into config
  privacy/                   ← the differentiator: generalise/detector/sanitizer/audit
  providers/                 ← remote + local model adapters, per-account health
  gateway/                   ← FastAPI app, SSE, dashboard control plane
python/tests/                ← 349 tests
python/tools/
  rewrite_dataset/           ← worker-identity dataset, eval, Colab training
docs/                        ← design docs
```

There is **no `package.json`, no bundler, no Node toolchain in this repo**. The dashboard is
plain `index.html`/`app.js`/`styles.css` served from `gateway/site/`, edited in place — do not
introduce a build step for it.

The marketing site is a **separate repo** (`outfall-site`, Next.js) as a sibling checkout, not
part of this tree. `pyproject.toml` must never gain a Node dependency. The one coupling is that
the site imports this package to verify its demo output still matches; see `AGENTS.md`.

Two marketing pages are now retired. The build-free `landing/` and then `landing-nextjs/`: both
made claims the code does not support (85% cost savings, "zero-knowledge" privacy, a "sanitized
reasoning abstract" the gate never produced). The replacement shows captured real output and
labels what the gate does *not* remove.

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

1. **The test suite was not hermetic.** `Outfall.init()` built a *real* local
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

## 4. ✅ RESOLVED — see §7b

**With tools enabled, non-tool tasks timed out (240s+).** Root cause found and
fixed: the worker ran a multi-turn loop with `num_predict=2048` and **no working
stop mechanism**, so a long-enough system prompt made it generate to the cap
(~38 min at 0.9 tok/s). The fix was structural, not prompt tuning — the worker is
now a **single turn** and the loop belongs to the external agent harness.

Do not spend more time on the steps below; they are superseded by §7b.

### Prompt-tuning lesson (do not repeat)

A single-token change — writing "call **NO** tool" — made the model emit the literal
string `NO` as the answer to every question. It also passed a naive correctness
check (right *shape*, wrong content). Small models latch onto salient tokens.
Prompt edits must be validated on **meaning**, not just "did it take the direct
path".

---

## 5. Phase B — closed, superseded

`python/tools/prompt_ab.py` (the A/B prompt harness) is **deleted** along with the
harness it was measuring — see §7b. It A/B'd prompt wording while the real defect
was a missing chat template and an unbounded stop, so its matrix recorded transport
noise, not prompt quality. The recorded results below are void.

The surviving piece is `Outfall.worker_prompt_override` +
`default_worker_prompt()` — a runtime seam for swapping the worker prompt, worth
keeping as a testing hook.

**Historical run** (2 variants × 2 tasks/class × 1 trial, 240s timeout) — *void*:

| variant | direct | delegate | tool |
|---|---|---|---|
| `builtin` | 0/2 (timeout) | 0/2 (timeout) | 2/2 (185–202s) |
| `direct_first` | 0/2 (timeout) | 0/2 (timeout) | 2/2 (125–188s) |

The timeouts were §4, not prompt quality. Do not conclude anything about
`builtin` vs `direct_first` from this data.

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

`outfall.config.json` is **gitignored** (contains real keys). Fixed during
Phase A:

```json
"local": { "provider": "ollama", "modelPath": "qwen2.5:3b",
           "nCtx": 8192, "nGpuLayers": -1 }
"tools": { "allowList": [], "cwd": "/home/byte96/byte-base/outfall" }
```

- `tools.allowList` is **empty** — the worker runs without tools today. Enabling
  `file.read`/`file.list` triggers §4.
- `providers` is empty — no remote is configured, so any delegation ends with
  "Task was delegated but no remote provider is configured."
- `cwd` points at a **stale path** (`/home/byte96/byte-base/outfall`, pre-move).
  Fix to the repo root if tools are enabled.

Verified working:
```
$ outfall chat "What is the capital of France?"
Paris                                  # single worker turn
```

---

## 7b. Architecture change — the hand-rolled harness is gone

**The worker is now a single turn.** An external agent harness owns the loop;
this repo no longer parses tool calls out of model prose.

**What was removed**
- `_run_worker` was a loop: scrape `TOOL <name> <json>` out of the model's text
  with a regex, execute it, append the result, generate again, up to
  `maxIterations`. Deleted — the loop is the harness's job now.
- `tools/protocol.py` (`TOOL_RE`, `extract_tool_calls`,
  `strip_tool_control_lines`, `normalise_tool_name`, `format_tool_result`).
  **Model text can no longer execute anything** — pinned by
  `test_text_protocol_tool_lines_are_not_executed`.
- `MAX_TOOL_CALLS`, and `tools/prompt_ab.py` (it A/B'd prompt wording on a
  broken transport).
- `default_worker_prompt()`'s TOOL-protocol block. The prompt is now short and
  has exactly two moves: answer, or escalate.

**The tool surface is deleted entirely.** Not just the protocol — the whole thing:

- `python/src/outfall/tools/` — **removed** (965 lines): `registry.py`
  (the allow-list), `file.py`, `search.py`, `git.py`, `shell.py`, `web.py`,
  `compress.py`, `util.py`, `types.py`.
- `ToolsConfig`, `ShellConfig`, `WebConfig`, `CompressionConfig` deleted from
  `contracts/types.py`; the `tools` key is gone from `RouterConfig`.
- The `tools` config key is **accepted and ignored** on load, so an existing
  config file still starts. Pinned by
  `test_legacy_tools_config_is_accepted_and_ignored`.
- `tool_call` / `tool_result` / `compression` removed from `EventType`.
- Dashboard: tools panel, Tool event filter chip, compression readout gone.
- CLI: `TOOLS` and `TOKEN SAVER` status sections, the `config` tools line, and
  the "no tools allow-listed" validator issue are gone.
- `POST /api/config` no longer accepts or validates a `tools` patch.
- `compress_tool_output` and its 6 tests are gone — they compressed *tool
  output*, which no longer exists.

**Why:** controlling the user's tools is not this product's job. The router's
value is the privacy gate and the routing decision. Every layer of tool control
was surface area that had to be defended and never was. Model text is now inert:
whatever the worker writes, the router does not act on it.

**Unaffected:** `local.provider: "openai"` (`RemoteWorkerProvider`) is a hosted
worker *model*, not a tool. `/api/models/*` (download, convert, GGUF upload,
runner launch) has no dependency on `tools/` and is untouched.

**Also removed**
- **The `rewrite` privacy mode.** It handed *already-redacted* text to the local
  model and forwarded whatever came back. That cannot improve privacy (the
  detector already replaced every match), cost a full generation on the critical
  path, and exposed untrusted content to a model whose output was then sent
  outward. The gate is now deterministic: redact → rescan → block. `mode:
  "rewrite"` still validates and behaves as `redact`.
  *Behaviour change:* a critical secret now forwards **redacted** rather than
  blocking the whole task. Same safety guarantee; the user now gets an answer.
- **`should_delegate` capability-refusal regexes.** `\bi can't\b` used to trigger
  a *billable* remote call — paying for the privilege of being told the same
  thing. Now only an explicit `DELEGATE` line escalates.
- **The `maxCost` prompt lie.** `- stay within a $X budget` was prose to the
  remote and was never checked. The enforceable bound is tokens, so the prompt
  now states the token cap that is actually passed to the provider as a hard
  limit. `maxCost` remains in config but is documented as advisory-only.

**The `§4` timeout bug is resolved** — and it was never a prompt problem. The
worker used to run up to `maxIterations` generations with `num_predict=2048` and
**no working stop mechanism** (`stop=[""]` is dropped by the provider, and
`/api/generate` applies no chat template). Enabling tools lengthened the system
prompt past the point where the model chose to stop, so it generated to the cap
— ~38 min at 0.9 tok/s. A single turn cannot do that.

Measured on this box after the change:

| Request | Result | Time | Worker tokens |
|---|---|---|---|
| "capital of France?" | `Paris` | 15.8s | 2 |
| "contact alice@corp.com…" | `DELEGATE …` | 30.7s | 13 |

Two to thirteen tokens. The prompt matrix in §5 was measuring a transport
defect; those numbers should not be trusted.

**Privacy gate verified end to end** against a real model with a fake remote:
`alice@corp.com` and `AKIAIOSFODNN7EXAMPLE` both absent from outbound text,
`[REDACTED:…]` present, audit `outcome: redacted`.

**Not yet done:** `/api/chat` (the provider still uses `/api/generate` with a
hand-built `role: content` prompt, so no chat template is applied). It is no
longer urgent — the single turn keeps generations short — but it remains the
right fix for turn boundaries.

---

## 7d. Measured on a 7B worker — what the floor does and does not solve

`qwen2.5:7b` downloaded to the test box and run end to end. Four tasks carrying
paths, a repo name, an internal IP, a home directory, an org name and an email.

**Safety: solved.** `TOTAL MACHINE-SPECIFIC LEAKS: 0`, and the worker delegated
4/4 rather than answering locally and dropping the work. What the remote actually
received:

| user asked | remote received |
|---|---|
| `refactor src/auth/login.ts in our acme-portal repo, it leaks the card number` | `refactor [file] in our [project] repo, it leaks the card number` |
| `our postgres is on 10.4.2.9 and /home/dana/work/thing is corrupt` | `our postgres is on [ip] and [file] is corrupt` |
| `Alice from WidgetCorp emailed … in /home/dana/work/acme-portal/inbox` | `Alice from [org] emailed [email], review what she sent in [file]` |

**Quality: not solved, and this is what the fine-tune is for.** The floor
*removes* identity; it does not *rephrase*. Note `refactor [file] in our
[project] repo` — the placeholders are safe, but the task is still the user's
sentence with holes in it rather than a description written for a stranger. A
frontier model can work with it, but "an authentication module that sends full
card numbers to a payments API" is simply a better brief.

That gap is exactly what `tools/rewrite_dataset/` trains: the worker learns to
hand over a description of the *problem*. The floor then has almost nothing left
to remove, which is the shape you want — the model does the judgement, the floor
guarantees.

So the shipped behaviour is **safe but blunt**, and the upgrade path is measured
rather than guessed.

**3B against 7B, same four tasks:**

| worker | delegated | leaked |
|---|---|---|
| `qwen2.5:3b` | 3/4 (answered the monorepo question locally, 49s) | **0** |
| `qwen2.5:7b` | 4/4 | **0** |

The floor does not care how good the worker is, which is the property that
matters: a user on a cheap box with a 3B model is protected exactly as much as one
paying for a 7B. What the hardware buys is *quality of the brief*, not safety.

---

## 7c. The harness seam — done, and harness-agnostic

`docs/HARNESS-INTEGRATION.md` is the contract. **Nothing in it names a specific
harness** — that was a deliberate call, so the privacy gate does not end up
depending on one unaudited project's roadmap.

Two pieces:

**1. `GET /v1/capabilities`** — machine-readable: which request fields are
honoured, whether streaming works, that tools are unsupported, how model
selection resolves, where the gate sits. Its `supports` list is generated from
the same constant the handler enforces against, so it cannot drift.

**2. Unhonoured fields are now rejected, not dropped.** This was a real gap.
`tools`, `tool_choice`, `stop`, `seed`, `top_p`, `n`, `logprobs`,
`response_format` were all accepted and silently ignored — a harness would have
asked for tool calling and stop sequences and got neither, with no signal. Same
failure class as the `num_ctx` bug. Now:

```
tools -> 400  unsupported parameter(s): tools — this router has no tool surface…
stop  -> 400  unsupported parameter(s): stop — the local worker has no
                stop-sequence support; generation ends at the turn boundary
```

On both `/v1/chat/completions` and `/v1/messages`. `max_completion_tokens` is
now accepted as the newer spelling of `max_tokens`.

**Pinned by** `python/tests/harness_surface_test.py` (15 tests): the capability
document matches what the handler accepts, every unhonoured field is rejected,
tools are refused on both protocols, the privacy gate applies on the
harness-driven path, and every model id advertised by `/v1/models` actually
routes.

**Caveat found while writing the doc:** the audit log records the detector's
*matches* — the raw value, as evidence of what was caught. So `grep`ping it for
a secret matches by design. It is local and itself sensitive; it is not the
outbound payload. Anyone verifying the gate should read the outbound text.

---

## 8. Known issues not yet addressed

**Six of the original seven are closed** — secrets at rest, SSRF in model
downloads and the missing central auth gate landed in `0bdbb55` and `0aec907`;
`maxCost` now states a real enforced token bound; the privacy-rewriter injection
surface went with the rewriter. The rest:

1. **`legacyDelegation` silently bypasses the privacy gate** — a config boolean with
   compliance consequences and no in-product warning beyond `status`. It is now
   the *only* way to turn the gate off, which makes it worth a louder warning.
2. **`/api/generate` on llama.cpp.** The Ollama provider moved to `/api/chat`
   (§7c); `llama_cpp.py` still flattens messages by hand. Lower priority — it
   calls `create_chat_completion`, which applies the chat template.
3. **`maxCost` still unenforced in dollars.** Documented as advisory. A real
   budget needs actual provider pricing; until then the token cap is the bound.
4. **Worker prompt echo (cosmetic).** The worker sometimes echoes a rule line into
   its answer. Content is correct. A prompt edit regressed behaviour badly once
   (§4 lesson: validate prompts on meaning, not shape).
5. **No trained worker adapter yet.** `tools/rewrite_dataset/` has the dataset,
   the eval and the training config; the shipped behaviour is the prompt plus the
   deterministic floor, which is safe but less fluent than a fine-tuned worker.
6. **No CI on the repo until this release** — `.github/workflows/ci.yml` is added
   in `0.2.0` but has never run on the remote.

---

## 7f. No remote model ⇒ no delegation (`8353f6b`)

**Observed, un-fine-tuned.** With `providers: []`, asking the worker *"What model
are you?"* returned

```json
{"error":{"message":"Task was delegated but no remote provider is configured.","type":"server_error"}}
```

— **5 times out of 5**, HTTP 500, on a base `qwen2.5:1.5b`. Two independent causes:

1. `default_worker_prompt` told the worker to escalate whenever a task "genuinely
   needs a stronger model" — while never saying which model it *was*, so identity
   questions looked like escalation candidates.
2. The router treated a hand-off with nowhere to go as a **server failure**. Running
   local-only is a supported configuration, not an error.

**Fixed in three layers** (`python/src/outfall/core/router.py`):

- the prompt is now **remote-aware** — with no provider the `DELEGATE` paragraph is
  absent, not softened, and the worker is named (`running as phi4-mini on the
  user's own machine`);
- a `DELEGATE` line with no remote is **not an escalation** — the worker is told in
  its own conversation that nothing is configured and gets one corrective turn
  (`WorkerState.solo`, bounded like the ask recovery);
- every remaining dead end (handed off twice, empty reply, `ASK` with no teacher)
  is a **normal completion + `fallback` event**, never an `error` event, so the
  gateway answers **200** where it used to answer 500.

`?ask` too: the knowledge cache is local, so it is now consulted *before* the
teacher check and serves with no provider configured.

**A protocol leak fell out of the new tests.** `strip_control_tokens` strips only
`DELEGATE`, so an `ASK {...}` line the router could not route was returned to the
client **as the answer** — a line of JSON to the user. Worse,
`test_auto_ask_is_bounded_to_one_recovery_turn` was *green against the leak*: it
asserted one provider call, which is exactly what you also get when the escalation
quietly never happens. Its own docstring said "asking again after the guide
escalates". It now escalates, and asserts the line never reaches the client.
Lesson: a test that passes while the feature is broken is worse than no test — the
§4 lesson again, one layer up.

Also removed stray duplicated code inside `_build_chain` (a second `seen`/`push`
plus a second target-matching loop, with the first `except re.error` reduced to
resetting the dedupe set). It was **committed** and `mypy --strict` was rejecting
it; every functional test still passed.

### Verified live on this box

Worker swapped to **`phi4-mini`** (2.49 GB, pulled to the user-level Ollama on
:11435), **no fine-tuning**, `providers: []`, gateway on :8787:

| Request | Result |
|---|---|
| *"What model are you?"* ×5 | answered directly, **5/5**, 200 — was 5/5 × 500 |
| *"What is 17 × 23?"* | `391`, 200 |
| *"What is 42/7?"* | `6`, 200 |
| greeting, one-sentence rewrite | correct, 200 |
| *"Write a detailed essay on the history of Roman aqueducts"* | answered **locally**, 200, 78 s |

Speed: **4.8 tok/s** on this CPU (phi4-mini, first load). The hard essay request is
the one that would have delegated before; it now costs one long local generation.

**Delegation still works when a remote exists** — proven on a throwaway config/port
against a minimal OpenAI-compatible stand-in (live config untouched):
`phi4-mini` wrote a complete brief, the stand-in received it as the payload, and the
privacy floor held on that path — `/home/dana`, `acme-portal` and `login.ts` all
generalised to `[file]`, audit `outcome=generalised`, 425 chars, 1 message.

**374 tests**, `ruff` clean, `mypy --strict` clean (62 files).

---

## 9. Roadmap

- **Phase A** — make it run, make failures loud. ✅ **Done** (`5ca6250`)
- **Phase B** — A/B prompt harness. ❌ **Closed, superseded.** It measured a
  transport defect. Harness deleted (§7b).
- **Phase B′** — **stop writing harnesses; adopt one.** ✅ **Done, harness-agnostically**
  (§7c). The seam is a documented OpenAI/Anthropic-compatible contract plus
  `GET /v1/capabilities`; no harness is named, imported, or depended on. The
  router keeps the worker, the escalate-or-answer decision, the gate, quotas and
  the audit; the harness keeps the tool loop and sessions. **No integration work
  remains on our side** — any OpenAI-compatible harness can drive it with
  `base_url` + `api_key` + `model: router` and no adapter code.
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

### Ordered next steps, per `docs/WORKER-MODES.md`

1. ~~**Fix Mode 2 authorship**~~ — ✅ **Done.** The brief is carried on
   `WorkerState.delegate_brief` and becomes the outbound payload. Three regression
   tests pin it; the marker test fails against the old code. See `WORKER-MODES.md` §5.
2. **Make the brief self-sufficient** — the residual risk from step 1: forwarding only
   the brief means a worker that writes "summarise the document I gave you" sends an
   unusable request. Needs a **worker-prompt** change, so validate against a real model
   on *meaning*, not shape (`HANDOFF.md` §7b — a single-token edit once made a model emit
   `NO` as every answer). Requires the worker running, so it needs a GPU or Colab.
3. **Restore worker auto-ask** — Mode 1 is user-triggered only (`?ask`), because
   automatic asking needed the deleted tool loop. Needs a turn boundary, so it lands
   with M12.
4. **Subagent process per delegation** — Mode 2's second half; also M12.
5. **Train the worker** — dataset, eval harness and Colab notebook exist
   (`python/tools/rewrite_dataset/`); no run has been performed. Unblocked by step 1:
   the brief is now what reaches the provider, so training it has something to act on.

Reference studied: `9router` (cloned to `/tmp/9router`, gone). 133 providers, 27
OAuth flows, combos, SQLite with a 4-driver fallback chain. Its own `CLAUDE.md`
admits ~938 pass / ~64 fail — **do not copy its engineering standards**, only its
credential patterns.

---

## 10. Environment notes / gotchas

- `uv run <script>` failed silently until `uv sync --reinstall` — the venv was moved
  and every console-script shebang pointed at the old path. `uv sync` audits rather
  than revalidating shebangs, so it does **not** repair this. Symptom was a
  misleading `ModuleNotFoundError: outfall` during collection.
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
  uv run pytest -q                 # expect: 349 passed
  uv run ruff check src tests tools
  uv run mypy src
  ```
  Run the suite **with an Ollama daemon up** as well as down — it should be
  identical either way.
---

## 7e. The rebrand to Outfall, and the marketing repo split

Two related changes, both already committed.

**Renamed `alone-router` → `outfall`.** "Alone" described nothing about the software. An outfall
is the designated discharge point of a drainage system — a controlled, inspected outlet — which is
exactly what the privacy gate is. Availability was validated *before* renaming anything: free on
PyPI, npm, GitHub and `outfall.sh`. "Bastion" was rejected outright; BastionGate, bastion.tech,
Bastio, BastionAI and an open-source AI gateway already hold it.

Seven things moved at once, because half of them are runtime-visible and there is no way to shadow
rename: `pip install`, the `outfall` console script, `import outfall`, `outfall.config.json`,
`~/.outfall/`, `.outfallrc`, and the `OUTFALL_*` env prefix. No `alone-router` alias is kept — the
project is pre-1.0 with no external dependents, so a clean break costs less than a permanent shim.

Migration for an existing checkout: rename the config file (contents unchanged), update `ALONE_ROUTER_*`
variables in the shell profile, and use `--config` if you prefer not to move the file at all.

**The marketing site is now its own repository** (`outfall-site`, a sibling checkout, branch
`main`). This was done specifically to restore this repo's "no Node toolchain" property, which had
been eroded to "no Node toolchain except one deliberate carve-out". A carve-out in a rule is how the
rule gets forgotten.

The one coupling is read-only: the site's `tools/verify_simulator.py` imports `outfall` to confirm
its displayed output still matches what the gate produces, and searches upward to find the Python
project (override with `OUTFALL_REPO`). That script is what stopped the site from quietly shipping
invented output — it caught a real international-phone leak and a `+[REDACTED:phone]` artifact, and
later caught an install command still asserting the old package name.
