# Changelog

All notable changes to alone-router are tracked here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[SemVer](https://semver.org/).

## [Unreleased]

### Changed

- **Single-stack: the TypeScript implementation is gone.** `src/`, `dashboard/`, `scripts/`,
  `bin/`, `package.json`, `bun.lock`, `tsconfig.json`, `vitest.config.ts` and the root
  `test/` were deleted (90 tracked files). The Python port reached full parity, so the TS
  tree was no longer a second implementation to keep in sync — it was a duplicate that made
  the project look polyglot and every architecture question ambiguous.
  Preserved permanently at tag `legacy-ts-final`. The predecessor TypeScript project
  `6yte96/alone` is archived on GitHub.

  **There is now exactly one implementation**, under `python/src/alone_router/`:
  one language, one test runner, one type checker, no bundler, no Node toolchain.
  There is no build step — the dashboard SPA is committed as plain
  `index.html` / `app.js` / `styles.css` under `gateway/site/` and edited in place.

- Docs realigned to the Python implementation: `README.md` (module map, install, usage,
  gateway, CLI, dashboard) and `AGENTS.md` (the active-vs-legacy table is replaced by a
  one-stack statement plus a "do not resurrect the TS" rule). Module docstrings that cite
  `src/*.ts` are kept as provenance notes.

- `gateway/api.py`: `_dashboard_root()` dropped its dead `dashboard/dist` fallback paths —
  the vanilla `gateway/site/` SPA is the only dashboard. The `ALONE_ROUTER_DASHBOARD_DIR`
  override is kept. The "dashboard not built yet" placeholder now names the real location.

### Fixed

- The `python/.venv` console scripts (`pytest`, `mypy`, `uvicorn`, `alone-router`, …) had
  stale shebangs pointing at the repo's previous path, which broke every `uv run <script>`
  invocation with a misleading `ModuleNotFoundError: alone_router` during test collection.
  `uv sync` did not repair it (it audits rather than revalidating shebangs);
  `uv sync --reinstall` does.

## [0.1.0-beta.0] — 2025-08-12

First beta release. The core loop is functional and tested: a small local
worker answers directly, drives local tools, and delegates genuine reasoning
to frontier LLMs through a privacy gate.

### Added

- **Core router** — worker-first routing loop (`DELEGATE` protocol), direct
  answers, tool execution, cost tracking per tier, events for every phase.
- **Local workers** — Ollama (zero-dep), optional `node-llama-cpp` GGUF
  inference, or any hosted OpenAI-compatible endpoint as the worker.
- **Tool engine** — allow-listed local executors: file read/write/list/delete,
  grep/glob search, git status/diff/log, scoped shell, scoped web fetch/search.
  Tool-output compression keeps big results out of the worker context.
- **Privacy gate** — critical-info detector (keys, JWTs, emails, PII, DB URLs,
  enterprise patterns), worker-driven rewrite mode, deterministic redaction
  fallback, hard block on unsanitized critical data, JSONL audit log.
- **Delegation** — bounded task contract (`Delegation` → `DelegationResult`),
  task-pattern targets, per-target and global fallback chains, per-provider
  quotas (5h/daily/monthly), multi-account round-robin + failover, style
  directives (caveman/terse), JSONL usage analytics.
- **Gateway** — Fastify server exposing OpenAI- and Anthropic-compatible
  endpoints with SSE streaming, model-field routing (`router` / `local` /
  provider-pinned), auth token, graceful shutdown.
- **Dashboard** — React SPA control room (status, live event stream, privacy
  audit, point-and-click config) served by `serve`.
- **CLI** — `chat`, `status`, `audit`, `config`, `usage`, `serve`, `kill`.
  Standalone single-binary build via `bun run build:cli`.
- 122 tests across router, tools, privacy, quotas, fallback, gateway,
  dashboard, and CLI — no network needed.

### Changed

- Worker tool loop now keeps the worker's own `TOOL` turn in the transcript
  (assistant message) before tool results, so multi-step tool chains stay
  coherent on real local models (Ollama + node-llama-cpp render `tool` turns
  explicitly).
- Delegation now enforces `timeoutSec` via `AbortSignal`, threaded through the
  OpenAI and Anthropic SDKs — a hung upstream fails over instead of hanging
  the gateway stream.

### Fixed

- Tool results for the `node-llama-cpp` worker previously vanished from
  session history; they now read back as user turns.
- `DELEGATE` control lines can no longer leak into the forwarded transcript.

### Security

- API keys are never serialized back to clients (`/api/config` reports
  `apiKeySet` only).
- Privacy gate defaults to `rewrite` + `blockOnCritical: true`.
