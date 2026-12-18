# AGENTS.md — outfall codebase map

Quick orientation for coding agents. **Read this before exploring.** Most questions are
answered here; only dig into files when a task requires detail.

> **Start with [`docs/STATUS.md`](docs/STATUS.md).** It is the current state: what the
> product is, what is verified, the two numbers that decide the next step, and what to
> do in order. This file is the *map*; STATUS is the *state*.
>
> **All current docs are indexed in [`docs/README.md`](docs/README.md).** Superseded
> pages (build log, old roadmap, migration map, released changelog, earlier demos) live
> in `docs/history/` and are not maintained.

---

## What this project is

A local-first AI agent: a small worker model answers every request first, and only delegates
hard work to frontier LLMs — through a privacy gate that redacts outbound conversations and
audits everything. The agent loop and tool calls come from the harness that drives this router,
so the router relays tools but never executes one. Ships as a library, an
OpenAI/Anthropic-compatible gateway, a CLI, and a dashboard control plane.

## Stack — one language, no exceptions

**The product is a pure Python project.** Everything that ships to users — gateway, router, CLI,
and the bundled dashboard SPA — lives under `python/`. There is no TypeScript, no bundler, and no
Node toolchain in the product.

| Path | What it is |
|---|---|
| `python/src/outfall/` | **The entire implementation.** FastAPI gateway, asyncio router, pydantic contracts, privacy gate, CLI, and the bundled vanilla-JS dashboard. |
| `python/tests/` | 1014 pytest tests. |
| `python/src/outfall/gateway/site/` | The dashboard SPA — plain `index.html` / `app.js` / `styles.css` served as static assets. **No build step**; edit in place. |
| `docs/` | Current design docs, indexed by `docs/README.md`. **`WHAT-IS-OUTFALL.md` is the plain-language product story** (what it is, what it does, outcomes, why); **`WORKER-MODES.md` is the two-mode detail** — the invariant and the delegation-authorship fix. Superseded pages are in `docs/history/` (not maintained). |

**This repository is pure Python.** There is no `package.json`, no bundler, and no Node toolchain.

### The marketing site lives in its own repo

The marketing site is a separate Next.js repository (`outfall-site`, a sibling checkout). It is
deliberately not in this tree, so the wheel stays installable with `uv` alone and the product keeps
no build step. Do not add a Node project here; if you need one for the dashboard, add it to the
Python project on purpose.

One coupling remains, and it is read-only: the site's `tools/verify_simulator.py` imports this
package to check that its displayed output still matches. That is the site's problem to solve — do
not point this repo at it.

### Keeping the marketing page honest

The marketing site claims its simulator output is real. That claim decays silently: change a
pattern in `privacy/generalise.py` and the page starts lying with nothing failing. The site owns a
tripwire for this that re-derives every displayed string from the actual privacy code and exits
non-zero on drift — run it there after any change to `privacy/`. If you change a pattern and the
page's copy needs to move with it, that is a bug in the other repo, not a reason to pull it back.

### History (for context only — do not resurrect this)

The TypeScript implementation (`src/`, `dashboard/`, `scripts/`, `bin/`, `package.json`,
`bun.lock`, `tsconfig.json`, `vitest.config.ts` — 90 files) was **deleted** once the Python
port reached parity. It is preserved permanently at git tag **`legacy-ts-final`**, and the
predecessor TypeScript project `6yte96/alone` is archived on GitHub.

Older docs in `docs/history/` still cite `src/core/decision.ts` etc. — those are *historical
mapping rows*, not live file paths. Map them to `python/src/outfall/...`.

Do not reintroduce a second language. If you need a bundler for the dashboard, add one to the
Python project deliberately.

## Verifying your work

```bash
cd python
uv run pytest              # 1014 passed
uv run ruff check src tests
uv run mypy src            # strict
```

All three must be green before you call anything done. The suite is hermetic — no
network, no daemon, no GitHub: it builds its own archives and runs its own fake
binaries, so the result does not depend on what is installed on the machine.

## Request flow (the heart)

