# Python Migration Plan — outfall

Status: **Plan** (v1, 2026-08-14)
Goal: full port of `src/` (TypeScript, ~5.5k LOC) to Python, optimized for **maximum
scalability, performance, and outcome quality**, with headroom for the new
agent-to-agent / model-to-model focus. Bun, the single binary, and node-llama-cpp are
explicitly dropped.

---

## 1. Target stack

| Concern | Choice | Why |
|---|---|---|
| Language | Python 3.13+ | GIL-releasing regex, freethreaded option later, ecosystem |
| Packaging | `uv` + `pyproject.toml` | Fast, deterministic, lockfile |
| HTTP gateway | FastAPI + uvicorn `[standard]` (uvloop) | Async-first, SSE-native, OpenAPI for free |
| HTTP client | `httpx` (async, per-provider pooled clients) | Same as openai/anthropic SDKs but lighter; SSE streaming support |
| Contracts | pydantic v2 | `Delegation`/`DelegationResult` as typed, JSON-schema-validatable models |
| JSON perf | `orjson` (or `msgspec`) for parse/serialize | Gateway body + SSE payload hot path |
| Concurrency | asyncio, no threads in core; `asyncio.to_thread` only for blocking filesystem work | LLM calls are I/O-bound; seconds-scale latency dominates |
| Cancellation/timeout | `anyio` cancel scopes + `asyncio.timeout` | Replaces `AbortSignal` + `AbortController` + `setTimeout` semantics 1:1 |
| CLI | `typer` | Subcommands match `src/cli/*` 1:1 |
| Tests | pytest + pytest-asyncio + `respx` (HTTP mocking) | Ports vitest suite; no network needed |
| Optional local inference | Ollama (kept) + optional `llama-cpp-python` | `node-llama-cpp` has no Python equivalent |

Dependencies are minimal on purpose: `fastapi`, `uvicorn`, `pydantic`, `httpx`, `orjson`,
`anyio`, `typer`. Everything else stdlib.

## 2. Migration strategy

- New repo `outfall-py` (or `python/` dir here until parity, then delete old).
- Port **bottom-up in dependency order** (M1 → M10). Each module ships with its ported
  tests; the suite must stay green at every step.
- The 122 vitest tests (no network) map directly to pytest — they are the verification
  harness, not an afterthought.
- The React dashboard is **reused as static assets, not rewritten** (M9).
- Interface contracts stay **byte-compatible with the current JSON config file** so
  existing `outfall.config.json` files keep working unchanged.

## 3. Module-by-module mapping

Dependency order = top of table to bottom. Each row: TS source → Python module, what
changes, and the perf/scalability notes.

### M0 — Project scaffold
- `pyproject.toml` (uv), `src/outfall/` layout, ruff + mypy config, GitHub Actions
  (uv sync + pytest + ruff + mypy).
- Conventions that make this port durable:
  - Typed everything; pydantic models at every boundary; mypy strict.
  - `asyncio` only (no threads); pure functions stay pure (decision logic has no I/O).

### M1 — Contracts & protocol (no I/O, ports 1:1)
| TS | Python |
|---|---|
| `src/shared/types.ts` | `outfall/contracts/` — pydantic models: `ContextItem`, `TaskConstraints`, `Delegation`, `Artifact`, `DelegationResult`, `ProviderAccount`, `ProviderQuota`, `ProviderConfig`, `DelegationTarget`, `DelegationConfig`, `LocalModelConfig`, `PrivacyPatternConfig`, `PrivacyConfig`, `ToolsConfig`, `StyleMode`, `ResponseStyleConfig`, `RequestLogConfig`, `RouterConfig`, `EventType`, `RouterEvent` |
| `src/shared/protocol.ts` | `outfall/protocol.py` — `create_event(type, data)` |

Notes:
- `RouterEvent.data: unknown` stays a `dict` (orjson-serializable) to avoid model-coupling
  of events.
- This is the layer the new agent/message features will extend (M12).

### M2 — Decision logic (pure functions, ports 1:1)
| TS | Python |
|---|---|
| `src/core/decision.ts` | `outfall/core/decision.py` |

- `has_delegate_signal`, `extract_delegate_reason`, `is_refusal_or_instruction`,
  `should_delegate`, `strip_control_tokens`.
