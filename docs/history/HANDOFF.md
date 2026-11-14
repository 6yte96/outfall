# Development Handoff — outfall

History through **2026-10-29**, written for an agent (or human) picking this up cold.
**For the current state read [`STATUS.md`](../STATUS.md) first**; this document is the
build log underneath it — what was tried, what failed, and why each decision was made.
`AGENTS.md` is the module map.

Everything below was verified by running it. Commands and outputs are real.

> The **TL;DR below is the 2026-10-20 snapshot** (521 tests, 68 source files). It is
> kept as history; current numbers are in [`STATUS.md`](../STATUS.md). §7o is the
> 2026-10-28 permission-boundary work and its real runs.

> **The product picture is `docs/WORKER-MODES.md`** — the two modes, the invariant
> that makes them work, and the Mode 2 authorship bug that was fixed on 2026-10-10
> (§5 there). Read that before §1 here; this document is the build log underneath it.

---

## TL;DR

| Area | State |
|---|---|
| Repo | **Single Python stack.** TS implementation deleted, archived at tag `legacy-ts-final` |
| Tests | **521 passing, ~55s**, hermetic (verified with a live Ollama running *and* with `OUTFALL_OLLAMA_URL` pointed at a dead port — identical) |
| Lint/type | `ruff` clean, `mypy --strict` clean (68 files) |
| Architecture | **Pure router.** No agent loop, no tool executor. An external harness drives it over a documented contract — and now that harness can bring its own tools (§7h) |
| Worker protocol | **Outfall renders, the host completes** (§7i) — `contracts/worker_protocol.py` + `local.provider: "completions"`; a structured `tool_calls` through a codespace host, streamed and not |
| Worker host | **A GitHub Codespace is a runner** (§7j) — `up`/`down`/status/log endpoints, idempotent bootstrap, context read-back; any machine with an authenticated `gh`. `nCtx` defaults to the model's **4096** window: above it llama.cpp switches Phi to its long-rope factors and calls come back as prose (measured, warned in the ledger) |
| Release bar | **37.5 % stock on the host the tune is measured on, 80 % to ship** (§7k) — the dataset carries the four tool turns, rendered by the product's own renderer; stock phi4-mini calls the right tool of six **37.5 %** of the time on llama.cpp over the 16GB codespace the tuned run is scored on (25 % on the old 2-core box, 50 % on Ollama, which is why llama.cpp is where it is measured), and the fine-tune is scored on the same 30 rows. The training run is hermetic by design — weights and tools come from Kaggle mounts, not downloads, so it does not care whether the kernel has a network |
| Harness seam | **Tools relayed, not executed** (§7h). Verified live against DeepSeek Harness through its Python SDK → outfall → phi4-mini on CPU |
| Hardening | **§7g** — gate bypass closed, budgets enforced, remote answers rehydrated, SSE replay + scoped keys, logs rotate |
| Honesty pass | **§7h** — no silent truncation, output caps reported as `length`, 4xx not 5xx for request-shaped problems, local route streams |
| Product works | Yes — `Paris` in ~16s, one worker turn, 2 tokens |
| Previous blocker | **§4 timeout: RESOLVED** (was a missing stop mechanism, not a prompt bug) |
| Hardware ceiling | Test box runs the worker at **~2 tok/s generation, ~9 tok/s prompt eval**. See §6 |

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
runs a frontier model against it (Mode 2; worker authorship fixed 2026-10-10,
see `WORKER-MODES.md` §5).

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
python/tests/                ← 418 tests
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

## 7g. Architecture hardening — the five verified gaps (2026-10-17)

A code-reading pass found five places where shipped behaviour did not match the
architecture the docs described. All are patched, each with tests pinning the new
invariant; 380 → 418 tests. This section supersedes §7's note that `maxCost` is
advisory-only.

**1. `legacyDelegation` no longer bypasses the gate.** It used to skip the whole
gate at two independent call sites (`router.py` delegation + teacher ask). The
flag still parses so working installs keep validating, but it is inert: the only
switch is `privacy.enabled: false`. `/api/status` now carries a computed `gate`
block (`active`, `bypass`, `legacyIgnored`, `warnings`) instead of making the
dashboard infer state from the raw flag, and the old test that pinned
"legacyDelegation is the only way to turn the gate off" now pins the opposite.
The teacher path (`?ask`) is gated by the same rule — teaching is outbound too.

**2. `maxCost` is enforced, not narrated.** `core/policy.py` (pure, no I/O)
converts the dollar bound into a hard output-token cap from the provider's
`pricing` (input cost deducted first); a target whose input alone spends the
budget is skipped with a `budget_skip` event before anything leaves. Failed
attempts accumulate spend, so a fallback chain cannot burn one budget per
failure. No pricing configured ⇒ nothing is claimed (`price_enforced: false`),
the old 4096 ceiling applies, and behaviour is unchanged.

**3. Answers are rehydrated — the gate round-trips.** `privacy/vault.py` is a
per-request, in-memory placeholder map. The generaliser registers every
replacement; the router rehydrates the remote's answer before the client sees it
and the teacher's AID before the worker sees it. Streaming goes through
`RehydratingTap`, which holds back a partial `[…]` (bounded) so a placeholder
split across chunks is never emitted raw. Conservative on ambiguity: two distinct
`[email]`s stay placeholders. Credentials never return — `[REDACTED:…]` is not
registered. The vault is never serialised to events, audit, or the request log;
`delegation_result` deliberately keeps the boundary view.

**4. Durability.** The router keeps a 500-event ring buffer with sequence ids;
`/api/events` labels frames `id:` and replays after `Last-Event-ID` (or
`?since=`), so an EventSource reconnect fills the gap instead of showing a silent
hole. The runner task ledger persists (`~/.outfall/runner-tasks.json`, opt-in
constructor arg the gateway passes) and boots anything unfinished as
`interrupted` instead of vaporising an in-flight download. The request log
actually rotates (checked every 200 records — `rotate()` had no production
caller). The audit log rotates by archiving (`<path>.<timestamp>`, 8 MiB
default): evidence is never trimmed.

**5. Scoped keys.** `ApiKey(token, scopes)` with `llm` (`/v1/*`), `read` (GET
`/api/*`), `control` (everything mutating). Enforced in the single auth
middleware; a valid token reaching outside its surface gets 403 in the caller's
dialect. `--llm-key` hands a third-party client chat+models only; `--api-key`
stays full-scope (back-compat). The route-table guard test now pins the one
`scopes_for` resolution call site.

**Verified.** `418 passed`, `ruff` clean, `mypy --strict` clean (64 files); suite
identical with `OUTFALL_OLLAMA_URL` pointed at a dead port. Live gateway restarted
on `127.0.0.1:8787` (`sk-test`): `/api/status` reports the computed gate block
(and truthfully warns that this config's `privacy.mode: "rewrite"` behaves as
`redact`), and the tailnet URLs (`https://byt-net.tail3d1672.ts.net/`,
`http://100.89.215.103:8787/`) answer 200.

**The vault was proved live end-to-end**, not just in unit tests: a throwaway
config (Ollama-shaped worker stub on :8897, OpenAI-compatible remote stub on
:8898, gateway on :8899) escalated a brief carrying `alice@corp.com`. The stub's
request log shows both remote calls received `draft a note to [email] …` and
never the address; the client (non-stream and stream) received
`To: alice@corp.com`. In the streamed run the tap emitted exactly two deltas —
`"…To: "` then `"alice@corp.com\n\nI quoted alice@corp.com …"` — holding back the
partial `[em` from the first upstream chunk and rehydrating it once `ail]`
arrived: no partial placeholder reached the wire. Audit recorded
`outcome=generalised` (48→41 chars) for both calls.

**Not done, deliberately:** the dashboard SPA is still one `app.js` (~2.3k lines).
Splitting it into ES modules has no DOM-level test harness to catch breakage, so
it would be a refactor, not a fix.

---

## 7h. The agentic relay, and the dsh seam (2026-10-19)

**What was wrong.** `/v1/chat/completions` returned **400 for `tools`**. That was
right when the router executed tools itself and wrong the moment a harness drives
it: every harness with a toolbox sends `tools` on its very first request, so no
agentic harness could use this router at all. §7c called the seam "done,
harness-agnostic"; it was done for prose and closed for tools.

**The relay.** A request carrying `tools` — or tool history (`role: "tool"`, or an
assistant message with `tool_calls`) — is an agentic turn:

- Definitions and conversation go to the model **verbatim**; the harness's system
  prompt is honoured, not wrapped or namespaced, because the harness owns the loop.
