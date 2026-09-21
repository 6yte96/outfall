# AGENTS.md — alone-router codebase map

Quick orientation for coding agents. **Read this before exploring.** Most questions are
answered here; only dig into files when a task requires detail.

---

## What this project is

A local-first AI router: a small worker model answers every request first, drives local
tools itself, and only delegates hard work to frontier LLMs — through a privacy gate that
scans/rewrites outbound conversations and audits everything. Ships as a library, an
OpenAI/Anthropic-compatible gateway, a CLI, and a dashboard control plane.

## ⚠️ Active vs legacy code — read this first

| Path | Status | What it is |
|---|---|---|
| `python/` | **ACTIVE. Make all changes here.** | The Python port (M0–M10 done, ~140 tests green). FastAPI gateway, asyncio router, pydantic contracts, pytest suite. |
| `src/` (TypeScript) | **LEGACY / frozen** | Original TS implementation (~5.5k LOC). Reference for behavior parity only — do not edit. |
| `bin/`, `dist/`, `index.ts` | **LEGACY artifacts** | Old Bun-compiled binaries/build output. Ignore. |
| `dashboard/src/` (React) | **LEGACY** | Old React dashboard source. Superseded by the bundled vanilla SPA in `python/src/alone_router/gateway/site/`. |
| `dashboard/dist/` (built React) | Legacy fallback | Only used if the `site/` dir is absent (`_dashboard_root()` in `gateway/api.py` prefers `site/`). |

If a task touches behavior, the file to edit lives under `python/src/alone_router/`, and
the TS original in `src/` is the parity reference.

## Request flow (the heart)

```
POST /v1/chat/completions (or /v1/messages)
  → gateway/openai.py or anthropic.py   (parse, auth, SSE stream)
  → gateway/resolve.py                   (model field → target: router|worker|provider)
  → core/router.py  → chat_messages()    (THE orchestration loop)
       worker answers → emits TOOL <name> <json> control lines
         → tools/registry.py runs allow-listed tool → result fed back to worker
       worker emits DELEGATE <reason> or ASK {goal,...}
         → privacy/ (detector + sanitizer) scans/rewrites outbound context
         → providers/registry.py picks remote provider (quota check, failover)
         → remote API call → DelegationResult → summary fed back to worker
  → streamed SSE back to the client
```

Every step emits a `RouterEvent` (see `contracts/types.py`, `protocol.py`): `ask_sent`,
`delegation_sent`, `privacy_sanitized`, `tool_call`, `fallback`, `error`, … These feed
`/api/events` (SSE) and the dashboard event console.

## Python module map (`python/src/alone_router/`)

| Path | Responsibility |
|---|---|
| `contracts/types.py` | All pydantic models: `RouterConfig`, `Delegation`, `DelegationResult`, `RouterEvent`, `DelegationTarget`, `PrivacyConfig`, `ToolsConfig`, `LocalModelConfig`, … |
| `protocol.py` | Event creation helper. |
| `core/decision.py` | **Pure** routing decisions — `DELEGATE`/`ASK` parsing, refusal markers, `should_delegate`. No I/O, trivially testable. |
| `core/router.py` | `AloneRouter` — worker-first loop, tool loop, delegation chain, quota skips, fallbacks, cost/request accounting. The core. |
| `core/config.py` | `ConfigManager` — config file search, deep-merge, `update()`/`apply_config()` patch semantics, save. |
| `core/quota.py` | Provider quota windows (5h/daily/monthly), atomic file persistence. |
| `core/cost.py` | Cost tracker per provider tier (pricing `$ per M-token`). |
| `core/knowledge.py` | Knowledge notes / caching for repeated asks. |
| `core/request_log.py` | JSONL request log. |
| `core/runners/` | **Dashboard control-plane layer** (not in TS): `hardware.py` (nvidia-smi/CPU probe), `ollama.py` (daemon boot/pull), `llamacpp.py` (GGUF scan + HF download + managed llama-server), `unsloth.py` (GGUF convert), `manager.py` (snapshot + task ledger + smart launch). |
| `providers/remote/` | `base.py` (provider interface), `openai_compat.py`, `anthropic.py`, `sse.py` (streaming SSE client). |
| `providers/registry.py` | Account pools, round-robin, failover. |
| `providers/catalog.py` | Curated registry of ~28 common remote providers (kind, baseUrl, default models) — "just add an API key". |
| `providers/local/` | `base.py` (interface), `ollama.py`, `llama_cpp.py`, `remote_worker.py` (wraps a remote provider as a local worker). |
| `tools/` | Tool engine: `protocol.py` (`TOOL <name> <json>` parsing), `registry.py` (allow-list gate + shell allow/deny), `file.py`, `search.py`, `git.py`, `web.py`, `shell.py`, `compress.py` (token-saver). |
| `privacy/` | `detector.py` (12 built-in PII/secret patterns), `sanitizer.py` (rewrite modes: rewrite/redact/block), `audit.py` (append-only JSONL). The differentiator. |
| `gateway/gateway.py` | FastAPI app factory — ALL routes below. |
| `gateway/openai.py`, `anthropic.py` | `/v1/chat/completions`, `/v1/messages` (streaming SSE via async generators). |
| `gateway/api.py` | Dashboard control-plane endpoints + static dashboard serving (the `site/` SPA, no build step). |
| `gateway/runners_api.py` | Runner/model operations for the dashboard. |
| `gateway/providers_api.py` | Provider key management: catalog, add/update key (masked responses), danger-confirmed removal, live test call. |
| `gateway/resolve.py`, `util.py` | Model resolution, error shapes/SSE helpers. |
| `cli/` | `serve`, `chat`, `status`, `audit`, `config`, `usage`, `kill`, `validate` — arg-parity with the old TS CLI. Entry: `python -m alone_router.cli`. |