- Regexes are ECMA-compatible; verify the 8 refusal markers + `DELEGATE` under `re`.
  Note: custom config patterns are user-supplied strings with `g`-style semantics —
  compile with `re.IGNORECASE | re.MULTILINE` where the TS code used flags.

### M3 — Remote providers
| TS | Python |
|---|---|
| `src/providers/remote/types.ts` | `outfall/providers/remote/base.py` — `IRemoteProvider` Protocol, `ProviderCallResult` dataclass |
| `src/providers/remote/openai-compat.ts` | `outfall/providers/remote/openai_compat.py` |
| `src/providers/remote/anthropic.ts` | `outfall/providers/remote/anthropic.py` |
| `src/providers/registry.ts` | `outfall/providers/registry.py` — `RemoteProviderRegistry` (account pools, round-robin cursor, failover) |

Scalability notes:
- One shared `httpx.AsyncClient` **per provider pool** (connection pooling + keep-alive
  reused across requests — this is the biggest per-request win over the TS SDKs).
- Streaming: parse SSE with an async generator; `on_token` callback stays, and we also
  expose an async iterator for the gateway path.
- Cancellation: `asyncio.CancelledError` propagates from `httpx` on cancel scope exit —
  mirrors `AbortSignal`.
- Cost math (`pricing` per M-token) ports trivially.

### M4 — Local providers
| TS | Python |
|---|---|
| `src/providers/local/types.ts` | `outfall/providers/local/base.py` — `ILocalProvider` Protocol, `GenerateResult`, `ModelStats` |
| `src/providers/local/ollama.ts` | `outfall/providers/local/ollama.py` — httpx, streaming |
| `src/providers/local/remote-worker.ts` | `outfall/providers/local/remote_worker.py` — wraps an `IRemoteProvider` as `ILocalProvider` |
| `src/providers/local/node-llama-cpp.ts` | **Dropped.** Optional `llama-cpp-python` plugin if needed later; the load path is pluggable either way |

- `LoadOptions`/`nCtx`/`nGpuLayers` semantics preserved; Ollama HTTP API is identical.

### M5 — Tool engine
| TS | Python |
|---|---|
| `src/tools/types.ts` | `outfall/tools/base.py` — `Tool`, `ToolContext`, `ToolResult` |
| `src/tools/protocol.ts` | `outfall/tools/protocol.py` — `TOOL <name> <json>` parsing |
| `src/tools/file.ts`, `search.ts`, `git.ts`, `web.ts` | `outfall/tools/{file,search,git,web}.py` |
| `src/tools/shell.ts` | `outfall/tools/shell.py` — allow-list + allow-all, via `asyncio.create_subprocess_shell` |
| `src/tools/compress.ts` | `outfall/tools/compress.py` — token-saver filters |
| `src/tools/registry.ts` | `outfall/tools/registry.py` — `StandardToolRegistry` (allow-list gate) |

Scalability notes:
- Shell tool already subprocess-based → no GIL impact; add per-tool timeouts.
- File/search tools: keep pure `asyncio.to_thread` or `aiofiles` for large reads so the
  event loop never blocks on disk.
- Compression port must preserve invariants: never grows output, never throws, explicit
  omission markers (there are dedicated tests for this).

### M6 — Privacy gate (the differentiator — port last-touch-first)
| TS | Python |
|---|---|
| `src/privacy/types.ts` | `outfall/privacy/types.py` — `DetectorHit`, `SanitizeResult`, `AuditEntry` |
| `src/privacy/detector.ts` | `outfall/privacy/detector.py` — 12 built-in patterns (AWS key, PEM, JWT, DSN, emails, SSN, cards, IPs…) |
| `src/privacy/audit.ts` | `outfall/privacy/audit.py` — JSONL append |
| `src/privacy/sanitizer.ts` | `outfall/privacy/sanitizer.py` — scan → rewrite-via-worker → redact → hard-block |

Scalability notes:
- Detection is O(patterns × message length) with short messages — fine. CPython 3.14
  regex releases the GIL, so concurrent sanitize calls stop contending; before that, the
  volume is too low to matter (only outbound delegation context is scanned).
- Audit log must be **append-only** (`O_APPEND`) so concurrent requests never interleave
  lines; note the multi-process caveat in M11 (single-writer → SQLite when horizontal
  scaling arrives).