- `tool_calls` come back verbatim, `finish_reason: "tool_calls"`; streamed calls
  arrive as one accumulated `delta.tool_calls` with an `index`.
- **Nothing is executed.** `test_tool_lines_in_worker_text_are_inert` still holds;
  the relay moves calls between harness and model and stops there.
- Route: a configured remote if there is one, else the local worker.
  `worker-only` / `local` forces the local route.
- Privacy, two topologies, stated in `WORKER-MODES.md` §7: the **remote** relay
  gates the whole conversation — tool-call arguments included, string leaves
  sanitised without breaking JSON — and rehydrates placeholders in the arguments
  before the harness runs them. The **local** relay applies no gate, because
  nothing leaves the machine.
- `contracts/tool_calls.py` is the single place that knows the wire shape: Ollama
  answers with object arguments and an `index` nested under `function`, OpenAI
  returns string arguments and a sibling `index`. The difference stops there.

**Four honesty fixes the live seam test forced** — each one was a case of the
router saying something it could not back up:

1. **`store` / `stream_options`** were rejected as unknown. Both are honorable:
   nothing is persisted here (`store: true` is refused, with the field named),
   and `include_usage` is satisfied by the usage that already rides the final
   chunk.
2. **No silent truncation.** Ollama drops whatever does not fit `num_ctx`, so a
   turn bigger than the worker's context produced a runaway generation written
   against half-rendered tool schemas. The local relay now refuses the turn —
   **400**, message naming the context and the estimate, `contextTokens` /
   `neededTokens` in the event — and nothing is sent. The gateway honours
   `ChatResult.status`, so a request-shaped problem is a 4xx, not a 500 a harness
   would retry five times.
3. **An output request the window cannot hold is capped, not passed on** — and
   reaching that cap is reported as `finish_reason: "length"` (`stop_reason:
   "max_tokens"` on `/v1/messages`), because "stop" for a truncated answer is a
   lie the harness only discovers much later.
4. **The local route streams.** `on_token` switches the Ollama provider to its
   NDJSON stream, so tokens leave as they are generated. On this CPU box a turn
   takes minutes of prompt-eval silence; dsh's stream idle timeout (5 min) killed
   every attempt of a *buffered* relay.

**Live seam test.** DeepSeek Harness 0.2.1rc2 through its Python SDK
(`deepseek-harness-sdk`, no Node in the product) → `llm-pi-ai` provider pointing
at outfall → phi4-mini on CPU. dsh sends `store: false`,
`stream_options: {include_usage: true}`, `max_completion_tokens: 32768` and its
whole tool surface; outfall relays all of it. Findings, in order of how much they
mattered:

- dsh's stock profile mounts **25 tools, ~26 KB of schemas**. Against the then-4096
  context that was ~10 K tokens of prompt; the runtime truncated it and the worker
  generated prose for 20 minutes. This is what produced fix (2) above.
- With the tool surface narrowed to the six a file-reading agent needs and
  `local.nCtx` at 8192, the same turn is **1450 tokens**: prompt eval ~9 tok/s
  (~2 min), generation ~2 tok/s, streamed to the harness as it is produced.
- **The context a worker needs is set by the harness's tool surface**, not by the
  conversation. A stock dsh profile needs a much bigger window than a 7 GB CPU box
  can host; a narrowed one fits comfortably. That trade is a config decision, and
  the router now states it in numbers instead of hiding it.

Reproduce: `python/tests/harness_surface_test.py` (the relay contract, the guard,
the streaming pins), and the worked example in `HARNESS-INTEGRATION.md` §10.

---

## 7i. The rendering fork: Outfall renders, the host completes (2026-10-19)

**What was wrong.** §7h proved the relay and stopped at the model: the same turn
that the harness sends — tools offered, request answerable only with a call —
came back as **prose** with `tool_calls: null`. It looked like model competence.
It was not. It was the **rendering**, and the evidence is one experiment wide:

| Rendering (raw `/completion`, identical request) | phi4-mini produced |
|---|---|
| tools **bare** inside `<|tool|>` | `[{"name":"get_current_weather","arguments":{"city":"Paris"}}]` — 3/3 at temp 0.7 |
| tools in OpenAI's wrapper shape, as Ollama and llama.cpp both render them | the wrapper mimicked back (`[{"type":…,"function":{…}}]`) or prose |
| prefill `<|assistant|><|tool_call|>` | a correct completion |

Both runtimes wrap definitions as `{"type":"function","function":{…}}` inside
`<|tool|>`, and both **hide generated special tokens from returned text** — so a
runtime-side parser has nothing to read while a runtime-side renderer has already
corrupted the input. Neither chat endpoint returns `tool_calls` for this model.

**The fix — two pieces, one format.**

1. **`contracts/worker_protocol.py`** — `render_worker_prompt()` and
   `parse_worker_reply()`, pure, no I/O. Microsoft's Phi-4 template with one
   correction: the tools block renders **bare**. Tool results render as
   `<|tool|>{result}<|end|>`, matching Ollama's own template for this model; a
   caller that offers tools without a system message gets phi-4's
   `You are a helpful assistant with some tools.` line.
2. **`providers/local/completion_host.py`** (`local.provider: "completions"`) —
   the host is a **completion engine**. Outfall sends the rendered bytes to an
   OpenAI-compatible `/completions` endpoint and parses the reply with the same
   module. Works for a llama.cpp server, vLLM, TGI, a codespace. Chat-shaped hosts
   that template for themselves (`"ollama"`, `"openai"`) stay for other models.

The parser only sees a call when it is the *whole* reply — a tagged span or a bare
JSON array/object (fenced allowed) — and only for a tool the caller offered (plus
tools already called in this conversation, so a harness that omits definitions on
continuation turns still works). All-or-nothing: one bad entry voids the reply. A
model echoing tool *definitions* is answering a question, not calling anything.
Everything else stays prose, so `tool_lines_in_worker_text_are_inert` keeps
holding and the relay never invents a call.

When tools are offered the provider **does not stream**: a call is the whole reply,
so a streamed prefix could be call text, and the harness would receive the JSON as
content *and* as a call. Text turns stream normally.

**Live acceptance (2026-10-19)** — 2-core codespace (`llama.cpp` b11724, phi4-mini
Q4_K_M, tunnel on 18080), `local.provider: "completions"`:

| Turn | Result |
|---|---|
| tools + "weather in Paris, use the tool" | `tool_calls: [get_current_weather {city: Paris}]`, `finish_reason: "tool_calls"`, empty content, 7.2s, 86+22 tokens |
| the same, `stream: true` | one `delta.tool_calls` frame, then `finish_reason: "tool_calls"` — no content duplication |
| follow-up with the tool result in history | prose: "The current weather in Paris is 18 degrees Celsius with clear skies." |
| plain question, no tools | prose: "Paris" |

**Also fixed on the way.** `providers/remote/openai_compat.py` had no explicit
httpx timeout, so the 5s default killed any slow or remote worker as a
`500 ReadTimeout` (a 2-core codespace answering in 7s, this box in 16s) — now
connect/write are bounded and the read phase is the caller's cancel scope. The
config zone (`POST /api/config`) accepts the new provider literal and refuses a
completion host with no `baseUrl`, so the dashboard cannot write a worker with
nowhere to send bytes.

Reproduce: `python/tests/worker_protocol_test.py` (exact prompt bytes),
`completion_host_test.py` (wire bytes == the module's bytes, the no-duplicate
property), `harness_surface_test.py::test_a_completion_host_worker_returns_a_structured_call`
(hermetic end-to-end), plus the config-zone test in `dashboard_test.py`.

---

## 7j. The codespace worker host — and the `gh` quirks that shaped it (2026-10-19)

**What it is.** §7i left the worker running on a codespace that a human had
built by hand. §7j makes that a product feature: any machine with an
authenticated `gh` can now host the worker model in GitHub Codespaces, from the
dashboard or the API. `core/runners/codespace.py` + four `/api/codespace/*`
endpoints. `up` = ensure a codespace (create or reuse) → idempotent bootstrap
over ssh → forward the port → patch `config.local`; `down` = drop the tunnel and,
by default, stop the codespace (that is the thing that bills).

**Measured, not assumed** (gh 2.46, 2026-10-19):