## Gateway routes (all of them)

Public: `GET /health`, `/healthz`, `GET /dashboard` + `/dashboard/{asset}`.
LLM: `POST /v1/chat/completions` (OpenAI), `POST /v1/messages` (Anthropic), `GET /v1/models` — all auth-gated; both chat endpoints stream SSE.
Control plane (`/api/*`, auth-gated): `GET /api/status|runners|models|config|audit|events(SSE)|setup|providers`,
`POST /api/models/pull|download|download-url|convert|upload|register`, `/api/runner/launch|stop`, `/api/runners/boot`,
`POST /api/worker/connect`, `POST /api/providers/key|test`, `DELETE /api/providers/key`, `POST /api/setup/install|complete`,
`POST /api/config`, `POST /api/quit` (400 unless started by `serve`; allowed even read-only). 
Auth: `Authorization: Bearer <token>` / `x-api-key` / `?token=`; the
dashboard HTML itself is public (no secrets inside) — every data endpoint still requires the
token. Dashboard `/api/*` POSTs return 403 when the gateway is read-only; provider removal
and config-zone edits need the `x-confirm-danger: true` header (409 otherwise).

## Config

`alone-router.config.json` (see `alone-router.config.example.json`) — `local` (worker
model), `providers[]` (remote accounts), `delegation` (targets: taskPattern→provider/model,
fallbacks, maxCost/maxIterations/timeoutSec), `privacy` (enabled/mode/auditLogPath),
`tools` (allowList, shell, web hosts, compression), `style`, `legacyDelegation`, `requestLog`.
Config path search order: `--config` arg → `alone-router.config.json` → `~/.alone-router/config.json`.

## Wire protocol (worker ↔ router)

- `TOOL <name> <json-args>` — worker asks to run a tool; result is fed back as a message.
- `DELEGATE <reason>` — classic delegation marker (legacy mode).
- `ASK {"goal": "...", "tools": [...], ...}` — newer envelope; teacher path with knowledge notes.
- `^` control tokens are stripped; refusal markers (`"i can't"`, code fences, …) trigger delegation.

## Commands

```bash
cd python
uv run python -m alone_router.cli serve --config <path> --port 8787 --api-key <token>   # gateway + dashboard
uv run pytest tests/ -q                      # tests (pytest-asyncio, respx mocks, zero network)
uv run ruff check src/ && uv run ruff format --check src/
uv run mypy src/ --strict                    # must stay clean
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
- Module docstrings cite the TS original (e.g. `"""Port of src/core/router.ts …"""`) — keep that pattern.
- **Never commit secrets/api keys** — config files carry real-looking placeholder keys only.
- Old TS `src/` is the parity reference; a new Python test must mirror any behavioral change.

## Gotchas / environment

- A few tests are environment-sensitive: `fallback_test.py`/`router_test.py` hit a **real
  Ollama daemon** and fail if the configured model (e.g. `qwen2.5:3b`) isn't pulled. Run
  `gateway_test.py`/`dashboard_test.py`/`router_test.py` etc. and check failure cause before
  assuming a regression.
- Env vars: `ALONE_ROUTER_MODELS_DIR`, `ALONE_ROUTER_OLLAMA_URL`, `ALONE_ROUTER_LLAMACPP_BIN`,
  `ALONE_ROUTER_UNSLOTH_PYTHON`, `ALONE_ROUTER_DASHBOARD_DIR`.
- `dashboard_file()` serves from `gateway/site/` first, then `../dashboard/dist` — if you build
  the React SPA it still won't show while `site/` exists.
- Dashboard SPA is vanilla JS (`site/app.js` + `styles.css`) — no build step; static updates
  serve immediately, no restart needed. Relative asset URLs break (page is at `/dashboard`,
  use `/dashboard/...` absolute paths).
- Ollama local generation uses `timeout=None` on its httpx client (slow CPU inference).
- Ports/state: quota + audit + request-log are single-process file-based; OK for one gateway.

## Docs worth reading

- `docs/ASK-SPEC.md` — ask/envelope protocol details.
- `docs/MODEL-RUNNERS.md` — dashboard runner layer (ollama/llama.cpp/unsloth).
- `docs/PYTHON-MIGRATION.md` — migration status; **M12** (agent-to-agent layer, message bus,
  MCP) is the planned next milestone. M0–M10 complete.
- `README.md` — full user-facing docs + design rationale.