### M7 — Core state modules
| TS | Python |
|---|---|
| `src/core/config.ts` | `outfall/core/config.py` — `ConfigManager`: path search (`outfall.config.json` → `~/.outfall/config.json` → `.outfallrc`), deep-merge defaults, `update()` patch semantics, `save()`, apiKey keep/clear/null rules |
| `src/core/quota.ts` | `outfall/core/quota.py` — 5h/daily/monthly windows, persisted atomically |
| `src/core/cost-tracker.ts` | `outfall/core/cost.py` — per-tier breakdown |
| `src/core/request-log.ts` | `outfall/core/request_log.py` — JSONL |

Notes:
- `update()`'s subtle semantics (apiKey `undefined` = keep, `null` = clear) get explicit
  pydantic-validated fields — this is where TS `Partial<T>` merging becomes intentional
  in Python.
- Quota persistence: atomic write via temp file + rename; a single shared lock for
  read-modify-write in-process.

### M8 — The router loop (orchestration)
| TS | Python |
|---|---|
| `src/core/router.ts` | `outfall/core/router.py` — `Outfall` |

- `chat()` / `chat_messages()` as coroutines; `_run_worker` (tool loop, iteration cap,
  delegation detection), `_delegate` (chain building, quota skips, sanitizer pass,
  fallback events), `_call_remote` (timeout contract).
- `AbortSignal` → `anyio.CancelScope`/`asyncio.timeout`; delegation timeout combines
  caller cancel + deadline exactly like the TS `AbortController` logic.
- Event fan-out (per-call `on_event` + global listeners) → an async `Event` bus
  (`asyncio.Queue` + subscriber set), which M12 reuses for agent-to-agent traffic.
- Chunk replay (`chunkText`) → async generator (no intermediate buffering in the
  gateway path).
- **Parity test**: the vitest `router.test.ts` + `decision.test.ts` port must pass
  against this file before M9 starts.

### M9 — Gateway (FastAPI)
| TS | Python |
|---|---|
| `src/server/gateway.ts` | `outfall/gateway/app.py` — FastAPI app factory: `/health`, `/healthz`, `/v1/models`, `/v1/chat/completions`, `/v1/messages`, `/dashboard`, `/dashboard/*`, `/api/*` |
| `src/server/openai.ts`, `anthropic.ts` | `outfall/gateway/{openai,anthropic}.py` — body parse (5MB cap), SSE streams |
| `src/server/resolve.ts` | `outfall/gateway/resolve.py` — `model` field → target resolution |
| `src/server/api.ts` | `outfall/gateway/api.py` — status/config/audit/events endpoints |
| `src/server/util.ts` | `outfall/gateway/util.py` — CORS, error shapes, JSON helpers |
| `src/server/static.ts` + `dashboard-assets.ts` | Serve `dashboard/dist` from disk (dev) / package data (release); the SPA is **unchanged** |

Scalability notes:
- SSE: FastAPI `StreamingResponse` with async generators, `media_type="text/event-stream"`,
  ping/heartbeat task, disconnect detection via cancel scope (client drop cancels upstream).
- The gateway is stateless per request — horizontal scaling = more uvicorn workers behind
  a load balancer. Only shared state is quota/audit/request-log files (see M11).
- `orjson` response/request handling; body cap enforced before parse.
- Request timeouts: `requestTimeout = 0` equivalent via uvicorn `timeout_keep_alive` +
  explicit per-stream timeouts (already in the delegation contract).

### M10 — CLI (complete)
| TS | Python |
|---|---|
| `src/cli/*.ts` (chat, status, audit, config, usage, serve, kill, validate, index, util) | `outfall/cli/` — `chat`, `status`, `audit`, `config`, `usage`, `serve`, `kill`, `validate` + `validate_issues` shared with gateway; console script `outfall` |

- Dispatch mirrors `index.ts` (manual arg parsing, `--config` extracted globally, `help`
  subcommand); typer was available but not needed — the port is arg-for-arg faithful.
- `serve` → runs the FastAPI app (uvicorn in-process); graceful SIGTERM/Ctrl+C shutdown
  (close gateway, drop SSE) — idempotent under double SIGTERM (e.g. `kill` + uv signal
  forwarding), exits via event set, no `sys.exit` inside tasks.
- `kill` → walks `/proc` (process lifetime only — no extra dep), matches argv where the
  bin is `outfall` / `outfall*` module invocation with `serve` next, TERM → KILL
  escalation with zombie check (`/proc/<pid>/stat` state).