| `gh` behaviour | Consequence in the code |
|---|---|
| `gh cs ssh` returns **0** even when the remote command failed (`exit 3` → 0) | the scripts report their own status: `trap 'rc=$?; echo "OF:EXIT:$rc"' EXIT`, parsed by the runner |
| an **inline** command makes `gh cs ssh` swallow the **first output line** | scripts go in on **stdin** (`bash -s`), never as an inline `bash -lc '…'` |
| `gh cs ssh` to a **stopped** codespace hangs (3 min, no output, exit 0 — no auto-start) | waking one is `POST /user/codespaces/{name}/start`, then poll `GET /user/codespaces/{name}` until `Available` (~10 s warm); there is no `gh cs start` in 2.46 |
| `gh cs delete` prompts; a gateway has no terminal | deletion goes through the REST API |
| `gh cs create` without `-m` fails ("no terminal") | `-m basicLinux32gb` is the default (2 cores, the measured one) |
| `gh cs ports forward <remote>:<local>` — remote **first** (opposite of `ssh -L`) | pinned by a test, because reading it the other way round works right up until it doesn't |

**The bootstrap is one shell script** (rendered, piped to `bash -s`) that:
fetches llama.cpp from a **pinned** release if absent → fetches the GGUF once
(`$HOME` survives stop/start) → writes `run-worker.sh` → **reads the running
server's context back from `/props`** and restarts it when it does not match the
requested one → polls `/health` → exits with the marker. That read-back is not
decoration: a live server with the wrong context answers every request and
silently truncates the ones the router's context guard already allowed.

**What is not delegated to `gh`.** The model URL, the runtime URL, the machine
type, the idle timeout, the context, the ports. Unknown request fields are
**refused** (400), not dropped.

**Testing.** `python/tests/codespace_test.py` (12 tests) puts a fake `gh` on
disk. It records every invocation, keeps a codespace inventory, and *executes
the SSH script locally with `bash`* against loopback stand-ins (a file host for
`curl`, a `llama-server` copy that answers `/health` + `/props`). So the
bootstrap itself is under test — including idempotency (a second `up` reuses the
running server and does not re-download) and the context restart. A hermeticity
guard in the fake (`http_proxy=http://127.0.0.1:1`, `no_proxy=localhost`) makes a
test that forgets to point a URL at the loopback host **fail fast** instead of
quietly downloading 2.4 GB from HuggingFace — learned the hard way, once.

**Live acceptance.** The runner reproduces §7i's rig end to end on a 2-core
codespace: `POST /api/codespace/up` → the tools turn returns
`finish_reason: "tool_calls"` (84+22 tokens), streamed it is a single
`delta.tool_calls` frame with no content duplication, a follow-up carrying the
tool result in history answers in prose, and a plain question answers `Paris`.
`up` again against a warm host takes ~15 s, reuses the running server, and does
not restart it; `down` leaves `gh cs list` at `Shutdown`, the tunnel dead, and no
forward process behind.

**The context cliff — why 4096 is the default.** The first live run of this
runner answered the tools turn in *prose*: the bootstrap had restarted the server
at the requested 8192, where the hand-built one ran 4096. That was not a sampling
accident. Above phi-4-mini's `rope.scaling.original_context_length` llama.cpp
picks the model's **long-rope** factors instead of the short ones
(`llama_model::get_rope_factors`, b11724: "choose long/short freq factors based
on the context size"), i.e. a different positional encoding — and the stock
model stops emitting calls. Measured with identical prompt bytes on the pinned
build and GGUF: n_ctx 4096 → the canonical call 15/15, 4097 → prose 0/3, 8192 →
prose 0/20; through the gateway itself, `tool_calls` at 4096 and prose at 8192.
So the runner's default is `PHI4_MINI_WINDOW = 4096`, a larger `nCtx` is still
allowed (a different GGUF, or a fine-tune trained up there, may be fine) but the
task detail now carries the measurement, and a test pins the default. The whole
detour is in the model, not the router: the same request against local Ollama's
phi4-mini (which defaults to a 4096-ish window) calls 10/10 with the same bytes.

---

## 7k. Tool turns in the dataset — and the number the fine-tune has to beat (2026-10-19)

§7i gave the worker a format of its own, but the training set still spoke the
prompt era: DELEGATE lines, `ASK` envelopes, and no tools anywhere. A fine-tuned
worker trained on those rows would learn identity and privacy and still not know
the one move the harness needs.

> **The rules from everything this section learned** — every trap, its verbatim symptom,
> what it cost, and the probe or helper that now guards it — are in
> [`FAILURES.md`](../FAILURES.md). This section is the narrative; that file is what to read
> before changing the path.

**What the dataset carries now.** `tool_seeds.py` holds the four moves a worker
makes around tools — `tool_call`, `tool_result`, `no_tool_needed`, `tool_absent`
— over `SIX_TOOLS`, a realistic harness surface (read_file, search_repo,
run_command, http_get, list_dir, write_file) whose *five distractors* are what
makes "called the right tool" a real question. The builder ships the rendered
bytes: every tool row stores `render_worker_prompt(messages, tools)` output, so
what the model is trained on is exactly what `local.provider: "completions"`
sends it. The validator re-renders the row and round-trips the target through the
real parser, so a row whose bytes drifted, or whose target calls and then
narrates, fails at build time rather than at inference.

**The evaluator scores three different questions**, because the stock model fails
them differently — and the split is what a fine-tune is judged on:

```
structured_call%   the reply is a call at all (not prose, not call-then-narration)
six_tool_call%     right tool, out of six offered          ← the release bar (>80)
exact_call%        …with the arguments the turn asked for
```

and it can run against the worker's real runtime (`--provider completions`,
llama.cpp) or against local Ollama (`--provider ollama-raw`, `/api/generate` with
`raw: true` — its OpenAI-compatible `/v1/completions` runs the prompt through
Ollama's own template and then appends a *synthesised tool result*, so it is not
a completion host and is never scored as one).

**Stock phi4-mini on this set** (Ollama, raw, 28 rendered rows, temperature 0.1
— that run predates the two `tool_absent` seeds noted above, so treat it as the
pointer it is; the llama.cpp table is the current 30, measured on the runtime the
bar belongs to):

```
tool_call %        27.3      six tool call %   50.0   ← the bar is here
tool_result %     100.0      structured call % 45.5
no tool needed %   66.7      exact call %      27.3
tool absent %      80.0      overall %         60.7   held-out %  50.0
```

The failures are the measured ones, and they are real: `read_file` called and
then *fabricated the file* (`]{"content": "from queue imp…`), `run_command` and
`http_get` did the same with their own outputs, one row invented a `convert_time`
tool that was never offered, and two search calls added `"path": ""` — a call for
the right tool with an argument the turn never asked for. Prose follow-ups after
a tool result are the one thing the stock model already does perfectly (6/6).

The invented tool is what the `tool_absent` kind is for, and one seed was not
enough: **two more joined the set after that run** (`absent-needs-web`,
`absent-needs-shell`), which is why the set is 30 rows now and the tables below
count 30. A worker that answers "no tool here covers that" is the same skill as
one that picks the right tool out of six, seen from the other side.

So the pre-training number is **50 %** on the release metric; the fine-tune has to
clear 80 % with the format, the selection, and the payload — and prose turns have
to *stay* prose, which is the half a format-only fix would break.

**The trainer now trains those bytes.** `worker_train.train()` was reading a row
shape that no longer exists (`row["meta"]["split"]`) and taking its target from
`messages[-1]` — the *user's* turn — so a run would have taught the model to
reproduce its own input. It now takes the prompt from `row["prompt"]` when the row
carries rendered bytes (and the chat template otherwise), supervises
`row["target"]`, and **refuses** a row whose prompt fills the window instead of
silently supervising nothing. Its LoRA targets are asked of the model: Phi ships
fused `qkv_proj`/`gate_up_proj`, where the old Llama-shaped list matched nothing.
Precision is asked of the device as well — a T4/P100 run picks fp16 instead of
silently requesting a bf16 it does not have — and `MODEL_LADDER` gained
`microsoft/Phi-4-mini-instruct`, so a 16GB card tunes the base the worker actually
ships as. `tests/worker_train_test.py` pins the plan-level decisions without a GPU
(the light imports are deferred, so the suite stays hermetic).

**Pre-flight found two silent failures before any GPU was spent.** The check ran
the real `microsoft/Phi-4-mini-instruct` tokenizer over the rendered rows (28 in
the set then, 30 now — the six-tool rows below are unchanged):

- Phi's `eos_token` is `<|endoftext|>` (199999), but every chat turn closes with
  `<|end|>` (200020) — the string `completion_host.STOP_SEQUENCES` stops on. The
  trainer was appending `tok.eos_token`, i.e. teaching a terminator the runtime
  never stops on, so llama.cpp would generate past the turn into the fabricated
  continuation the stock model already produces. It is `TURN_END = "<|end|>"`
  now, with a test that ties it to the host's own stop sequence.
