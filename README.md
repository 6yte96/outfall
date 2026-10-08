# alone-router

> **Beta** — the core loop, gateway, CLI and dashboard are functional and tested; the delegation
> contract and privacy gate are stabilizing. Expect minor breaking changes before 1.0.

Local-first AI router for enterprises and tinkerers: a small worker model gets **every** request
first, answers what it can, and only ever hands work to a frontier LLM through a **privacy
gate** that redacts the outbound conversation — critical info never leaves the perimeter. The
agent loop and tool calls come from the harness that drives this router, so the privacy gate and
the delegation contract stay under your control. Ships as a library, an
OpenAI/Anthropic-compatible gateway, a CLI, and a paper-and-ink control-room dashboard.

## Core Idea

```
user request
     │
     ▼
┌──────────────────┐                        ┌──────────────────────┐
│  WORKER          │  answer directly ─────▶│  back to the user    │
│  small model,    │                        │  (never left the     │
│  on your machine │  DELEGATE <task>       │   machine)           │
└────────┬─────────┘       (needs real work)└──────────────────────┘
         │  a description of the PROBLEM, not the machine
         ▼
┌──────────────────────┐  generalise → redact   ┌──────────────────────┐
│   PRIVACY GATE       │  → rescan → block if   │  paths, hosts, repos │
│  nothing leaves the  │────▶  critical          │  and secrets replaced│
│  perimeter unfiltered│                        │  (no model involved) │
└────────┬─────────────┘                        └──────────────────────┘
         │  sanitized, token-bounded task contract
         ▼
┌──────────────────────┐                        ┌──────────────────────┐
│  REMOTE specialist   │───────────────────────▶│ DelegationResult     │
│  (frontier)          │                        │ summary/details      │
└──────────────────────┘                        └──────────────────────┘
```

- The worker **is** the agent: it answers what it can, and delegates only what
  genuinely needs frontier capability. One turn, two moves.
- Anything it hands off is redacted first — detection is deterministic regex + Luhn,
  so untrusted content can't talk its way past the gate.
- Think "outbound Cloudflare for AI requests": one control point in front of all remote AI
  traffic, enforcing privacy policy by construction.
- The remote is a **delegation**, not a Q&A: a bounded task contract (`Delegation`) returns a
  structured `DelegationResult`.
- **The agent loop and tool invocation live in the external harness** that drives this
  router — not in the router. This repo owns the privacy gate, the routing decision, and
  the delegation contract; it deliberately does not parse tool calls out of model text.

## Why it's split like this

| Concern | Module | Why |
|---|---|---|
| Decision | `core/decision.py` | The only routing logic in the system — `DELEGATE` parsing. Pure, no I/O. |
| Privacy gate | `privacy/` | Machine-context generalisation (paths, hosts, repo/org names, internal addresses) + credential detector (keys, emails, PII + enterprise patterns) → rescan → block. JSONL audit log. No model in the loop. |
| Router | `core/router.py` | Single worker turn → privacy gate → delegate phase. Observable via events, costed per tier. |
| Providers | `providers/` | Any OpenAI-compatible endpoint (OpenAI, DeepSeek, vLLM...), Anthropic, plus local workers (Ollama zero-dep, llama.cpp managed, or a hosted worker API). |
| Gateway | `gateway/` | FastAPI app exposing the router as OpenAI- and Anthropic-compatible endpoints, with SSE streaming, plus the bundled vanilla SPA (no build step). |
| Contract | `contracts/types.py` | `Delegation` / `DelegationResult` — designed so the remote can later run its own agent loop with tools. |

## Install

```bash
cd python
uv sync                      # or: pip install -e ".[dev]"
uv run pytest                # 345 tests, no network needed
```

Copy `alone-router.config.example.json` to `alone-router.config.json` and fill in
your providers, or point the router at any of the other config locations.

## License

MIT — see [LICENSE](LICENSE).

## Development

```bash
uv run pytest            # 345 tests
uv run ruff check src tests
uv run mypy src          # strict
```