- Every command keeps `--config <path>`; `validate` exits 1 on issues (TS parity).

### M11 — Test suite port (lockstep with modules above)
| TS | Python |
|---|---|
| `test/*.ts` + `test/helpers.ts` | `tests/` + `conftest.py` fixtures |

- `vitest` → pytest; async tests via pytest-asyncio (anyio backend); HTTP mocked with
  `respx` (or a tiny fake provider like the TS helpers) — **zero network**.
- Priority parity targets: `decision`, `router`, `router-tools`, `privacy`, `fallback`,
  `quota`, `compress`, `tools`, `config`, `gateway`, `usage`, `registry`, `beta`.
- Add performance smoke tests in this phase:
  - concurrent `chat()` fan-out (e.g., 200 parallel calls against a fake provider) with
    a latency bound;
  - SSE stream throughput — assert chunk forwarding isn't buffered;
  - privacy scan on a 1MB document with a wall-clock bound.

### M11.5 — Local Model Command Center (dashboard control plane) — DONE
Beyond TS: the dashboard became a model-runner control plane, not a status page.

- `core/runners/` — `hardware.py` (nvidia-smi/CPU probe), `ollama.py` (daemon
  health, model list, streaming pull, one-click `ollama serve`), `llamacpp.py`
  (GGUF dir scan, HuggingFace download with progress, managed `llama-server`
  subprocess), `unsloth.py` (GGUF builder via subprocess), `manager.py`
  (snapshot + task ledger + smart launch).
- Smart launch: model → runner (ollama library vs `.gguf`), hardware → flags
  (GPU `-ngl -1`/ctx 8192, CPU `-ngl 0`/ctx 4096); config hot-applied via
  `router.apply_config`, worker reloads live.
- Gateway: `/api/runners` snapshot, `/api/models` + pull/download/convert/
  upload, `/api/runner/launch|stop`, `/api/runners/boot`. Read-only gateways
  get 403 on all POSTs.
- Dashboard: bundled SPA at `gateway/site/` (no build step) — runner cards,
  unified model library, worker controls, SSE event console with filters,
  live task progress. Replaces the React `dashboard/dist` serving order.
- Fix: `OllamaProvider` httpx client had a 60s read timeout (TS `fetch` had
  none) — local CPU generation can exceed it; generate now uses `timeout=None`
  and the tags probe `timeout=10`.
- Verified E2E on this machine: boot daemon → pull `qwen2.5:0.5b` (1→100%
  progress ledger) → launch (CPU probe → ctx 4096) → worker loaded → chat
  reply via `/v1/chat/completions`. See `docs/MODEL-RUNNERS.md`.

### M12 — NEW: agent & model-to-model layer (the reason for the migration)
Built on M1 contracts, not bolted on:

1. **Typed message envelopes** (pydantic) — `AgentMessage{message_id, from, to, kind,
   payload, trace_id}` + `ModelMessage` variants; JSON-schema export for interop.
2. **Agent registry** — agents are `ILocalProvider`-shaped peers plus tool-decorated
   runtimes; the existing `Delegation` contract becomes the inter-agent call
   (`allowedTools` finally gets teeth via MCP).
3. **Message bus** — in-process: asyncio `Queue`-based pub/sub (reuses the router event
   bus); multi-node later: same envelope → Redis/STOMP, so the protocol is the
   abstraction, not the transport.
4. **MCP** — the reference Python SDK turns `StandardToolRegistry` tools into an MCP
   server (`mcp.server.fastmcp`), and the worker loop into an MCP client. This is the
   single highest-leverage ecosystem win of moving to Python.
5. **Structured delegation results** — pydantic `DelegationResult` fields with JSON
   schema; remote agents return validated artifacts, not prose.

M12 is where the two modes in `docs/WORKER-MODES.md` get finished: item 2 is Mode 2's
**subagent** (the worker spawns a child agent to run the frontier model), and the
turn boundary it needs is what lets the worker **auto-ask** in Mode 1. Note that M12 is
blocked behind a prerequisite that is not on this list: Mode 2 currently discards the
worker's brief before the request leaves — see `docs/WORKER-MODES.md` §5.

---

## 4. Port order & milestones

