# alone-router

> **Beta** — the core loop, gateway, CLI and dashboard are functional and tested; the delegation
> contract and privacy gate are stabilizing. Expect minor breaking changes before 1.0.

Local-first AI router for enterprises and tinkerers: a small worker model gets **every** request
first, answers what it can, drives local tools itself, and only ever hands work to a frontier LLM
through a **privacy gate** that rewrites the outbound conversation — critical info never leaves
the perimeter. Ships as a library, an OpenAI/Anthropic-compatible gateway, a CLI, and a
paper-and-ink control-room dashboard.

## Core Idea

```
user request
     │
     ▼
┌──────────────────┐   TOOL <name> <json>   ┌──────────────────────┐
│  WORKER          │───────────────────────▶│  LOCAL TOOL ENGINE   │
│  small model     │  file / search / shell │  everything stays    │
│  (on-prem or     │  / git / web           │  inside the machine  │
│   hosted API)    │◀───────────────────────┘                      │
└────────┬─────────┘                        └──────────────────────┘
         │ DELEGATE <reason>  (needs real work)
         ▼
┌──────────────────────┐  deterministic scan   ┌──────────────────────┐
│   PRIVACY GATE       │  (keys, emails, PII)  │  worker rewrites the │
│  nothing leaves the  │────▶  + worker        │  outbound convo:     │
│  perimeter unfiltered│      rewrite pass     │  secrets → placeholders│
└────────┬─────────────┘                      └──────────────────────┘
         │  sanitized, bounded task contract
         ▼
┌──────────────────────┐                        ┌──────────────────────┐
│  REMOTE specialist   │───────────────────────▶│ DelegationResult     │
│  (frontier)          │                        │ summary/details      │
└──────────────────────┘                        └──────────────────────┘
```

- The worker **is** the agent: it answers directly, calls local tools itself, and only
  delegates what genuinely needs frontier capability.
- Everything the worker does with tools stays in your perimeter. The remote only ever sees
  what the privacy gate lets through — every outbound call is scanned, rewritten, and audited.
- Think "outbound Cloudflare for AI requests": one control point in front of all remote AI
  traffic, enforcing privacy policy by construction.
- The remote is a **delegation**, not a Q&A: a bounded task contract (`Delegation`) returns a
  structured `DelegationResult`.

## Why it's split like this

| Concern | File | Why |
|---|---|---|
| Decision | `src/core/decision.ts` | The only routing logic in the system — `DELEGATE` parsing + instruction/refusal detection. Testable in isolation. |
| Tool protocol | `src/tools/protocol.ts` | `TOOL <name> <json-args>` control lines, parsed exactly like `DELEGATE`. |
| Tool engine | `src/tools/` | Pure-JS executors (file, search, shell with allow-list, git, web) behind an allow-listed registry. Zero binary dependencies. |
| Privacy gate | `src/privacy/` | Critical-info detector (keys, emails, PII + enterprise patterns), worker-driven rewrite, deterministic redaction fallback, JSONL audit log. |
| Router loop | `src/core/router.ts` | Worker phase (tools + answers) → privacy gate → delegate phase. Observable via events, costed per tier. |
| Providers | `src/providers/` | Any OpenAI-compatible endpoint (OpenAI, DeepSeek, vLLM...), Anthropic, plus local workers (Ollama zero-dep, node-llama-cpp optional, or a hosted worker API). |
| Gateway | `src/server/` | Fastify server exposing the router as OpenAI- and Anthropic-compatible endpoints, with SSE streaming, plus the React dashboard (SPA built in `dashboard/`). |
| Contract | `src/shared/types.ts` | `Delegation` / `DelegationResult` — designed so the remote can later run its own agent loop with tools. |

## Install

```bash
bun install        # or npm install
bun run test       # 122 tests, no network needed
```

Copy `alone-router.config.example.json` to `alone-router.config.json` and fill in
your providers, or point the router at any of the other config locations.

## License

MIT — see [LICENSE](LICENSE).

## Single binary

```bash
bun run build:cli            # vite build dashboard + tsc library + compile CLI into one executable
./bin/alone-router status    # local dev link -> bin/alone-router-bin
```

`scripts/build.ts` compiles the whole CLI (router, tools, privacy, gateway, dashboard) into a
standalone executable with Bun — no Node or `node_modules` needed at runtime. It first builds
the React dashboard (`vite build`), embeds the dist files into `src/server/dashboard-assets.ts`,
then compiles everything into the binary. It then points the `bin/alone-router` symlink at the
freshly built binary, so `./bin/alone-router` always runs your latest dev build. Cross-compile
with `BUILD_TARGET=bun-linux-arm64 bun run build:cli`.

Dependencies are kept minimal: `openai` + `@anthropic-ai/sdk` + `fastify` only.
`node-llama-cpp` is an optional peer — the provider loads it lazily, so the core works without
it (Ollama needs no install at all). The dashboard is a separate `dashboard/` package
(React + Vite + TypeScript) — its dev server proxies `/api/*` to a running gateway on 8787.

## Use