There is no build step and no bundler. The dashboard is a plain vanilla-JS/HTML/CSS
SPA committed as static assets under `python/src/alone_router/gateway/site/` and
served directly by the gateway. Edit it in place and reload the browser.

Dependencies are kept minimal: `fastapi` + `uvicorn` + `httpx` + `pydantic` +
`typer` + `anyio`. Ollama needs no install at all; `llama.cpp` models are managed
by the dashboard control plane or `alone-router setup`.

## Use

```python
import asyncio

from alone_router.core.config import ConfigManager
from alone_router.core.router import AloneRouter


async def main() -> None:
    config = await ConfigManager.load()
    router = AloneRouter(config)

    res = await router.chat("what is the capital of france?")
    print(res.text)   # worker answers directly: "Paris."

    res2 = await router.chat("design a microservice architecture for my app")
    print(res2.text)  # worker says DELEGATE -> routed to the configured remote

    for event in res2.events:          # every phase is observable
        print(event.kind, event.data)


asyncio.run(main())
```

### Configuration (`alone-router.config.json`, `~/.alone-router/config.json`, `.alone-routerrc`)

```jsonc
{
  "local": {
    "provider": "ollama",            // or "node-llama-cpp", or "openai" (hosted worker API)
    "modelPath": "qwen2.5:3b",       // ollama model / path to GGUF / hosted model id
    "nCtx": 8192,
    "baseUrl": "http://localhost:11434",
    "apiKey": ""                     // required when provider is "openai"
  },
  "providers": [
    {
      "type": "openai-compat",       // or "anthropic"
      "name": "deepseek",
      "apiKey": "sk-...",
      "baseUrl": "https://api.deepseek.com/v1",
      "models": ["deepseek-chat"],
      "defaultModel": "deepseek-chat",
      "pricing": { "inputPerMtok": 0.27, "outputPerMtok": 1.1 },
      "accounts": [                  // optional: extra keys, round-robin + failover
        { "name": "fallback-account", "apiKey": "sk-..." }
      ],
      "quota": {                     // optional: token budget per window
        "window": "5h",              // "5h" | "daily" | "monthly"
        "tokenLimit": 400000,
        "resetTime": "00:00"         // local clock for daily/monthly resets
      },
      "enabled": true
    }
  ],
  "delegation": {
    "targets": [
      {
        "taskPattern": "refactor|architecture",
        "provider": "deepseek",
        "model": "deepseek-chat",
        "fallback": [                // ordered failover chain per target
          { "provider": "glm", "model": "glm-4.7" }
        ]
      }
    ],
    "fallback": [                    // last-resort chain (was a single object)
      { "provider": "glm", "model": "glm-4.7" }
    ],
    "defaults": { "maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120 }  // maxCost is advisory; the enforced bound is maxOutputTokens
  },
  "privacy": {
    "enabled": true,
    "mode": "redact",                // deterministic. "rewrite" is accepted for compatibility and behaves the same
    "blockOnCritical": true,         // hard-block outbound call if critical info survives redaction
    "patterns": [                    // extra enterprise patterns
      { "label": "codename", "regex": "project-blackrock", "severity": "critical" }
    ],
    "auditLogPath": "/var/log/alone-router/audit.jsonl"
  },
  "legacyDelegation": false,         // true = old behavior: send raw conversation, no privacy gate
  "style": {                         // output-token savers (caveman / terse prompt directives)
    "worker": "none",                // "none" | "caveman" | "terse"
    "remote": "none"
  },
  "requestLog": {                    // JSONL usage log → `alone-router usage`
    "enabled": false,
    "path": "~/.alone-router/requests.jsonl"
  }
}
```

The registry is dynamic — providers can be added/removed at runtime via
`router.config.addProvider(...)` / `removeProvider(...)`, not just at startup.

### Events & cost