- the six-tool rows measure **524 prompt tokens**, and the plan chose
  `max_length` 512 (10GB card) or 384 (CPU) — both truncate the *tools block
  itself*, so the row supervises a target its own prompt never contained. The
  window is 768 (<16GB, CPU) / 1024 (≥16GB), and `encode()` refuses a row whose
  prompt fills the window instead of silently supervising nothing.

Both would have produced a plausible-looking run: a decreasing loss and an
adapter that answers in the wrong shape at the wrong length. The tokenizer is
also the only place the `pad`/`eos` identity is visible, which is why this check
belongs before the GPU, not after.

**The Kaggle snapshot is `git ls-files` — and 13 of the modules this work added
were untracked**: `worker_protocol.py`, `tool_calls.py`, `codespace.py`,
`completion_host.py`, `policy.py`, `vault.py`, `tool_seeds.py`, their tests, and
`docs/WORKER-CONTRACT.md`. A `publish_dataset.sh` run today would have shipped a
snapshot that cannot even import `outfall.core.worker_train`. They are **staged,
not committed**, and the snapshot was then verified the only way that counts — by
rebuilding the dataset from a staged copy: 464 rows, 120 rendered, the first tool
target correct. A new module is invisible to the Kaggle run until it is in the
index, and that failure lands an hour in on the GPU.

**The kernel's environment has no httpx, and the trainer needed it by accident.**
`cell_00` installs `transformers peft datasets accelerate` on top of Kaggle's
image and nothing else, so that path was replayed in a venv holding exactly those
plus torch: `import outfall.core.worker_train` died on `No module named 'httpx'`
(an eager `runners/__init__` pulling the llama.cpp driver), and `stage_dataset()`
died on the same module through `outfall.privacy.__init__` → `sanitizer` → the
provider registry → `remote.anthropic`. Nothing on the path uses httpx. All three
package inits are lazy now (PEP 562: `runners`, `contracts`, `privacy`) — the
trainer and the wire format import with torch and nothing else — and the property
is pinned by a test that blocks `httpx`/`fastapi`/`uvicorn` in a clean interpreter
and builds the whole dataset there. `pydantic` does stay required: the validator
checks every row against the real privacy detector. Kaggle's image has it — its
own requirements pull `google-genai` and `google-adk`, both pydantic clients.

**The trainer's dependency guard demanded `datasets`**, which nothing on the path
imports (`train()` builds its own torch Dataset). It asks for torch,
transformers and peft only now — the kind of thing that sends a user to install a
package for no reason when the real error is elsewhere.

**The GPU run cannot touch the network, so every input arrives as an artifact.** A
throwaway probe kernel (`byte96/outfall-internet-probe`) settled it: for this
account `enable_internet: "true"` is silently ignored (the phone-verification gate)
and DNS fails for **every** host — huggingface.co, pypi.org, github.com,
kaggle.com — so `pip download` fails too. The v8 run died on exactly that, ten
minutes in, at `AutoTokenizer.from_pretrained`; the first pip step had only *looked*
like it worked, because Kaggle's image already ships transformers and peft. The
kernel fetches nothing now:

- **base weights** come from a Kaggle *Model* mount —
  `kentarctic/phi-4-mini-instruct/transformers/official-from-huggingface/1`, a
  verbatim 7.7GB HF mirror, MIT, marked fine-tunable. The `model_sources` handle
  needs the **version number** as a fifth component; four components are rejected at
  push time. `cell_01` finds the tree by content (`**/config.json` with
  `tokenizer_config.json` beside it), not by a guessed path;
- **the GGUF tools** come from `byte96/outfall-llama-tools`: llama.cpp b11724's
  `convert_hf_to_gguf.py` and `gguf-py/` — vendored exactly where the script's own
  `sys.path.insert(1, …/'gguf-py')` looks for it, so no `pip install gguf` — plus the
  unpacked release archive with `llama-quantize` and its shared libraries. Two upload
  traps: `kaggle datasets create` **skips folders silently** (the first version
  shipped the converter alone), and `--dir-mode tar` on `datasets version` is what
  put the whole tree in — 59 entries under `llama-b11724/`;
- `cell_00` asks `importlib` what is actually missing and installs only that, then
  says plainly when pip cannot help;
- `cell_01` copies the tools into `/kaggle/working` — a read-only mount is not
  somewhere to execute from, and its permissions are not the archive's — following
  symlinks to materialise the libraries, and **runs `llama-quantize --help` before
  training**. An export that cannot run is worth discovering in minute two, not hour
  two.

**Two product changes came out of it, both tested.** `OUTFALL_BASE_MODEL` points
training at a local checkpoint or a mounted model; it is an env var because a
notebook cell cannot pass an argument to `plan_model()`. And `plan_model()` sizes a
local base from its **`config.json`**: a mounted model is a path whose last component
is a version directory, and `…/official-from-huggingface/1` parsed as
`param_b = 1.0` — which flips the learning rate to 5e-5 and the epochs to 4. The
override path would have quietly trained phi4-mini on the half-billion-parameter
recipe, and the run would have finished either way.

**v9 and v10 stopped inside the first minute each, which is the design working.** v9
died on the quantiser:

```
llama-quantize: rc=127 … error while loading shared libraries:
/kaggle/working/tools/llama-b11724/libllama-common.so.0: file too short
```

A Kaggle dataset stores **symlinks as empty files**. The release archive ships
`libllama.so.0 -> libllama.so.0.7.0`; the mount has a 0-byte `libllama.so.0`, and the
loader reads the soname, so it fails on a file that is present and empty. `cell_01`
rebuilds the empty names from the real files beside them and re-runs `--help` *before*
training — the check that caught it, in minute one of a run that would otherwise have
died hours in, at the export.

**And underneath it, the blocker that found itself: the account had no GPU either.**
The same kernel, flagged for a GPU, booted on **4 CPU cores / 31GB** — not a probe
failure, `torch.cuda.is_available()` was False. Kaggle gates GPUs, TPUs *and* the
internet behind phone verification, and `enable_gpu` / `enable_internet` in
`kernel-metadata.json` are silently ignored without it — so the DNS failure and the
CPU-only boot have one cause, not two. A 3.8B base in fp32 on CPU is about a day per
epoch and the plan was happy to start it, so:

- `TrainPlan` carries `params_b` (read from the base's `config.json` when it arrives
  as a path) and `describe()` prints it: which model this is decides whether a run is
  feasible at all, and the planner already knew;
- `plan_model()` says "tens of **hours** per epoch, not tens of minutes" for a ≥1.5B
  base on CPU. The old wording was wrong by two orders of magnitude for this run;