| Milestone | Modules | Exit criterion |
|---|---|---|
| M1 | scaffold, contracts, protocol | `uv run pytest tests/test_contracts.py` green |
| M2 | decision | decision tests green |
| M3 | remote providers + registry | provider tests green (mocked) |
| M4 | local providers | ollama/remote-worker tests green (mocked) |
| M5 | tools | tools + protocol + compress tests green |
| M6 | privacy | privacy + sanitizer + audit tests green |
| M7 | config, quota, cost, request-log | config/quota/usage tests green |
| M8 | **router** | full router/fallback/beta parity — the system's heart works headless |
| M9 | gateway | gateway + dashboard parity; OpenAI/Anthropic clients work against it |
| M10 | CLI | every README command works |
| M11 | perf smoke tests + multi-process audit/quota hardening | benchmarks recorded |
| M12 | agents, bus, MCP | first agent-to-agent round-trip over the typed bus |

**Status (2026-08-15):** M0–M10 complete — 140 pytest green (incl. gateway +
dashboard parity: OpenAI + Anthropic SSE streaming, control-plane config/status/
audit/events, path-traversal-safe static assets; CLI parity: chat/status/audit/
config/usage/serve/kill/validate), ruff clean, mypy `--strict` clean
(`type-arg` disabled). M11 (perf smoke + multi-process hardening) next.

M8 is the milestone where the old TS code can stop being the primary: config files are
compatible, the router loop is verified, the gateway is next.

## 5. Performance & scalability design decisions (summary)

1. **I/O-bound by design** — LLM calls dominate (seconds). asyncio + uvloop + httpx
   pooling is the right model; no threads, no GIL pain.
2. **Streaming everywhere** — async generators from provider → router → gateway; the
   only buffer is client-side.
3. **Fast JSON** — orjson for parse/serialize; pydantic only at contract boundaries
   (validation cost kept out of hot loops; `model_validate_json` where possible).
4. **Per-provider connection reuse** — shared `AsyncClient` per pool; beats the per-call
   SDK clients TS used.
5. **Cancellation-correct** — every upstream call is a cancel scope; client disconnect
   kills the upstream stream (same semantics as TS, cleaner mechanics).
6. **Stateless gateway** — horizontal scale with uvicorn workers; state is quota
   (atomic file, single-writer) and append-only logs. When multi-process matters,
   move quota + audit + request-log to SQLite (aiosqlite) — planned in M11, interfaces
   already isolated behind the state classes.
7. **CPU-bound edges** (privacy regex, compression) are small and become GIL-free on
   3.14; if they ever matter, they isolate behind `ProcessPoolExecutor` with picklable
   pure functions (decision/detector are already pure).

## 6. What changes vs. what is preserved

| Kept 1:1 | Changed / dropped |
|---|---|
| JSON config schema — existing files work | Bun single binary → `uv run outfall` / pip install |
| `Delegation`/`DelegationResult` contract | node-llama-cpp → Ollama + optional llama-cpp-python |
| OpenAI + Anthropic gateway compatibility | Fastify → FastAPI/uvicorn |
| Tool protocol (`TOOL <name> <json>`) | TS SDKs → thin httpx providers |
| Privacy gate behavior + audit format | vitest → pytest |
| React dashboard (static reuse) | npm/bun toolchain → uv |

## 7. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Python regex divergence from JS regexes (config `patterns`, refusal markers) | Port `decision` first with pattern-parity tests; validate custom patterns at config load with clear errors |
| pydantic validation overhead on hot paths | Validate at boundaries only; orjson for raw payloads; benchmark in M11 |
| SSE behavior drift (chunking, keep-alive, disconnect) | M9 parity test against real `openai`/`anthropic` SDK clients, plus curl with `--no-buffer` |
| Audit/request-log corruption under concurrency | `O_APPEND` + per-line writes; atomic quota writes; SQLite plan in M11 |
| Lost nuance in `ConfigManager.update()` patch semantics | Dedicated config tests ported first-class (apiKey keep/null rules) |
| Migration stalls (the classic rewrite risk) | M8 exit gate: router parity before gateway/CLI polish; dashboard untouched until the end |

## 8. First tasks (when greenlit)

1. Create `outfall-py` repo; M0 scaffold (uv, ruff, mypy, pytest, CI).
2. Port M1+M2 (contracts + decision) with tests — small, pure, zero I/O; sets the
   typing conventions for everything after.
3. Port M7 config module and point its tests at the existing `outfall.config.example.json`.
4. Port M5 tools + M6 privacy (self-contained, high value).
5. Port M8 router last of the core, wiring the above.