Every phase emits a `RouterEvent` (`text`, `delegation_sent`, `delegation_result`, `fallback`,
`quota_skip`, `privacy_sanitized`, `cost_update`, `error`) through `chat(message, { onEvent })`,
and the `CostTracker` keeps a per-tier breakdown — worker (local, $0) vs remote (frontier,
real money).

### Resilience

- **Delegation fallback chains** — each target can carry its own failover chain, plus a global
  last-resort chain. On error or quota exhaustion the router walks the chain and emits
  `fallback` / `quota_skip` events. A blocked privacy gate still aborts hard — never a leak.
- **Per-provider quotas** — `5h` / `daily` / `monthly` token budgets, persisted across
  restarts, with reset countdowns in `status` and the dashboard. Exhausted providers are
  skipped before a single token is spent.
- **Multi-account providers** — `accounts[]` round-robins API keys and fails over to the next
  on error.
- **Style modes** — `caveman` / `terse` prompt directives for the worker and/or remote
  (output-token savers).
- **Usage analytics** — optional JSONL request log; `alone-router usage` prints totals,
  per-provider spend, failures, and a 14-day trend.

## Gateway — OpenAI + Anthropic compatible endpoints

`AloneRouter` can be exposed as a drop-in server for existing OpenAI and Anthropic SDKs/clients.
The gateway is built on **FastAPI**; the SSE streaming handlers are async generators that write
directly to the raw response, so live output is untouched by framework overhead.

| Endpoint | Protocol | Streaming |
|---|---|---|
| `POST /v1/chat/completions` | OpenAI | SSE (`stream: true`) |
| `POST /v1/messages` | Anthropic | SSE (`stream: true`) |
| `GET /v1/models` | both | shape sniffed from `x-api-key` header |
| `GET /health` | — | liveness |

```bash
uv run alone-router serve --port 8787 --api-key sk-local   # http://127.0.0.1:8787
```

```ts
import { AloneRouter, LlmGateway } from "alone-router"

const router = await AloneRouter.init()
const gateway = new LlmGateway(router, { port: 8787, authToken: process.env.API_KEY })
const port = await gateway.start()
```

Point existing clients at it without changing code:

```python
import httpx

client = httpx.Client(base_url="http://127.0.0.1:8787", headers={"Authorization": "Bearer sk-local"})

# OpenAI-compatible
client.post("/v1/chat/completions", json={"model": "router", "messages": [{"role": "user", "content": "hi"}]})

# Anthropic-compatible (needs x-api-key + anthropic-version instead)
client.post("/v1/messages",
            headers={"x-api-key": "sk-local", "anthropic-version": "2023-06-01"},
            json={"model": "router", "max_tokens": 1024,
                  "messages": [{"role": "user", "content": "hi"}]})
```

Any OpenAI or Anthropic SDK works too — point `base_url` at `http://127.0.0.1:8787`.

### Model routing via the `model` field

The worker still gets **every** request first — the `model` field only selects the
**delegation target**:

| `model` | Behavior |
|---|---|
| `"router"` (or empty) | Full worker → delegate flow using config targets + fallback |
| `"deepseek-chat"`, `"deepseek/deepseek-chat"` | Worker-first, but delegation is pinned to that provider/model |
| local worker's model id or `"local"` | Worker answers directly, never delegates |

Delegated responses stream live from the upstream provider; direct worker answers are
replayed in chunks only after the routing decision is made (a `DELEGATE` control line never
leaks to the client).

## Demo

```bash
uv run alone-router chat "write a haiku about routers"
uv run alone-router chat "build me a full blog platform"
uv run alone-router serve --port 8787 --api-key sk-local   # then point OpenAI/Anthropic clients at it
```

## CLI

Installed as `alone-router` (or `uv run alone-router` from `python/` in this repo):

```bash
alone-router chat "write a haiku about routers"   # one-shot, or no arg for an interactive REPL
alone-router status                                # worker / remotes / privacy / quotas / cost
alone-router audit --limit 20 --outcome blocked    # tail the privacy audit log
alone-router config --json                         # merged config, secrets redacted, validated
alone-router usage                                 # usage analytics: per-provider spend + 14-day trend
alone-router serve --port 8787 --api-key sk-local  # gateway + dashboard
alone-router kill                                 # stop serve instances (TERM → KILL) from anywhere
```

