# AGENTS.md — outfall codebase map

Quick orientation for coding agents. **Read this before exploring.** Most questions are
answered here; only dig into files when a task requires detail.

> **Carrying the work forward? [`docs/NEXT-SESSION.md`](docs/NEXT-SESSION.md)**
> is the pickup brief: what is blocking, what to do in which order, and what
> needs a human.
>
> **Start with [`docs/STATUS.md`](docs/STATUS.md).** It is the current state: what the
> product is, what is verified, the number that decides the fine-tune, and what happens
> next. This file is the *map*; STATUS is the *state*; [`docs/HANDOFF.md`](docs/HANDOFF.md)
> is the *history* — why each decision was made.

---

## What this project is

A local-first AI router: a small worker model answers every request first, and only delegates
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
| `python/tests/` | 920 pytest tests. |
| `python/src/outfall/gateway/site/` | The dashboard SPA — plain `index.html` / `app.js` / `styles.css` served as static assets. **No build step**; edit in place. |
| `docs/` | Design docs. **`WORKER-MODES.md` is the product picture** — the two modes, the invariant, and the delegation-authorship fix. `PYTHON-MIGRATION.md` is a historical TS→Python mapping — it references `src/*.ts` files that were deleted; see below. |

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

`docs/PYTHON-MIGRATION.md` still cites `src/core/decision.ts` etc. — those are *historical
mapping rows*, not live file paths. Map them to `python/src/outfall/...`.

Do not reintroduce a second language. If you need a bundler for the dashboard, add one to the
Python project deliberately.

## Verifying your work

```bash
cd python
uv run pytest              # 920 passed
uv run ruff check src tests
uv run mypy src            # strict
```

All three must be green before you call anything done. The suite is hermetic — no
network, no daemon, no GitHub: it builds its own archives and runs its own fake
binaries, so the result does not depend on what is installed on the machine.

## Request flow (the heart)

```
POST /v1/chat/completions (or /v1/messages)
  → gateway/openai.py or anthropic.py   (parse, auth, SSE stream)
  → gateway/resolve.py                   (model field → target: router|worker|provider)
  → core/router.py  → chat_messages()
       request carries tools / tool history  → local relay (harness owns the loop)
         → worker only — the harness conversation is the private task,
           so a tool turn never takes the remote path
         → tool_calls relayed back verbatim; nothing executed
       worker answers directly                    → streamed back to the client
       worker emits DELEGATE <reason>
         → privacy/ (detector + sanitizer) redacts/rescans outbound context
         → providers/registry.py picks remote provider (quota check, failover)
         → remote API call (hard token cap) → DelegationResult → back to client
  → streamed SSE back to the client
```

The worker takes a **single turn**. Tool invocation and the agent loop belong to
the external harness driving this router — the router never executes a tool call
it found in model text, and in a tool turn it only moves tool calls between the
harness and the **local** worker. A tool turn never calls a remote: the harness
conversation is the private task, and there is no worker-authored handover to send.