- `cell_01` refuses that combination in the first minute. A small base on CPU stays a
  legitimate run (§7k's ladder exists for it); a GPU-less sandbox is not a reason to
  start a day-long one.

**And then the GPU run found the library trap.** With a T4 and a network it went
through the mount, the rebuilt links, the quantiser probe and the dataset —
`464 examples — 360 train / 104 held-out`, `precision float16` — and died inside
`get_peft_model`:

```
ImportError: Found an incompatible version of torchao. Found version 0.10.0, but
only versions above 0.16.0 are supported
```

peft's LoRA dispatch **raises** on an old torchao instead of skipping the backend, so
even a plain adapter cannot be built, and the image ships 0.10. Removing it is the fix,
not upgrading it: a newer torchao pins a newer torch, and pip would replace Kaggle's
CUDA build with a CPU wheel — a much more expensive failure, an hour later. `cell_00`
removes an old torchao and then *proves* a LoRA builds, on a one-layer model, before
the tokenizer or 7.7GB of weights are touched.

**Then the first backward found that the memory model was wrong.** fp16, batch 2 x 768,
`464 examples`:

```
torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 96.00 MiB. GPU 0 has a
total capacity of 14.56 GiB of which 4.81 MiB is free … 14.33 GiB is allocated
```

The plan had counted the 200k-vocab logits — correctly, ~1.2GB — and not the activations
of an un-checkpointed backward, which is where the rest of the card went. Both changes
belong in the product, not the notebook: `TrainPlan.gradient_checkpointing` is set when
the weights alone (`params_b x 2` bytes) take more than ~45% of the card, `describe()`
prints it, and `train()` enables it together with `enable_input_require_grads()` — with
a frozen base, checkpointing without that call trains the last LoRA layer and leaves the
rest on zero gradients. The kernel also sets
`PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` before torch initialises CUDA,
because the failure was a 96MB request with 4.8MB free: fragmentation, not only capacity.

**And it was still 14.33GB** — checkpointing on, batch 1, `expandable_segments`, the same
number to two decimals. That is the one thing the number does say: the batch is not the
variable. So the trainer started reporting itself, and the next run printed:

```
gpu weights loaded           allocated  7.67GB  peak  7.67GB
trainable       23.1M of 3.86B
gpu after peft (base frozen) allocated  7.76GB  peak  7.76GB
gpu after checkpointing      allocated  7.76GB  peak  7.76GB
```

Weights fp16, base frozen, checkpointing on — and the first backward still asks for
+6.6GB of a 15.6GB card. No batch size or checkpoint setting fixes that, because the
dominant term is the 7.7GB of weights themselves: a 3.8B model beside a 200k-vocabulary
backward does not fit on a T4 in fp16 at *any* batch size.

**So the weights are the thing to shrink.** `TrainPlan.load_in_4bit` is set by the same
rule (weights over ~45% of the card), and `train()` loads an NF4 4-bit base — 2.0GB
instead of 7.7GB — with fp16 compute and fp32 layer norms. Two details matter:

- `prepare_model_for_kbit_training` is **not** used. It casts every fp16 parameter to
  fp32, and a 200k x 3072 `lm_head` puts 2.5GB straight back on the card. The run does
  the two parts it needs — fp32 norms, and input gradients without which a checkpointed
  frozen base passes no gradient to the first LoRA layer — and `get_peft_model` does the
  freezing.
- The export is untouched. `evaluate()` loads the base in fp16 and applies the adapter to
  *that*, so `merge_and_unload()` hands the GGUF converter an fp16 model. Training
  numerics move slightly; the shipped file does not.

**The run that followed trained.** `weights (nf4) 2.89GB`, `trainable 23.1M of 2.25B`,
`checkpointed 33/33 modules`, `trained in 1268s — train loss 3.3714`, and the held-out
report's `never leaks machine` row went **75.0 → 91.7 (+16.7)**. Then it died at the last
step:

```
ModuleNotFoundError: No module named 'conversion'
  File "/kaggle/working/tools/convert_hf_to_gguf.py", line 18
```

The notebook never wrote its output, so the adapter is gone and those scores are a signal
rather than an artifact. That is the cost of the two traps below.

**Trap 8: the release archive ships the script without the package it imports.**
b11724's `convert_hf_to_gguf.py` opens with `from conversion import (...)`; the
`conversion/` package exists in the repository at that tag (103 files, 1.4MB) and not in
the binary release the dataset was built from. Fixed in two places:

- the tools dataset now carries the tree as **one archive** — `tools.zip` holding a single
  `tools/` root — because Kaggle *extracts* an uploaded `*.zip` on ingestion. That keeps
  the layout, and stores the archive's symlinks as real files (so trap 3's 0-byte symlinks
  stop being a hazard, though `cell_01` keeps the repair for the mount's sake);
- `cell_01` runs `convert_hf_to_gguf.py --help` beside the quantiser probe. It imports
  everything before printing usage, so a missing package fails in the first minute instead
  of after the GPU hour.

**Trap 9: `kaggle datasets version` skips directories by default.** It says so once —
`Skipping folder: llama-b11724; use '--dir-mode' to upload folders` — between uploads, so
a `tail` hides it. The version it published held 3 files (5.6KB) instead of 192 (18MB),
and the mount that followed had a converter with no package and no quantiser at all. The
verification that catches this is a **download**, not `datasets files`: that listing is
paginated, and it does not show the contents of an extracted archive.

**Trap 10: the merged directory described its tokenizer wrongly.** The fifth run trained
(`trained in 1307s — train loss 3.3830`, and the same `never leaks machine 75.0 → 91.7`),
passed the converter's `--help` probe, and then the conversion stopped:

```
ValueError: Error: Missing /kaggle/working/worker/merged/tokenizer.model
  File "/kaggle/working/tools/conversion/phi.py", line 59, in set_vocab
```

`conversion/phi.py` takes the byte-level BPE path only when the merged
`tokenizer_config.json` names `GPT2Tokenizer`; anything else sends it looking for a
sentencepiece model. The *base* model's file says `GPT2Tokenizer`. The *merged* one says what
`tok.save_pretrained()` wrote, which is the name of whatever class this transformers uses.
Every file the converter needed was present — the **description** was wrong, which is the
mirror image of trap 8.

`_make_merged_convertible()` now copies the base model's own file over the rewritten one when
the tokenizer is BPE (`tokenizer.json` present, no `tokenizer.model`), `export_gguf()` refuses
*before* the converter if that still is not `GPT2Tokenizer`, and `cell_01` prints both names
in its first minute.

**And a correction to what this section said before.** The fourth run's adapter was not
lost: `kaggle kernels output` on an **errored** version serves `/kaggle/working`, and
`worker/adapter` downloaded intact (103 MB). The retrain was queued on an assumption. What
*was* lost is `eval.json` — the export cell wrote it — so the train cell writes it now, which
is the same lesson as the adapter: write what you have before the step that can fail.

**Publishing has one implementation now, and it verifies positively.**
`kaggle/_publish.sh` holds the create-or-add-a-version decision for both the source
snapshot and the worker; `publish_dataset.sh` keeps its byte-for-byte verify, and
`publish_worker.sh` — added for the artifact the codespace fetches — verifies the way
the codespace will: an **unauthenticated** GET of the GGUF URL, status 200 and a
`content-length` equal to the local file. Two lessons are encoded there rather than in
comments: the helper's success check is *positive* (a success has to say "upload
successful" or "is being created"), because the negative form — "fail if the text
mentions an error" — reads `Metadata file not found: dataset-metadata.json` as a pass
and returns 0 having published nothing; and its collision patterns are exact, because a
bare `title` also matches `Subtitle length must be between 20 and 80 characters` and
sent a validation error down the republish-under-a-fresh-title path. Both were
observed, not imagined. A throwaway dataset (`byte96/outfall-publish-selftest`, one
11-byte file) pins the whole path on the real CLI: create, then version, then an
anonymous fetch of the exact bytes.

**Runbook for the GPU run**, with what each step actually needs (the Kaggle CLI
on this machine is authenticated as `byte96`; **no HF token is needed** — see 3):

0. **the account has to be phone-verified** (kaggle.com/settings → Phone
   Verification). Kaggle gates GPU, TPU and internet behind it and says nothing: a
   GPU-flagged kernel boots on 4 CPU cores and reports no CUDA, which looks exactly
   like a host with no GPU. `cell_01` stops such a run in the first minute now, with
   the size in the message;
1. `kaggle/publish_dataset.sh` — stages the *tracked* files and uploads the
   snapshot. Re-running it is the normal case. `kaggle datasets create` reports a
   collision as **text** ("Dataset creation error: … is already in use by a
   dataset") and still **exits 0**, so the script reads the message, not the status:
   the old `if ! out=$(…)` guard never fired, the run fell through to the verify
   step, and that verify downloaded whatever version was already on Kaggle and
   reported it green. The verify compares **bytes** against the staged tree now —
   71 source files is 71 in *every* version ever published, so a count greened a
   stale snapshot for a day, and it re-checks until the served version matches;
2. `python kaggle/worker_kernel/build.py` regenerates the notebook from
   `cell_0*.py` and pushes it; the kernel then runs to completion on its own
   (plan → dataset → train → export). ~534 steps, a couple of hours on a P100,
   not the 15–40 minutes first estimated. The first minute's log lines decide
   whether it will work at all: `network`, the resolved `base model` mount, the
   rebuilt soname links, `rc=0` from `llama-quantize --help`, and a `device` that is
   not `cpu` for a 3.8B base;
3. host the GGUF where `up` can fetch it. **A public Kaggle dataset needs no
   credentials at all** —
   `https://www.kaggle.com/api/v1/datasets/download/<owner>/<slug>/<file>.gguf`
   serves the raw file anonymously (verified with plain `curl`, no auth, against
   a known public dataset). An HF Hub repo works too
   (`hf upload <user>/<repo> ./outfall-worker-Q4_K_M.gguf`, then
   `https://huggingface.co/<user>/<repo>/resolve/main/outfall-worker-Q4_K_M.gguf`),
   and a GitHub release asset does not: the 2.5GB Q4_K_M is over the 2GB
   per-asset cap. The bootstrap fetches its `modelUrl` with `curl -fSL` and
   registers the file as given, so the URL has to be the raw `.gguf`, not a zip;
4. `POST /api/codespace/up {"modelUrl": …, "modelId": "outfall-worker-Q4_K_M.gguf",
   "machine": "standardLinux32gb"}` — the runner's bootstrap reads `n_ctx` back
   and pins 4096 for phi4-mini (§7j). A *fresh* codespace is needed to change
   machine type, so `down` with delete first if one exists on `basicLinux32gb` —
   and four cores is not only extra RAM: the 2-core box reported
   `n_threads = 1`, which is what made the baseline run slow;
5. score it on the same 30 rows:
   `python -m rewrite_dataset.evaluate --provider completions --base-url
   http://127.0.0.1:<port>/v1 --model <name>`, then read the per-row notes.
   Pass is `six_tool_call%` > 80 with `tool_result%`, `no_tool_needed%` and
   `tool_absent%` unregressed — the fine-tune must not buy calls with prose.

**The export step is the product's, and it fetches nothing.** `export_gguf()`
writes f16 — 7.7GB against the 8–16GB of RAM a worker host has in total, and
about 3× slower to generate from than Q4_K_M — so it now takes
`quantize`/`quantize_bin` and returns the Q4 as `gguf` with the f16 kept beside it
as `f16`; `converter_dir` replaces the `git clone` + `pip install gguf` with a
mounted llama.cpp tree, because the sandbox fails both. The kernel calls exactly
this function, so there is no second copy of the export to drift. `cell_03` then
stages only the adapter, the Q4, the dataset and `eval.json` — ~2.7GB — and
deletes the f16 **and** the merged model; `merged` is deliberately not shipped: it is
reproducible from the adapter plus the base model, and it is 7.7GB (fp16) or ~15GB
(fp32, on a CPU run) of a 20GB output cap that covers `/kaggle/working` as a whole.
A quantise failure is reported on the result and **leaves the f16 in place** — a run
that trained for two hours should not lose its artifact to a missing binary.

**The stock baseline on the *real* runtime is 25 %, not 50 %.** Same rows, same
bytes, `--provider completions` against the codespace llama.cpp host (`n_ctx`
4096, Q4_K_M, temperature 0.1, 30 rendered rows):

| metric | Ollama (`/api/generate` raw) | llama.cpp, 2-core | llama.cpp, 16GB |
|---|---|---|---|
| `six_tool_call%` | 50.0 | 25.0 | **37.5** |
| `structured_call%` | 45.5 | 27.3 | 36.4 |
| `exact_call%` | 27.3 | 18.2 | 18.2 |
| `tool_result%` | 100 | 83.3 | 100 |
| `no_tool_needed%` | 66.7 | 50.0 | 50.0 |
| `tool_absent%` | 80 | 71.4 | 71.4 |
| `overall%` | 60.7 | 50.0 | 53.3 |
| held-out `overall%` | 50 | 55.6 | 55.6 |

Half the Ollama number, on the runtime the fine-tune is judged on — which is the
argument for measuring there and nowhere else: a fine-tune scored on Ollama would
have looked twice as good as it is. The two codespace columns are the *same*
`phi4-mini-Q4_K_M.gguf` on different hardware — the 2-core box reports
`n_threads = 1` and 5.3 tok/s, the 16GB one 2 threads and 8.8 tok/s — so the 12.5
points between them are the part of "the model" that was never the model. The
release bar is the 16GB column, and the tuned worker has to be scored on that host:
otherwise a host-matched comparison would credit the fine-tune for two cores.

The per-row replies name the failure, and it is not "cannot call":

- **six of eleven call rows: the right call, then a fabricated tool result** —
  `[{"name": "read_file", "arguments": {"path": "src/queue/worker.py"}}]{"content": "from queue im…"`.
  The parser is right to refuse it: the move was not the whole reply. This is what
  the terminator fix targets — training now ends the turn with `<|end|>`, the exact
  string the host stops on, so generation is cut *at the call* instead of running
  on into an invented result;
- **two of eleven: prose that announces the call** ("…I will use the 'search_repo'
  function"), including the harness-system-prompt row;
- **one: persona collapse** on the write_file row ("…sophisticated language model.
  I can assist you…");
- **two: correct calls**, one of them held out (`call-read-other-file`), plus one
  extra correct tool with an invented `"path": ""` argument.

So the fine-tune is not teaching a model to call tools from nothing. It is teaching
it to **stop at the call**, to stop narrating, and to leave out arguments the turn
never asked for — which is exactly what the four kinds and the three rates are
shaped for. Worth noting for the bar's honesty: each of those six fabricated-result
replies contains a well-formed call, so a laxer parser would have scored the stock
model far higher and shipped a worker whose tool results are invented.

What the product does with such a reply today: **streams it as the worker's
answer**, fabricated result included. The parser cannot cut it without guessing
where the call ended, and it must not relay the call either — the reply is not the
move. The fine-tune is the fix; until it lands, a worker emitting invented tool
results is indistinguishable from one answering in prose, which is the other
reason the bar is measured per row rather than trusted from a percentage.

**A known gap, deliberately left open:** `kaggle/relay_worker.py` (the Colab
relay) renders with the *model's* chat template, not `render_worker_prompt`. That
was fine while the worker was prompt-driven, but a fine-tuned worker served
through the relay would be answering bytes it was never trained on — the exact
mismatch §7i exists to remove. The codespace runner (completions) is on the right
side of this. Either retire the relay or teach it to accept a rendered prompt;
until then, "Colab-hosted worker" means "not the product's bytes".

**The question the bar answers next.** The agentic route prefers a configured
remote whenever tools are present — `/v1/capabilities.tools.route` says so, and
that preference exists for one reason: the stock worker could not call tools
reliably enough to be trusted with the loop. A worker that clears 80 % on the
six-tool surface inverts it: the local route becomes the cheap, private one. That
flip is a product decision and it waits for the measurement — pass → local first,
miss → keep the remote preference and say why.

Next: that run, then the bar on the codespace — ≥80 % `six_tool_call%` with the
prose turns still prose.

---

## 7l. The brief that could not travel — and the one-line protocol (2026-10-22)

Phase 4's headline item, open since the authorship fix in `WORKER-MODES.md` §5.

**The defect.** `_delegate` sends the worker's brief and nothing else. A brief that
points at material still on this machine — "summarise the document I gave you" — is a
request the external model cannot act on, and **nothing fails**: the provider is
called, billed, and answers about a document it never saw. There is no error, no
event, no number that moves.

**Why it stayed open.** The documented fix was to reinforce the worker prompt, and
per §7b a prompt change has to be validated against a real model on *meaning* — so
the task inherited "needs a GPU" and sat there. The framing was the blocker, not the
hardware. Self-sufficiency is the same shape of claim as generalisation, and nobody
left generalisation to the prompt: `privacy/generalise.py` is a floor under it,
because a property that only holds when the model cooperates is not a property.
`core/brief.py` is that answer, applied to the same problem, and it needs no
inference at all.

**What the work found.** A `DELEGATE` brief is **one line by construction** —
`decision.extract_delegate_reason` matches `(.+)$` under `re.MULTILINE`, so
everything after the first newline is discarded. A worker therefore *cannot* paste a
multi-line document into its brief however it is instructed, which was discovered by
writing a corrective nudge that asked it to and watching the retry's document vanish.
That reorders the whole repair:

- **material in the conversation** → the router attaches it under the brief. No
  corrective turn: the protocol, not the model, is what made the brief incomplete, so
  there is nothing to ask the worker for.
- **nothing to attach** → one corrective turn, bounded like `state.solo` and
  `state.asked`. Short content does fit on one line, so here the worker is the only
  repair — and the nudge offers it the other move, which it may take.

The brief stays first and stays the request; only the material it pointed at travels
with it. The caller's other turns and the harness's system prompt still do not, which
is the line between repairing a brief and reverting to forwarding the conversation —
the bug §5 exists to document. (A relay turn is separate: it sends the worker prompt
in place of the harness's system prompt, exactly as the worker host requires.) The
gate runs over the result either way.

**One trap worth recording.** A corrective turn is appended as a `user` message,
because that is where the worker decides. `brief_nudge()` is several hundred
characters, so on the second pass it qualified as *material* — the largest payload in
a short conversation — and would have been attached to the outbound request: the
router's own instructions mailed to a frontier model as the document to summarise.
Hence `payload_of(messages, exclude)` and
`brief_test.py::test_router_injected_text_is_never_material`, which asserts the nudge
is still long enough for the test to mean something.

**Verified.** 46 tests in `tests/brief_test.py`; the six router-level ones were
re-run against the pre-repair behaviour and all six fail. `R34` in
[`FINE-TUNE-RULES.md`](../FINE-TUNE-RULES.md) makes the same check a build-time gate on
the dataset — a label that needs the repair would train the worker to rely on it —
and all 20 existing seed briefs already pass it.

**Not claimed.** Per `R30` this is a mechanism, not a measured improvement. The
detector is a heuristic over English phrasing; the worker prompt was not touched. The
measurement that would close the prompt-side half is the `brief_incomplete` rate
against a tuned worker, which is now collectable because the event exists.

---

## 7m. The Colab trip — four bugs in ten minutes, three fixed (2026-10-22)

Phase 2's measurement had been "blocked on the VPS" for days. It was not: the
block was that **this box cannot run an upstream llama.cpp build at all** (Ivy
Bridge, no AVX2/FMA), so every code path downstream of acquisition had never
executed anywhere. A free Colab T4 — `Tesla T4, 15360 MiB · avx2+fma · 2 cores`,
driven through the `colab` CLI — executed them for the first time and broke on
each one in turn.

**The repo is private**, so the VM got its source by upload rather than `git
clone`: a GitHub token on a disposable VM is not a trade worth making for a
convenience.

### 1. Every GPU machine downloaded NVIDIA's CUDA runtime instead of llama.cpp

```
  [1/3] llama-server
         100%  566 MB
  ✗ cudart-llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz unpacked but
    contains no llama-server
```

The release ships `cudart-llama-…-bin-ubuntu-cuda-12.8-x64.tar.gz` beside
`llama-…-bin-ubuntu-cuda-12.8-x64.tar.gz`. Identical tails; the cudart archive
is NVIDIA's redistributable runtime, sorts first, and holds no server. Windows
had the same trap. Every pattern is now anchored on `^llama-…-bin-`.

The unpack check caught it — the design working — but acquisition could never
succeed on a CUDA box. **The suite was green because the fixture was
synthetic**: `ASSETS` had no `cudart-` entry. The real 36-asset listing of
`b11724` is now a fixture and the tests assert no target of any shape can be
handed a `cudart-` archive. A listing that resembles reality is not reality
(**R25**).

### 2. `outfall init` was the only thing that could see its own work

It acquires a binary, proves it with `--version` and a one-token completion, and
adopts it by calling `use_binary()` on its *own* runner instance — so that
knowledge lived in one process. A gateway started afterwards checked
`OUTFALL_LLAMACPP_BIN` and PATH, found neither, and answered a dashboard launch
with *"no llama-server binary — … or run `outfall init` to fetch the pinned
build"* to a user who had just run exactly that, on a machine where a proved
binary sat in the cache. `LlamaCppRunner.binary` now falls back to
`llama_release.runtime_dir()`, last, so an explicit choice still wins.

### 3. The worker was saved as a 64-character hash

```
ok   /root/.outfall/models/a76437bf7f769e2366be97a14d1fdd2163f5a49838764ea6834e427102b3ffa0.gguf
```

Hugging Face resolves a `.gguf` link to a CDN path whose basename is the blob's
SHA-256, and the destination was computed from the *final* hop. The config, the
model library and every log line showed hex where a name belongs. Named from the
requested URL now — which is also the safer rule: a redirect should not choose a
filename on this disk.

### 4. **Open.** A CUDA machine serves the worker on its CPU, silently

With acquisition fixed, `init` completed: 165 MB CUDA build, proved, 2.4 GB
GGUF, server started, token produced, config written. Then the baseline arm ran
for twenty-five minutes without finishing, and the server log said why:

```
cmn init: llama threadpool init, n_threads = 1
slot print_timing: prompt eval time = 38845.36 ms / 466 tokens (12.00 t/s)
slot print_timing:        eval time = 53078.11 ms / 145 tokens ( 2.71 t/s)
```

2.7 tokens per second on a T4, and **no CUDA line anywhere in the log**. Cause,
proved on the box:

```
$ ldd libggml-cuda.so | grep 'not found'
        libcudart.so.12 => not found
        libcublas.so.12 => not found
$ ./llama-server --list-devices
Available devices:
  (none)
$ LD_LIBRARY_PATH=<cudart dir> ./llama-server --list-devices
Available devices:
  CUDA0: Tesla T4 (14912 MiB, 14807 MiB free)
```

So the CUDA build genuinely needs the companion archive from finding 1 — not as
the build, but *beside* it. Without it `dlopen` of the CUDA backend fails and
llama.cpp falls back to CPU **with no error at any level**: the process starts,
binds, answers, and generates. It passes `classify_smoke` (the binary runs) and
`probe_completion` (it produces a token), because both are true.

That is the lesson worth more than the fix: **our gate proves liveness, not
capability.** The same shape as the silently-ignored Kaggle GPU flag in
[`FAILURES.md`](../FAILURES.md) — a flag accepted, ignored, and reported as success.
`--list-devices` answers the real question, and the fix is both halves: fetch the
cudart companion on the CUDA path, and require the device the chosen asset
implies before adopting the binary (**R23**).

The measurement was **not taken**. Scoring 30 rows at 2.7 t/s would have
produced a number describing an accidental CPU runtime, which is not the runtime
the bar is set on (**R29**), so `STATUS.md` still says 37.5.

### A hypothesis this turned up, untested

The build tree carries per-microarchitecture CPU backends —
`libggml-cpu-ivybridge.so`, `-sandybridge`, `-haswell`, `-sse42`, `-skylakex`,
`-x64`, and more. `unsupported_reason()` refuses to download on any x64 CPU
without AVX2 because "a downloaded binary would die with SIGILL on its first
kernel". That may simply no longer be true: llama.cpp dispatches to a matching
CPU backend, and *ivybridge is this machine*. If it holds, the refusal is wrong,
local development stops needing a cloud box, and the check should test the
binary rather than predict from CPU flags — the smoke gate exists for exactly
that kind of question. Ten minutes to settle: download the pinned CPU archive
here and run `--list-devices`.

### What the trip cost and bought

Four round trips to the cloud, three commits, and a corrected runbook
([`COLAB-MEASURE.md`](COLAB-MEASURE.md)) whose first draft was wrong in six
places — the uv install path, the config location, the port, the clone, the
process-reaping, and the timings. Every one of those was a thing this page would
otherwise have asserted without checking.

---

## 7n. The accelerator gate, and a refusal that was no longer true (2026-10-24)

§7m ended with two open questions. Both are settled.

### The CUDA fallback is fixed, in two halves

**Fetch the runtime.** `choose_companion_asset()` resolves `cudart-llama-…` from
the same release listing, matched on the shared `bin-…` tail — Linux keeps the
build id in the companion's name, Windows drops it, so matching whole names
would miss one of them.

**Install it where the loader looks.** Both archives wrap their files in their
own top-level directory, and `libggml-cuda.so` has RUNPATH `$ORIGIN`. Extracting
the companion beside the build therefore leaves `libcudart.so.12` in a *sibling*
of the backend, which the loader does not search — the T4 had needed an explicit
`LD_LIBRARY_PATH` for exactly that reason. `install_companion()` moves the
libraries into the directory holding `libggml-cuda.so` and the executable, so
nothing at launch depends on an environment variable. It moves rather than
copies because the companion is 566 MB: the first real run filled a 3.6 GB tmpfs
by extracting and copying it at the same time.

**Ask the runtime.** `probe_accelerator()` runs `--list-devices` after the smoke
test. An accelerated build that sees no device of its kind is refused, with the
CPU fallback and the cudart archive named. A cached CUDA tree is recognised from
`libggml-cuda.so`, so the tree a failed run leaves behind is re-proved — and
repaired through the download path — rather than adopted on `--version` alone.
`outfall init` prints the accepted device on its `dev` line, which is the line
to read before taking any measurement.

### What was verified, and what was not

Against the real `b11724` assets on this box (no NVIDIA GPU):

```
$ ldd libggml-cuda.so | grep -E 'cudart|cublas|libcuda'
        libcudart.so.12   => /…/llama-b11724/libcudart.so.12
        libcublas.so.12   => /…/llama-b11724/libcublas.so.12
        libcublasLt.so.12 => /…/llama-b11724/libcublasLt.so.12
        libcuda.so.1      => not found

$ llama-server --list-devices
Available devices:
  (none)
```

The product's own `acquire()` downloaded the build (165 MB) and the companion
(566 MB), installed the libraries, and then **refused** the build — correctly,
because there is no driver here. Only `libcuda.so.1` is missing, and a T4
supplies it. The remaining unknown is therefore narrow: that `--list-devices`
prints `CUDA0: Tesla T4` once the driver is present. That is the first check of
the measurement run, not an assumption.

### The AVX2 refusal was obsolete

`unsupported_reason()` refused every x64 CPU without AVX2, and this box is Ivy
Bridge. The pinned CPU archive ran here:

```
$ ./llama-server --version
version: 0.7.0-dev (build 11724, commit 99db719bd)
$ ./llama-server -m stories260K.gguf --port 8891 -c 128 -n 1
{"choices":[{"text":",", …}]}
```

llama.cpp now ships `libggml-cpu-ivybridge.so` and friends and dispatches at
runtime. Predicting SIGILL from `/proc/cpuinfo` refused a download that works, so
that branch is gone: `smoke_test` is the check, and it classifies a real SIGILL.
The cost of being wrong moved from "refuse a working machine" to "one 100 MB
download that fails loudly at the gate", which is the right side of that trade.

The suite grew from 782 to 803 tests: companion matching (including the Windows
name without a build id), device parsing, the refusal message, installing beside
the backend, and five end-to-end acquisition paths — fetch-on-fallback,
skip-when-present, refuse-when-still-absent, repair-a-bad-cache and
reuse-a-good-cache.

---

## 8. Known issues not yet addressed

**All of the original seven are closed.** Secrets at rest, SSRF in model downloads
and the missing central auth gate landed in `0bdbb55`/`0aec907`; the
privacy-rewriter injection surface went with the rewriter; `legacyDelegation` and
the unenforced `maxCost` are closed in §7g. What remains:

1. **`/api/generate` on llama.cpp.** The Ollama provider moved to `/api/chat`
   (§7c); `llama_cpp.py` still flattens messages by hand. Lower priority — it
   calls `create_chat_completion`, which applies the chat template.
2. **Worker prompt echo (cosmetic).** The worker sometimes echoes a rule line into
   its answer. Content is correct. A prompt edit regressed behaviour badly once
   (§4 lesson: validate prompts on meaning, not shape).
3. **No trained worker adapter yet.** `tools/rewrite_dataset/` has the dataset,
   the eval and the training config; the shipped behaviour is the prompt plus the
   deterministic floor, which is safe but less fluent than a fine-tuned worker.
   The runtime half is in place as of §7i (Outfall renders, the host completes,
   the parser is strict), so what the fine-tune has to teach is narrower than it
   was: the format is fixed and pinned by tests.
4. **No CI on the repo until this release** — `.github/workflows/ci.yml` is added
   in `0.2.0` but has never run on the remote. The suite is hermetic, so the
   remote run should be boring.
5. **Dashboard SPA is a single file.** Splitting it is a refactor waiting for a
   DOM-level test harness; see §7g "Not done, deliberately".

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
- **Phase B″** — **agentic relay.** ✅ **Done** (§7h). A harness may now bring its
  tools: definitions are relayed verbatim, `tool_calls` come back verbatim,
  nothing executes here. Verified against DeepSeek Harness through its Python
  SDK on this box. The live test also produced the honesty pass (context guard,
  `length` finish reason, 4xx for request-shaped problems, local streaming).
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
2. ~~**Make the brief self-sufficient**~~ — ✅ **Done, see §7l.** Not as planned: the
   plan was a worker-prompt change needing a GPU to validate, and that framing is what
   kept it open. `core/brief.py` checks self-sufficiency deterministically and repairs
   it without a model, the way `privacy/generalise.py` is a floor under the prompt's
   request to generalise. The prompt wording was left alone deliberately.
3. **Restore worker auto-ask** — Mode 1 is user-triggered only (`?ask`), because
   automatic asking needed the deleted tool loop. Needs a turn boundary, so it lands
   with M12.
4. **Subagent process per delegation** — Mode 2's second half; also M12.
5. **Train the worker** — dataset, eval harness and Colab notebook exist
   (`python/tools/rewrite_dataset/`); no run has been performed. Unblocked by step 1:
   the brief is now what reaches the provider, so training it has something to act on. **This is the current phase** — and the dsh smoke test (§7h) sharpened the
   target: with a harness in front, the worker's job is to *act* (a well-formed
   `tool_calls` entry, or an answer), which means the dataset needs tool-call
   trajectories alongside the escalate-or-answer decision. **The runtime half of that
   target is now done (§7i): Outfall renders the worker prompt and parses the reply,
   the host is a completion engine, and a structured `tool_calls` comes back through
   a codespace host. What remains is teaching it** — the four tools-shaped dataset
   kinds, the extended eval, and the phi4-mini v2 run.
6. ~~**Worker host plugin**~~ — ✅ **Done (§7j).** `core/runners/codespace.py` +
   `/api/codespace/up|down|log`, 12 hermetic tests against a fake `gh`, and the
   bootstrap §7i proved by hand is now the one the product runs. It serves the
   worker from any machine with an authenticated `gh`, and `up` is idempotent
   (a second call reuses the codespace *and* the running server). What it does
   not do yet: the dashboard has no panel for it (the endpoints are the
   contract), and Colab/Kaggle are still manual.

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
  uv run pytest -q                 # expect: 418 passed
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

---

## 7o. The permission boundary — authorship was not enough (2026-10-28)

§5 fixed *who* writes the outbound text. It did not bound *how much* of the private
task that text may be, and it did not cover the harness path at all. Two holes
remained:

1. **The worker could echo the whole task.** A `DELEGATE` line that restated the
   user's request satisfied "the worker wrote it" while handing the specialist
   everything. The gate would redact recognised patterns and still forward the
   prose.
2. **A tool turn sent the whole conversation.** `_relay_remote` passed the harness's
   system prompt, full history and tool results to a remote. That is the raw private
   task, not a worker-authored handover — the exact thing the product says never
   leaves.

The fix is a deterministic ceiling, not a better prompt:

- **`core/handover.py`** refuses empty, whole-task (exact copy, containment, or a
  light reword that keeps ≥ 90 % of the words at ≥ 80 % of the length) and
  over-4,000-char handovers. Attachments are capped at a quarter of the private
  context and 4,000 chars total; below 200 chars they are noise and are not
  attached. One bounded corrective turn, then the task stays.
- **`privacy/crossing.py`** writes an owner-only, append-only `prepared` record with
  the exact sanitized payload *before* the provider call, then a `result` record.
  An unwritable ledger blocks the crossing. This is what lets the record alone
  answer "what left, exactly, and why?" — the audit log deliberately keeps
  fingerprints, not values.
- **Private tasks** (`x-outfall-private: true`, `{"outfall": {"private": true}}`,
  or `privacy.defaultPrivate`) never call the sanitizer, the teacher or a provider,
  even when the worker fails. A refused crossing returns a normal completion plus a
  `crossing_skipped`/`fallback` event, not a 500.
- **Remote tool relay was retired.** A tools request is the harness's conversation;
  there is no thin handover to send, so it runs on the local worker. An explicit
  remote tools target is a 400. Local tool calls still reach the harness
  byte-for-byte.

### The real runs

One delegated run on a 4-core CPU box, phi4-mini Q4_K_M via llama.cpp `b11724`, a
free OpenRouter model, and a 4,574-character synthetic incident dossier:

| measure | value |
|---|---|
| worker's handover | 432 chars |
| kept fraction | **0.905553 — 90.56 % stayed local** |
| tokens, thin vs full send | 256 vs 1,292 (**80.2 % fewer**) |
| cost, thin vs full send | $0.001664 vs $0.0017676 (stand-in pricing) |
| remote latency / total wall | 85,147 ms / 120.73 s |
| privacy gate | `pass`, 0 hits |
| crossing ledger | prepared + result, both `ok: true` |

A worker-only run (`providers: []`) and the same worker inside `bwrap
--unshare-net` both answered `391` with `crossed: false` and **never created the
ledger file**. A private run of the same 4,574-char task, with OpenRouter
configured, left the ledger at 2 records before and 2 after. The full method,
caveats and exact numbers are in [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md).

### What it cost and taught

- **The suite was not hermetic enough.** Running `outfall init` for the demo wrote a
  cached runtime; the next suite run read it. `tests/conftest.py` now points
  `OUTFALL_RUNTIME_DIR` and `OUTFALL_MODELS_DIR` at `tmp_path` for every test.
- **The cost comparison is honest only with caveats.** The free model has no paid
  credits, so the dollars are configured arithmetic. The 4,092-token answer
  dominates both columns; the input not sent is the 1,036-token difference. Do not
  quote the 5.9 % cost delta as the product's value — quote the kept fraction and
  the exact payload in the ledger.
- **"Worker-authored" is not a permission model.** A worker can author a leak. The
  ceiling has to be deterministic and it has to sit under the prompt, the same way
  `privacy/generalise.py` sits under the worker's request to generalise.
- **A tool turn has no author to trust.** The harness wrote the conversation, not
  the worker. There is no thin handover to send, so the only safe route is local.
  Retiring the remote relay removed a whole class of "the gate covers it" claims
  that were never true.

The suite is **816 passing**; `ruff` and `mypy --strict` are clean. The three
commits are `251eab8` (boundary), `5dfb8c1` (docs/capabilities) and `f5810fd`
(test isolation), on `architecture` above `one-runner-llamacpp`.