```
POST /v1/chat/completions, /v1/responses, or /v1/messages
  → gateway/openai.py, responses.py, or anthropic.py
                                          (parse, auth, SSE; each wire shape
                                           normalized to ChatMessage + calls)
  → gateway/resolve.py                   (model field → target: router|worker|provider)
  → core/router.py  → chat_messages()
       request carries tools / tool history  → local relay (harness owns the loop)
         → core/context_pack.py builds the turn: current-state block,
           bounded caller instructions, compacted history/tool results,
           compacted (and only if needed, narrowed) tool surface
         → worker only — the harness conversation is the private task and is
           never what crosses; a stuck worker may borrow a *plan* with a
           worker-authored brief (unless the caller chose `model: local`)
         → core/tool_plan.py decides the control flow:
             tool_calls → relay to the harness; nothing executed
             DELEGATE <brief> → gate + ledger → remote plan (brief only)
                                → local worker retry → tool_calls/text
       worker answers directly                    → streamed back to the client
       worker emits DELEGATE <reason>
         → privacy/ (detector + sanitizer) redacts/rescans outbound context
         → providers/registry.py picks remote provider (quota check, failover;
           the chain is ordered by the task's fit against model profiles)
         → remote API call (hard token cap) → DelegationResult → back to client
  → streamed SSE back to the client
```

The worker takes a **single turn**. Tool invocation and the agent loop belong to
the external harness driving this router — the router never executes a tool call
it found in model text, and in a tool turn it only moves tool calls between the
harness and the **local** worker. A tool turn sends the harness conversation
nowhere. A stuck worker may borrow a *plan* with a brief it authored (gate +
ledger); `model: "local"` disables even that.

Every step emits a `RouterEvent` (see `contracts/types.py`, `protocol.py`): `request`
(a start/end pair sharing a `taskId`, whose end names the path the turn took), `ask_sent`,
`delegation_sent`, `privacy_sanitized`, `fallback`, `brief_incomplete`, `context_compacted`, `error`, … These feed
`/api/events` (SSE) and the dashboard: the Overview request diagram is driven by the
`request` pair, so it runs on real traffic rather than a timer.