Every command accepts `--config <path>` to point at a specific config file.

`serve` shuts down gracefully on Ctrl+C or SIGTERM (closes the gateway, drops SSE
streams) — so it can be stopped with `kill`, `systemctl`, or a supervisor without
leaving a port or orphans behind. `alone-router kill` finds every running
`serve` instance (any binary name starting with `alone-router`), sends SIGTERM,
escalates to SIGKILL after 2s, and reports what it stopped; `kill --force`
skips straight to SIGKILL.

## Dashboard

`alone-router serve` also serves the dashboard — a light paper-and-ink control room
(vanilla JS + HTML + CSS, no framework, no build step) at `http://127.0.0.1:8787/dashboard`
(reuses the gateway's auth; when `--api-key` is set, open it with `?token=YOUR_API_KEY`):

| View | What it shows |
|---|---|
| STATUS | One-glance state: worker, remotes, privacy gate, session cost, quotas, token saver. First run shows a 3-step onboarding ("connect a model → add a provider → route tasks") that jumps straight into the right config section |
| LIVE | Per-request event stream via SSE — delegation, privacy decisions, cost |
| AUDIT | Searchable privacy audit log: what was rewritten, redacted, or blocked, with char deltas |
| CONFIG | Point-and-click edits of the entire configuration: local worker (Ollama / GGUF / any OpenAI-compatible server, reloads live), providers (keys kept server-side, ✓ only), delegation targets with cost caps and fallback chains, privacy patterns. A raw-JSON editor stays available for everything else |
| GUIDE | Drawer on the rail (?) — copy-paste setup for Ollama, node-llama-cpp, unsloth→GGUF workflows, OpenAI-compatible local servers, and remote providers |

Widening changes (disabling the privacy gate, enabling legacy
delegation) require explicit confirmation in the UI; `serve --read-only` locks every form.

The SPA is plain static assets under `python/src/alone_router/gateway/site/`.
There is no dev server and no bundler — edit `index.html` / `app.js` / `styles.css`
in place and reload the browser.

Backing API: `GET /api/status`, `GET /api/audit`, `GET/POST /api/config`, `GET /api/events` (SSE).

## Scope discipline

This package is deliberately **not** a coding agent toolkit:
- **no tool surface at all** — no executors, no allow-list, no text protocol. Model text is
  inert here. The agent loop and tool calls belong to the harness that drives this router,
  and building them here is what broke it before
- the CLI is subcommands and plain text; the dashboard is one self-contained page — no TUI
  framework, no per-user frontend build (the SPA is bundled once at release time)
- no model downloader — the sidecar (Ollama) owns model lifecycle
- the remote stays a specialist, not an agent: `Delegation.allowedTools` is reserved for a
  future tool-permitted remote, but nothing sends your data there unfiltered

Future additions should extend the delegation contract, not creep back into agent territory.

---

## Driving it from an agent harness

The router is OpenAI- and Anthropic-compatible, so any harness that can talk to
either can drive it with configuration alone:

```yaml
base_url: http://127.0.0.1:8787/v1
api_key:  <your router token>
model:    router
```

It also publishes a machine-readable capability contract:

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8787/v1/capabilities
```

which states exactly which request fields are honoured. Anything it cannot
honour — `tools`, `stop`, `seed`, `response_format` — is **rejected with a 400
naming the field**, never silently dropped. That is deliberate: a harness that
quietly gets different behaviour than it asked for is the failure mode that cost
this project its context-window bug.

The split: **your harness owns the tool loop and sessions. The router keeps the
worker, the escalate-or-answer decision, the privacy gate, quotas, and the
audit.** See [`docs/HARNESS-INTEGRATION.md`](docs/HARNESS-INTEGRATION.md).