Every step emits a `RouterEvent` (see `contracts/types.py`, `protocol.py`): `ask_sent`,
`delegation_sent`, `privacy_sanitized`, `fallback`, `brief_incomplete`, `error`, … These feed
`/api/events` (SSE) and the dashboard event console.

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
| `contracts/tool_grammar.py` | **Pure** GBNF generator — constrains a tools turn so a malformed call cannot be sampled (terminal call, offered tool names only, schema-derived argument keys). Follows the dataset's bare-array target, not the tagged form; `docs/WORKER-CONTRACT.md` §3. |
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
| `core/request_log.py` | JSONL request log. |
| `core/worker_train.py` | The `outfall train` path: device-aware plan, dataset staging, LoRA training, held-out eval, GGUF export. Needs the `train` extra; the gateway never imports it at runtime. |
| `core/runners/` | **Dashboard control-plane layer** (not in TS): `setup.py` (first-run setup manager), `llama_release.py` (**acquires `llama-server`** — target detection, release-asset resolution, digest, safe unpack, the smoke gate that proves a binary runs, and the accelerator gate that proves an accelerated build sees its device — fetching the `cudart` companion when CUDA cannot), `hardware.py` (nvidia-smi/CPU probe), `llamacpp.py` (GGUF scan + HF download + managed llama-server), `unsloth.py` (GGUF convert), `codespace.py` (GitHub Codespaces as a worker host, driven by `gh`), `manager.py` (snapshot + task ledger + smart launch). |
| `providers/remote/` | `base.py` (provider interface), `openai_compat.py`, `anthropic.py`, `sse.py` (streaming SSE client). |
| `providers/registry.py` | Account pools, round-robin, failover, cooldown-aware ordering. |
| `providers/health.py` | Per-account status, error classification, exponential backoff. Feeds `providerHealth` on `/api/status`. |
| `providers/catalog.py` | Curated registry of ~28 common remote providers (kind, baseUrl, default models) — "just add an API key". |
| `providers/local/` | `base.py` (interface), `completion_host.py` (**the worker host** — a bare completion engine; Outfall renders the prompt and parses the reply), `llama_cpp.py` (optional in-process llama-cpp-python; templates, so not a worker host), `remote_worker.py` (wraps any OpenAI-compatible endpoint as a local worker — it relays native tool calls, but it does not render Outfall's protocol prompt). The worker host is **Ollama** behind `local.provider: "openai"` — it returns native tool calls. llama.cpp behind `local.provider: "completions"` is the legacy/`--llama-cpp` path for a protocol-trained worker (`docs/ARCHITECTURE-LENS.md` D5). |
| `privacy/` | `detector.py` (12 built-in PII/secret patterns), `generalise.py` (machine context: paths, hosts, repo/org names, internal addresses), `sanitizer.py` (generalise → redact → rescan → block), `vault.py` (reversible placeholders + stream-safe rehydration of remote answers), `audit.py` (append-only JSONL of gate outcomes), `crossing.py` (**the crossing ledger** — a prepared record with the exact payload before every provider call; an unwritable record blocks the crossing). The differentiator. |
| `gateway/gateway.py` | FastAPI app factory — ALL routes below. |
| `gateway/openai.py`, `anthropic.py` | `/v1/chat/completions`, `/v1/messages` (streaming SSE via async generators). |
| `gateway/api.py` | Dashboard control-plane endpoints + static dashboard serving (the `site/` SPA, no build step). |
| `gateway/runners_api.py` | Runner/model operations for the dashboard. |
| `gateway/providers_api.py` | Provider key management: catalog, add/update key (masked responses), danger-confirmed removal, live test call. |
| `gateway/resolve.py`, `util.py` | Model resolution, error shapes, and the shared SSE helpers (`pump_until_done`, bounded enqueue, headers). |
| `cli/` | `init` (set up a local llama.cpp worker: runtime, model, config), `serve`, `chat`, `status`, `audit`, `crossings`, `connect` (write the router into a harness's config; `connect pi`), `config`, `usage`, `kill`, `validate`, `train`, `up`. Entry: `python -m outfall.cli`. |

## Gateway routes (all of them)

Public: `GET /health`, `/healthz`, `GET /dashboard` + `/dashboard/{asset}`.
LLM: `POST /v1/chat/completions` (OpenAI), `POST /v1/messages` (Anthropic), `GET /v1/models` — all auth-gated; both chat endpoints stream SSE.
Control plane (`/api/*`, auth-gated): `GET /api/status|runners|models|config|audit|usage|crossings|events(SSE)|setup|providers`,
`POST /api/models/download|download-url|convert|upload|register`, `/api/runtime/acquire`, `/api/runner/launch|stop`, `/api/runners/boot`, `GET /api/runners/log`,
`POST /api/worker/connect`, `POST /api/providers/key|test`, `DELETE /api/providers/key`, `POST /api/setup/install|complete`,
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
the **local worker** verbatim, `tool_calls` come back verbatim (`finish_reason:
"tool_calls"`), and `tool`/`assistant.tool_calls` history is preserved. The
harness's **system prompt is replaced** with Outfall's worker prompt, so the
worker keeps its identity instead of adopting the calling harness's; nothing is
executed server-side. The turn never takes
the remote path, so the privacy gate does not run on it — nothing crosses.
Remote tool relay was retired; an explicit remote tools target returns 400.
`contracts/tool_calls.py` is the one place that knows the call shape.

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
uv run pytest tests/ -q                      # 920 tests (pytest-asyncio, respx mocks, zero network)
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

- [`docs/ARCHITECTURE-LENS.md`](docs/ARCHITECTURE-LENS.md) — **read before any
  architectural change.** The ownership thesis (own your intelligence, data and
  model), the worker's self-awareness and conscious escalation, the frontier
  ceiling and the privacy boundary, the decision rules, and the decomposition of
  the agentic rewrite into small independent problems.
- `docs/FAILURES.md` — **read this before touching the Kaggle train/publish path.** The
  ledger of every trap that path has already paid for: the verbatim symptom, what it cost,
  the cause, and the probe or helper that now stands in front of it — plus the method
  failures behind them (documenting a cause before measuring it, piping away the one line
  that mattered, verifying a listing instead of the artifact).
- `docs/FINE-TUNE-RULES.md` — **read before touching the dataset or queuing a run.**
  The rules a row and a run must obey, numbered so a review can cite one, and split
  into the ones code enforces and the ones that decay unless cited.
- `docs/HARNESS-INTEGRATION.md` — **start here for harness work.** The
  harness-agnostic contract: `GET /v1/capabilities`, which request fields are
  honoured, why the others 400 instead of being dropped, and how to prove the
  privacy gate is still on the path. Pinned by `tests/harness_surface_test.py`.
- `docs/WORKER-MODES.md` — **the product picture.** The two modes (Guide /
  Delegated) and the invariant that the worker authors everything that leaves. §5
  covers delegation authorship: `state.delegate_brief` is what crosses the boundary,
  and the tests that pin it. Read before changing the delegation path in
  `core/router.py` — that code was wrong once and every test passed anyway.
- `docs/DEMO-2026-10-28.md` — **the permission boundary, measured.** Real delegated,
  worker-only and private runs: what crossed, what stayed, the ledger records, and the
  cost/latency caveats. Read this before quoting a savings number.
- `docs/ASK-SPEC.md` — ask/envelope protocol details (Mode 1).
- `docs/MODEL-RUNNERS.md` — dashboard runner layer (llama.cpp, unsloth, codespace).
- `docs/PYTHON-MIGRATION.md` — migration status; **M12** (agent-to-agent layer, message bus,
  MCP) is the planned next milestone. M0–M10 complete.
- `README.md` — full user-facing docs + design rationale.

The full index is [`docs/README.md`](docs/README.md). It also lists the training/setup docs
(`QUICK-TRAIN.md`, `SETUP-TRAINING.md`), the dataset tooling (`REWRITE-DATASET.md`,
`COLAB.md`, `WORKER-T4.md`), `PRODUCT.md` (historical: STATUS wins) and `CHANGELOG.md`.
**Nothing in `docs/` is duplicated elsewhere** — the root keeps only `README.md`,
`AGENTS.md`, and `python/README.md` (named by `pyproject.toml` as its `readme`).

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