After a delegated answer, `delegation.handback: true` (off by default) gives the worker one
short turn to read the specialist's answer back, appended under `**Worker's read**`. The
remote text is never rewritten; usage logs one `request` row per turn beside the per-call rows.

**Delegation needs the worker's line.** Three bounded nudges ask for it — a refusal, a
build task answered in a few lines (`core/task_shape.py`), and a failed tool result in a
relay turn. A nudge is one extra local turn and a prompt line; it never calls a remote
itself, so the worker still authors the brief.

## Python module map (`python/src/outfall/`)

| Path | Responsibility |
|---|---|
| `contracts/types.py` | All pydantic models: `RouterConfig`, `Delegation`, `DelegationResult`, `RouterEvent`, `DelegationTarget`, `PrivacyConfig`, `LocalModelConfig`, … |
| `protocol.py` | Event creation helper. |
| `core/decision.py` | **Pure** routing decisions — `DELEGATE`/`ASK` parsing. No I/O, trivially testable. |
| `core/handover.py` | **Pure** permission ceiling on the outbound text: empty, whole-task and >4,000-char handovers are refused; attachments are capped at 25% of the private context. One corrective turn, then the task stays. |
| `core/brief.py` | **Pure** check on whether a delegation brief can stand on its own at the far end — does it point at material ("the document I gave you") it did not carry? A `DELEGATE` line is one line, so a worker cannot paste a document into it: the router attaches the material instead, and only a brief with nothing to attach earns the worker a corrective turn. The floor under the prompt's request for a self-sufficient brief, the way `privacy/generalise.py` is the floor under its request to generalise. `docs/WORKER-MODES.md` §5. |
| `contracts/tool_calls.py` | The one place that knows the OpenAI tool-call shape: normalization, serialization and the argument-key diff used when the gate rewrites calls. |
| `contracts/decision_record.py` | **Pure** shadow-telemetry record (`DecisionRecord`, `ComplexityEstimate`, `DeclaredAssessment`). Carries signals and counts only — never task text — so the log cannot become a second copy of the conversation. |
| `contracts/tool_grammar.py` | **Pure** GBNF generator — constrains a tools turn so a malformed call cannot be sampled (terminal call, offered tool names only, schema-derived argument keys). `require_call` enforces `tool_choice: required`; `max_calls=1` enforces `parallel_tool_calls: false`. Follows the dataset's bare-array target, not the tagged form; `docs/WORKER-CONTRACT.md` §3. |
| `contracts/tool_surface.py` | **Pure** worker-facing tool surface: compacts schemas without losing names/argument keys/required/enums, and narrows a too-large surface by a stable relevance score. A `tool_choice`-named tool is never dropped. `docs/HARNESS-INTEGRATION.md` §13. |
| `core/context_pack.py` | **Pure** working context for a harness-owned turn: deterministic current-state block (goal, live request, call/result progress, working directory, bounded caller-instruction excerpt), group-aware history dropping, bounded tool results. The live request is never truncated; if it alone does not fit the turn is a 400. Emits `context_compacted`. |
| `core/tool_plan.py` | **Pure** tool-turn control state machine: `relay` / `borrow` / `nudge` / `strip`. The parser and this decision implement hidden tool-turn delegation; the prompt only teaches the `DELEGATE` token. |
| `core/task_shape.py` | **Pure** shape heuristic (`looks_complex`): a build verb plus a whole-deliverable noun. Used for one bounded nudge when a worker answers a build task in a few lines; it never escalates by itself. |
| `contracts/worker_protocol.py` | The worker's wire format: `render_worker_prompt()` / `parse_worker_reply()`, pure. One module for inference *and* the dataset builder — `tests/worker_protocol_test.py` pins the exact bytes. See `docs/WORKER-CONTRACT.md` §3. |
| `core/policy.py` | **Pure** outbound policy — `maxCost` → hard token cap when pricing exists, `budget_skip` arithmetic, gate warnings. No I/O. |
| `core/escalation.py` | **Pure** escalation policy — `decide(Signals)` names `answer` / `help` / `delegate` and the rule that won. Consulted by `_relay_guide`; the score is a recorded prior, never an override. |
| `core/decisions.py` | Append-only shadow decision log. Best-effort, never read back to route, owner-only. |
| `core/secure_io.py` | `write_private()` — atomic 0600 writes for state that can hold secrets (config, quota, audit, crossing, decision logs). |
| `core/router.py` | `Outfall` — worker-first routing, single-turn worker, delegation chain, quota skips, fallbacks, cost/request accounting. The core; `_prepare_handover` / `_gate_payload` are the outbound boundary. |
| `core/config.py` | `ConfigManager` — config file search, deep-merge, `update()`/`apply_config()` patch semantics, save. |
| `core/quota.py` | Provider quota windows (5h/daily/monthly), atomic file persistence. |
| `core/cost.py` | Cost tracker per provider tier (pricing `$ per M-token`). |
| `core/knowledge.py` | Knowledge notes / caching for repeated asks. |
| `core/request_log.py` | JSONL usage log: one row per model call (`worker` / `remote`) and one per finished turn (`request`, with its outcome). The parser, summariser and archiver live here so `outfall usage` and `/api/usage` cannot disagree. |
| `core/worker_train.py` | The `outfall train` path: device-aware plan, dataset staging, LoRA training, held-out eval, GGUF export. Needs the `train` extra; the gateway never imports it at runtime. |
| `core/runners/` | **Dashboard control-plane layer** (not in TS): `engines.py` (managed engine order: vLLM first, llama.cpp second), `setup.py` (first-run setup manager), `llama_release.py` (**acquires `llama-server`** — target detection, release-asset resolution, digest, safe unpack, the smoke gate that proves a binary runs, and the accelerator gate that proves an accelerated build sees its device — fetching the `cudart` companion when CUDA cannot), `hardware.py` (nvidia-smi/CPU probe), `llamacpp.py` (GGUF scan + HF download + managed llama-server — engine 2), `vllm.py` (managed `vllm serve` runner — engine 1), `unsloth.py` (GGUF convert), `codespace.py` (GitHub Codespaces as a worker host, driven by `gh`), `manager.py` (snapshot + task ledger + smart launch). |
| `providers/remote/` | `base.py` (provider interface), `openai_compat.py`, `anthropic.py`, `sse.py` (streaming SSE client). |
| `providers/registry.py` | Account pools, round-robin, failover, cooldown-aware ordering. |
| `providers/health.py` | Per-account status, error classification, exponential backoff. Feeds `providerHealth` on `/api/status`. |
| `providers/catalog.py` | Curated registry of ~28 common remote providers (kind, baseUrl, default models) — "just add an API key". |
| `providers/model_profiles.py` | **Pure** per-model `strengths` / `weaknesses`. The delegation chain is ordered by fit against the task text; this is router-side only and adds no prompt tokens. Served at `/api/model-profiles` and on each `/v1/models` entry. |
| `providers/discovery.py` | **Model discovery** — asks a provider's `/models` for the ids a key can use (OpenAI-compatible and Anthropic shapes, paginated where the protocol is). Backs the dashboard's add-key picker via `POST /api/providers/models`; changes no config and is not on any request path. |
| `providers/local/` | `base.py` (interface), `completion_host.py` (**the worker host** — a bare completion engine; Outfall renders the prompt and parses the reply), `llama_cpp.py` (optional in-process llama-cpp-python; templates, so not a worker host), `remote_worker.py` (wraps any OpenAI-compatible endpoint as a local worker — it relays native tool calls, but it does not render Outfall's protocol prompt). The default `outfall init` host is **Ollama** behind `local.provider: "openai"` — it returns native tool calls. Managed engine order is **vLLM first** (`core/runners/vllm.py`, also `provider: "openai"`, ADR-001) then **llama.cpp second** (`provider: "completions"`, bare completion; `--llama-cpp` path) (`docs/MODEL-RUNNERS.md`, `docs/ARCHITECTURE-LENS.md` D5). |
| `privacy/` | `detector.py` (23 built-in rules across 20 labels: keys, tokens, PII, credentials), `generalise.py` (machine context: paths, hosts, repo/org names, internal addresses), `sanitizer.py` (generalise → redact → rescan → block), `vault.py` (reversible placeholders + stream-safe rehydration of remote answers), `audit.py` (append-only JSONL of gate outcomes), `crossing.py` (**the crossing ledger** — a prepared record with the exact payload before every provider call; an unwritable record blocks the crossing). The differentiator. |
| `gateway/gateway.py` | FastAPI app factory — ALL routes below. |
| `gateway/openai.py`, `responses.py`, `anthropic.py` | `/v1/chat/completions`, `/v1/responses`, `/v1/messages` (streaming SSE via async generators). `responses.py` is the stateless Codex/OpenAI surface: function tools, Codex custom tools, typed events. |
| `gateway/api.py` | Dashboard control-plane endpoints + static dashboard serving (the `site/` SPA, no build step). |
| `gateway/runners_api.py` | Runner/model operations for the dashboard. |
| `gateway/providers_api.py` | Provider key management: catalog, add/update key (masked responses), danger-confirmed removal, live test call. |
| `gateway/resolve.py`, `util.py` | Model resolution, error shapes, and the shared SSE helpers (`pump_until_done`, bounded enqueue, headers). |
| `cli/` | `init` (set up a local llama.cpp worker: runtime, model, config), `serve`, `chat`, `status`, `audit`, `crossings`, `connect` (write the router into a harness's config; `connect pi`), `config`, `usage`, `kill`, `validate`, `train`, `up`. Entry: `python -m outfall.cli`. |

## Gateway routes (all of them)

Public: `GET /health`, `/healthz`, `GET /dashboard` + `/dashboard/{asset}`.
LLM: `POST /v1/chat/completions` (OpenAI Chat), `POST /v1/responses` (OpenAI Responses, stateless), `POST /v1/messages` (Anthropic), `POST /v1/messages/count_tokens` (advisory estimate), `GET /v1/models`, `GET /v1/capabilities` (the field contract a harness codes against) — all auth-gated; all chat surfaces stream SSE and relay tools.
Control plane (`/api/*`, auth-gated): `GET /api/status|runners|models|config|audit|usage|crossings|events(SSE)|setup|providers`,
`POST /api/models/download|download-url|convert|upload|register`, `/api/runtime/acquire`, `/api/runner/launch|stop`, `/api/runners/boot`, `GET /api/runners/log`,
`POST /api/worker/connect`, `POST /api/providers/key|test|models`, `DELETE /api/providers/key`, `POST /api/setup/install|complete`,
`POST /api/usage/reset` (archive the usage log and zero the counters; needs `x-confirm-danger: true`),
`GET /api/model-profiles` (the strengths/weaknesses table used to order a delegation chain),
`POST /api/config`, `POST /api/quit` (400 unless started by `serve`; allowed even read-only).
Codespace worker host: `GET /api/codespace`, `POST /api/codespace/up|down`, `GET /api/codespace/log`
(`up` is a task; `down` stops the codespace unless told otherwise; deleting needs `x-confirm-danger`). 
Auth for API clients: `Authorization: Bearer <token>` or `x-api-key`. `?token=` is **not** an
API auth method — the public dashboard page reads it, moves it into a header and strips it from
the URL. Do not add server-side query tokens: they end up in logs, shell history and `Referer`.
The dashboard HTML itself is public (no secrets inside) — every data endpoint still requires the
token. Keys are scoped: `--api-key` is full scope, `--llm-key` covers `/v1/*` only (chat +
models, not the control plane). Dashboard `/api/*` POSTs return 403 when the gateway is read-only; provider removal
and config-zone edits need the `x-confirm-danger: true` header (409 otherwise).

## Config

`outfall.config.json` (see `outfall.config.example.json`) — `local` (worker
model), `providers[]` (remote accounts), `delegation` (targets: taskPattern→provider/model,
fallbacks, maxCost/maxIterations/timeoutSec), `privacy` (enabled/mode/auditLogPath),
`style`, `legacyDelegation` (accepted for compatibility; no longer bypasses the gate), `requestLog`.
Config path search order: `--config` arg → `outfall.config.json` → `~/.outfall/config.json`.

## Wire protocol (worker ↔ router)

The worker takes one turn and has exactly two moves:

- **Answer directly** — returned to the client as-is.
- **`DELEGATE <reason>`** — a single line, on its own. This is the *only* thing
  that escalates. A bare `DELEGATE`, `DELEGATE:`, or `DELEGATE {"reason": "…"}`
  all count; the reason is unwrapped for logs and the dashboard.

**There is no tool executor at all.** No line protocol, no registry, no
allow-list, no `tools` config key. The router used to scrape `TOOL <name>
<json>` out of model prose and execute it, which meant a small model had to emit
exact syntax and guessed argument names when it didn't. Tool invocation is the
external harness's job now. Model text is inert here — see
`test_tool_lines_in_worker_text_are_inert`.

What the router **does** do is **relay** tools for a harness-owned loop: a
request carrying `tools` (or tool history) is a tool turn. The definitions go to
the **local worker** compacted for its window (`contracts/tool_surface.py`),
`tool_calls` come back verbatim (`finish_reason: "tool_calls"`), and
`tool`/`assistant.tool_calls` history is preserved. Both wire formats relay:
OpenAI `tools` and Anthropic `tool_use` / `tool_result`. The harness's **system
prompt is kept as a bounded caller-context excerpt** inside Outfall's worker
prompt, so the worker keeps its identity without losing the project's rules;
`core/context_pack.py` adds the deterministic current state. Nothing is
executed server-side. The harness conversation is never what crosses: a stuck
worker may borrow a *plan* with a worker-authored `DELEGATE` brief (gate +
ledger), and `model: "local"` disables even that. Remote tool relay was retired;
an explicit remote tools target returns 400. `contracts/tool_calls.py` is the one
place that knows the call shape.

A legacy `tools` block in an existing config file is **accepted and ignored**, so
upgrading does not break a working install.

**A worker can also be run as a bare completion engine.** With
`local.provider: "completions"` Outfall renders the prompt itself
(`contracts/worker_protocol.py`) and parses the reply, because both Ollama and
llama.cpp render tool definitions in OpenAI's wrapper shape — which a small model
then mimics — and both hide generated special tokens from returned text. The
parser only reports a call when the *whole* reply is a call for a tool the caller
offered. `docs/WORKER-CONTRACT.md` §3 has the measurements;
`harness_surface_test.py::test_a_completion_host_worker_returns_a_structured_call`
pins the path end to end.

`ASK {"goal": "..."}` remains for the **user-triggered** teacher path (`?ask`, or
target `{mode: "ask"}`) with knowledge-note recall. The worker no longer emits ASK
automatically — that needed the deleted loop.

DELEGATE lines are stripped from worker text, so protocol syntax never reaches
the client as prose.

**The brief has to be usable at the far end, not just authored here.** A brief that
points at material still on this machine is checked deterministically
(`core/brief.py`) and repaired: the material is attached under the brief, or — when
there is nothing to attach — the worker gets one corrective turn. Both emit a
`brief_incomplete` event. The brief stays first and stays the request; the caller's
other turns still do not travel.

**Delegation only exists when a remote exists.** With `providers: []` the worker
prompt drops the DELEGATE paragraph entirely ("no external model is configured —
you handle everything yourself"), a DELEGATE line gets one corrective turn
instead of escalating (`WorkerState.solo`), and every remaining dead end returns
a normal completion plus a `fallback` event — never an `error` event, so the
gateway answers 200 instead of 500. Same for `?ask`: the local knowledge cache is
consulted before the teacher check, so it serves with no provider configured.

**The privacy gate is deterministic, in two stages:** generalise machine context
(paths, hosts, repo/org names, internal addresses, ticket ids) → redact
credential-shaped values → rescan → block if still critical. No model is
involved, so untrusted content cannot influence what is forwarded. The
generalisation stage is the **floor**: the worker prompt asks for a generalised
task and a fine-tuned worker produces one, but an untrained worker will
restate the user's context in its DELEGATE line, and that must not be what
decides whether the machine leaks. `mode: "rewrite"` is accepted for config
compatibility and behaves as `"redact"`.

## Commands

```bash
cd python
uv run outfall serve --config <path> --port 8787 --api-key <token>   # gateway + dashboard
uv run pytest tests/ -q                      # 1014 tests (pytest-asyncio, respx mocks, zero network)
uv run ruff check src/ tests/
uv run mypy src/                             # strict (configured in pyproject)
```

Run everything under `python/` with `uv` — no pip, no venv fiddling.

## Conventions for writing code here

- **Typed everything**: pydantic at every boundary, mypy `--strict` clean (with `type-arg`
  disabled), ruff clean. New code must keep all three green.
- **asyncio only**: no threads in core; `asyncio.to_thread` only for blocking filesystem work.
- **Streaming everywhere**: async generators from provider → router → gateway; never buffer
  whole responses. Cancellation via `asyncio` cancel scopes (client disconnect cancels upstream).
- Decisions (`core/decision.py`, `privacy/detector.py`) stay **pure** — no I/O — so they're
  testable and picklable.
- Module docstrings cite the TS original (e.g. `"""Port of src/core/router.ts …"""`) — keep that
  pattern as a provenance note. Those files live at tag `legacy-ts-final`; the reference is
  historical, not a live path.
- Never commit secrets/api keys — config files carry real-looking placeholder keys only.
  `outfall.config.json` is gitignored for exactly this reason.
- The TS original at tag `legacy-ts-final` is the parity reference; a behavioral change needs a
  Python test that pins it.

## Gotchas / environment

- Env vars: `OUTFALL_MODELS_DIR`, `OUTFALL_LLAMACPP_BIN`,
  `OUTFALL_UNSLOTH_PYTHON`, `OUTFALL_DASHBOARD_DIR` (takes **precedence** over the
  packaged `gateway/site/`), `OUTFALL_RUNTIME_DIR` (where an acquired `llama-server`
  is cached, per build), `OUTFALL_BASE_MODEL` (train
  from a local checkpoint or a model mounted read-only, instead of an HF id),
  `OUTFALL_ALLOWED_HOSTS` (comma-separated public names when a reverse proxy or
  tunnel fronts the gateway; Host and Origin are checked against them).
- `dashboard_file()` serves from `gateway/site/`. The old React `dashboard/dist` fallback is
  gone from the repo — `site/` is the only dashboard.
- Dashboard SPA is vanilla JS (`site/app.js` + `styles.css`) — no build step; static updates
  serve immediately, no restart needed. Relative asset URLs break (page is at `/dashboard`,
  use `/dashboard/...` absolute paths).
- The completion host uses a long client timeout (CPU inference on a small machine
  is slow, and a timeout that fires mid-token looks like a broken worker).
- **A worker's context changes the worker.** phi4-mini only keeps emitting tool calls inside
  its original window: above `nCtx` 4096 llama.cpp swaps Phi's long-rope factors in and the
  same prompt comes back as prose (measured 15/15 at 4096 vs 0/20 at 8192 — `docs/MODEL-RUNNERS.md`).
  The codespace runner defaults to 4096 and says so in the task ledger if asked for more.
- Ports/state: quota + audit + request-log are single-process file-based; OK for one gateway.

## Docs worth reading

The index is [`docs/README.md`](docs/README.md). The ones that change how you write code:

- [`docs/WHAT-IS-OUTFALL.md`](docs/WHAT-IS-OUTFALL.md) — **the product in plain
  language**: what it is, what it does, the outcomes, and the architecture shift
  behind it. Share this one with non-technical readers.
- [`docs/ARCHITECTURE-LENS.md`](docs/ARCHITECTURE-LENS.md) — **read before any
  architectural change**: ownership, the worker's self-awareness and conscious
  escalation, the frontier ceiling, the privacy boundary, and the decision rules.
- [`docs/WORKER-MODES.md`](docs/WORKER-MODES.md) — **the two-mode detail.** Guide and
  Delegated, and the invariant that the worker authors everything that
  leaves. §5 covers `state.delegate_brief`, the only text that crosses. Read before
  changing the delegation path in `core/router.py` — that code was wrong once and
  every test passed anyway.
- [`docs/HARNESS-ARCHITECTURE.md`](docs/HARNESS-ARCHITECTURE.md) — **the layer
  stack and the compatibility contract**: three wire surfaces, protocol adapters,
  the pure tool-turn state machine, transparent tool-turn delegation, and the
  harness matrix. Read before adding a harness-specific branch.
- [`docs/HARNESS-INTEGRATION.md`](docs/HARNESS-INTEGRATION.md) — **start here for
  harness work**: `/v1/capabilities`, which fields are honoured, why the rest 400
  instead of being dropped, and how to prove the gate is on the path.
- [`docs/FAILURES.md`](docs/FAILURES.md) — **read before touching the Kaggle
  train/publish path.** Every trap is already paid for there, with the probe that now
  guards it.
- [`docs/FINE-TUNE-RULES.md`](docs/FINE-TUNE-RULES.md) — **read before touching the
  dataset or queuing a run.** What a row may be, what a run may claim, and which rules
  are machine-checked.

Also: [`docs/WORKER-CONTRACT.md`](docs/WORKER-CONTRACT.md) (wire format and its
measurements), [`docs/DEMO.md`](docs/DEMO.md) (run the demo; what the real runs
proved), [`docs/MODEL-RUNNERS.md`](docs/MODEL-RUNNERS.md) (runner layer),
[`docs/ASK-SPEC.md`](docs/ASK-SPEC.md) (Mode 1), [`docs/USER-JOURNEY.md`](docs/USER-JOURNEY.md)
(the install contract). Training: [`docs/REWRITE-DATASET.md`](docs/REWRITE-DATASET.md),
[`docs/TRAINING-SETUP.md`](docs/TRAINING-SETUP.md), [`docs/COLAB.md`](docs/COLAB.md).

[`README.md`](README.md) is the user-facing front door. Nothing in `docs/` is duplicated
elsewhere — the root keeps only `README.md`, `AGENTS.md`, and `python/README.md` (named
by `pyproject.toml` as its `readme`).

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

Rules:
- When graphify-out/graph.json exists, run `graphify query "<question>"` before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Read raw files only for lines the graph or an earlier read already located. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.

<!-- BEGIN ecosys -->
## Team ecosystem (IWE)

This project uses an isolated local team graph in the git-ignored docs/team directory (kept outside git) with its own `.iwe/config.toml`.
Run `iwe` from this directory.

- Start: `iwe retrieve -k index -d 2 -c 1`, then `state`, then `product`.
- End: rewrite the local team state file (docs/team/state.md, untracked) in place (gates and history inside), run
  `/home/byte/Area_51/agents/check-contract.py <phase>` until it prints `CONTRACT OK`, then post the
  shift note.
- Gate: `/home/byte/Area_51/agents/verify-state.sh` must print `STATE OK`.
- Safety: no permission prompts, so background runs never wait for an active tab. The guard still
  denies recursive delete of `/` or the home root, force-push to `main`/`master`, and raw disk writes.
- One project, one graph. No cross-project links.

Default agent: Builder (generalist: any task end to end).

Team: 6yte96 (product lead and supervisor), Architect (stack, contracts, security), Frontend
Builder (UI, states, SEO surface files), Backend Builder (backend, data, app-level infra, CI
config), QA (release verdict, independent index verification), SEO Engineer (index diagnosis, SEO
strategy, SEO file changes), DevOps Engineer (deployment infra, Modal cloud workloads, release ops,
rollback, incidents), Legal & Licensing Steward (entity, license, trademarks, privacy/terms),
Maintainer (team config and hiring).

Core chain: 6yte96 -> Architect -> Frontend Builder + Backend Builder -> QA -> DevOps -> 6yte96.
SEO and Legal are cross-cutting point passes. Maintainer is outside the product.

Commands: `/build`, `/scope`, `/arch`, `/ui`, `/be`, `/attack`, `/deploy`, `/ship`, `/next`, `/shift`,
`/research`, `/second-opinion`, `/seo`, `/legal`, `/ops`, `/ecosys`, `/hire`, `/team`.
<!-- END ecosys -->

## Team roles → Outfall surfaces

The team is global (`~/.config/opencode/agents`); this project supplies the state
and contracts in the local, untracked docs/team directory. Do not add project-local agent modes: a local id
shadows the global role of the same name, and the researched team is one team,
not a per-project fork.

| Global role | Outfall surface |
|---|---|
| **Builder** | default; small end-to-end changes, fixes, verification |
| **6yte96** | product lead; local team state and product docs (untracked), release gates |
| **Architect** | `docs/ARCHITECTURE-LENS.md`, wire contracts, harness surface, threat model |
| **Backend Builder** | `python/src/outfall/` runtime, router, gateway, privacy, providers, CLI; their tests |
| **Frontend Builder** | `python/src/outfall/gateway/site/` dashboard SPA; the marketing site is a separate repo |
| **QA** | `python/tests/`, the privacy corpus, the harness surfaces, the release verdict |
| **DevOps Engineer** | wheel, PyPI, Codespaces, Modal cloud workloads, runner acquisition, release and rollback |
| **Legal & Licensing Steward** | entity and ownership register, license and third-party notices, trademarks, privacy/terms drafts, ship-gate evidence |
| **SEO Engineer** | not used in this repo; `outfall-site` owns the public site |
| **Maintainer** | global team config; no product code |

The Outfall-specific rules — pure Python, the deterministic gate on the path, the
worker authors what leaves, tool turns stay local — are in this file and
`docs/ARCHITECTURE-LENS.md`. They constrain every role; they are not a second set
of roles.