```ts
import { AloneRouter } from "alone-router"

const router = await AloneRouter.init()

const res = await router.chat("what is the capital of france?")
// worker answers directly:  "Paris."

const res2 = await router.chat("design a microservice architecture for my app")
// worker says DELEGATE → routed to the configured remote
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
    "defaults": { "maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120 }
  },
  "tools": {
    "enabled": true,
    "allowList": ["file.read", "file.write", "file.list", "file.delete",
                  "search.grep", "search.glob", "shell.env", "git.status", "git.diff", "git.log"],
    "cwd": "/srv/app",
    "shell": { "allowCommands": ["ls", "cat"], "allowAll": false },
    "web": { "allowedHosts": ["example.com"] },
    "compression": {                 // token saver: shrink big tool outputs in the worker loop
      "enabled": true,
      "maxInputChars": 4000
    }
  },
  "privacy": {
    "enabled": true,
    "mode": "rewrite",               // worker rewrites outbound content; "redact" for deterministic only
    "blockOnCritical": true,         // hard-block outbound call if critical info can't be sanitized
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

Every phase emits a `RouterEvent` (`text`, `tool_call`, `tool_result`, `compression`,
`delegation_sent`, `delegation_result`, `fallback`, `quota_skip`, `privacy_sanitized`,
`cost_update`, `error`) through `chat(message, { onEvent })`, and the `CostTracker` keeps a
per-tier breakdown — worker (local, $0) vs remote (frontier, real money).

### Token saving & resilience (ported from 9router's feature set)

- **Tool-output compression** — `git diff`, listings, grep results and log dumps are detected
  and shrunk before they re-enter the worker context. Lossless-safe: never grows output, never
  throws, capped with explicit omission markers. Stats surface in `status` and the dashboard.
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
The gateway is built on **Fastify** (schema-validated routing, typed routes, plugin ecosystem);
the SSE streaming handlers write directly to the raw response, so live output is untouched by
framework overhead.

| Endpoint | Protocol | Streaming |
|---|---|---|
| `POST /v1/chat/completions` | OpenAI | SSE (`stream: true`) |
| `POST /v1/messages` | Anthropic | SSE (`stream: true`) |
| `GET /v1/models` | both | shape sniffed from `x-api-key` header |
| `GET /health` | — | liveness |

```bash
bun src/examples/server.ts                    # http://127.0.0.1:8787
PORT=9000 API_KEY=sk-local bun src/examples/server.ts
```

```ts
import { AloneRouter, LlmGateway } from "alone-router"

const router = await AloneRouter.init()
const gateway = new LlmGateway(router, { port: 8787, authToken: process.env.API_KEY })
const port = await gateway.start()
```

Point existing clients at it without changing code:

```ts
import OpenAI from "openai"
const client = new OpenAI({ baseURL: "http://127.0.0.1:8787/v1", apiKey: "sk-local" })

import Anthropic from "@anthropic-ai/sdk"
const anthropic = new Anthropic({ baseURL: "http://127.0.0.1:8787", apiKey: "sk-local" })
```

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
bun src/examples/chat.ts "write a haiku about routers"
bun src/examples/chat.ts "build me a full blog platform"
bun src/examples/server.ts    # then point OpenAI/Anthropic clients at it
```

## CLI

Installed as `alone-router` (or `bun src/cli/index.ts` in this repo):

```bash
alone-router chat "write a haiku about routers"   # one-shot, or no arg for an interactive REPL
alone-router status                                # worker / remotes / tools / privacy / quotas / cost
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
(React + Vite + TypeScript) at `http://127.0.0.1:8787/dashboard` (reuses the gateway's auth;
when `--api-key` is set, open it with `?token=YOUR_API_KEY`):

| View | What it shows |
|---|---|
| STATUS | One-glance state: worker, remotes, privacy gate, session cost, quotas, token saver. First run shows a 3-step onboarding ("connect a model → add a provider → route tasks") that jumps straight into the right config section |
| LIVE | Per-request event stream via SSE — tool calls, delegation, privacy decisions |
| AUDIT | Searchable privacy audit log: what was rewritten, redacted, or blocked, with char deltas |
| CONFIG | Point-and-click edits of the entire configuration: local worker (Ollama / GGUF / any OpenAI-compatible server, reloads live), providers (keys kept server-side, ✓ only), delegation targets with cost caps and fallback chains, privacy patterns, tools allowlist with shell/web scoping. A raw-JSON editor stays available for everything else |
| GUIDE | Drawer on the rail (?) — copy-paste setup for Ollama, node-llama-cpp, unsloth→GGUF workflows, OpenAI-compatible local servers, and remote providers |

Widening changes (disabling the privacy gate, adding shell access or tools, enabling legacy
delegation) require explicit confirmation in the UI; `serve --read-only` locks every form.

Develop the SPA separately: `bun run dashboard:dev` (Vite dev server, proxies `/api/*` to a
gateway on 8787). Before `bun run build:cli`, rebuild the SPA first (`bun --cwd dashboard run build` —
`build:cli` embeds the existing `dashboard/dist` as-is, it does not rebuild it). Until the
first dashboard build, the gateway serves a "not built yet" placeholder.

Backing API: `GET /api/status`, `GET /api/audit`, `GET/POST /api/config`, `GET /api/events` (SSE).

## Scope discipline

This package is deliberately **not** a coding agent toolkit:
- tools are plain, allow-listed, local executors the worker calls over a text protocol — no
  agent framework, no approval UX
- the CLI is subcommands and plain text; the dashboard is one self-contained page — no TUI
  framework, no per-user frontend build (the SPA is bundled once at release time)
- no model downloader — the sidecar (Ollama) owns model lifecycle
- the remote stays a specialist, not an agent: `Delegation.allowedTools` is reserved for a
  future tool-permitted remote, but nothing sends your data there unfiltered

Future additions should extend the delegation contract, not creep back into agent territory.
