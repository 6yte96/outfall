# outfall

> **Beta** — the core loop, gateway, CLI and dashboard are functional and tested. The
> measured cloud worker (`Qwen4-35B-A3B-FP8` on one H100, vLLM) clears the 80 % six-tool
> bar at **87.5 %** (n = 32); laptop workers remain model-dependent (see
> [`docs/STATUS.md`](docs/STATUS.md)). Minor breaking changes are expected before 1.0.

Local-first AI agent for enterprises and tinkerers: a small worker model gets **every** request
first, answers what it can, and only ever sends a frontier LLM something the worker authored — a
**brief** for the work, or a goal-shaped envelope when you ask for guidance. A deterministic
**privacy gate** generalises machine context, redacts credentials, rescans and blocks, and every
crossing is written to a ledger before the provider is called. The conversation itself never
crosses. The
agent loop and tool calls come from the harness that drives this router, so the privacy gate and
the delegation contract stay under your control. Ships as a library, an
OpenAI/Anthropic-compatible gateway, a CLI, and a Swiss instrument-panel dashboard.

## The one invariant

> **The worker authors every byte that leaves the machine.**

The frontier model receives a description of the problem, never the machine. There are two ways a
task gets done, and both obey that rule:

| | **Mode 1 — Guide** | **Mode 2 — Delegated** |
|---|---|---|
| Who works | the **worker**, with a teacher's procedure | a **frontier model** the worker drives |
| What leaves | a goal-shaped envelope only | the worker's **brief** — a task, not a conversation |
| Use it when | you want a procedure instead of the worker's own attempt | the work genuinely needs stronger reasoning |
| Repeat cost | **\$0** while the knowledge note is fresh (default 30d) | normal provider cost |

Mode 1 has three entry points: explicit requests (`?ask …` on the CLI,
`model: guide`, or `target: {mode: "ask"}` from a harness), a bounded worker-emitted
`ASK {...}` envelope on a prose turn (one recovery turn when a teacher is configured),
and an auto-ask on a failed tool result when `teacher.autoAsk` is set (off by default).
The goal goes to a teacher, the guide comes back and is kept as a local knowledge note,
so the same goal is served locally until the note goes stale. Private tasks and
`model: "local"` turns never use any of these teacher paths: no sanitizer, teacher,
provider, crossing or audit row. Mode 2 delegates the work behind a
brief the worker wrote; the authorship bug that once sent the original conversation instead of
the brief is fixed and pinned by regression tests. Full spec and roadmap:
**[`docs/WORKER-MODES.md`](docs/WORKER-MODES.md)**.

The privacy gate below is the **floor under** that authorship, not the mechanism. It is the
guarantee — it runs no matter what the worker writes, which is why a 3B and a 7B worker are
equally safe. But a product whose story is "we regex your prompt" describes a scrubber. The
worker writing the brief is the part that isn't commodity.

## Core Idea

```
user request
     │
     ▼
┌──────────────────┐                        ┌──────────────────────┐
│  WORKER          │  answer directly ─────▶│  back to the user    │
│  small model,    │                        │  (never left the     │
│  on your machine │  DELEGATE <brief>      │   machine)           │
└────────┬─────────┘       (needs real work)└──────────────────────┘
         │  a description of the PROBLEM, not the machine
         ▼
┌──────────────────────┐  generalise → redact   ┌──────────────────────┐
│   FLOOR (the gate)   │  → rescan → block if   │  paths, hosts, repos │
│  runs whatever the   │────▶  critical          │  and secrets replaced│
│  worker wrote        │                        │  (no model involved) │
└────────┬─────────────┘                        └──────────────────────┘
         │  the worker's brief, token-bounded
         ▼
┌──────────────────────┐                        ┌──────────────────────┐
│  REMOTE specialist   │───────────────────────▶│ DelegationResult     │
│  (frontier)          │                        │ summary/details      │
└──────────────────────┘                        └──────────────────────┘
```

- The worker **is** the agent: it answers what it can, and delegates only what
  genuinely needs frontier capability. One turn, two moves.

> **Note:** the brief has to be self-sufficient. If a task depends on actual content — a
> document to summarise, a diff to review — the router attaches a thin slice of that material
> under the brief when it can (capped at a quarter of the task and 4,000 characters). A
> `DELEGATE` line is one line, so a worker cannot paste a document into it; a brief that points
> at material with nothing attachable gets one corrective worker turn. Detail in
> [`docs/WORKER-MODES.md` §5](docs/WORKER-MODES.md).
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
| Providers | `providers/` | Any OpenAI-compatible endpoint (OpenAI, DeepSeek, vLLM...), Anthropic, plus the local worker — a vLLM or Ollama host (native tool calls), a llama.cpp server spoken to as a bare completion engine, or a hosted model used as a guide-mode worker. |
| Gateway | `gateway/` | FastAPI app exposing the router as OpenAI- and Anthropic-compatible endpoints, with SSE streaming, plus the bundled vanilla SPA (no build step). |
| Contract | `contracts/types.py` | `Delegation` / `DelegationResult` — a bounded task contract: the remote returns a result, it does not run a tool loop. |

## Install

```bash
cd python
uv sync                      # or: pip install -e .
uv run pytest                # hermetic suite, no network needed
```

From the **repository root**, copy `outfall.config.example.json` to
`outfall.config.json` and fill in your providers, or point the router at any of the
other config locations.

> **Running from this checkout:** config discovery is relative to the current
> directory. The repository's `outfall.config.json` lives at the root, not in
> `python/`. From the root, use `uv run --project python outfall ...`; from
> `python/`, pass `--config ../outfall.config.json`. Commands below show the
> installed `outfall` binary for brevity.

## License

Apache-2.0 — see [LICENSE](LICENSE). (The 0.3.0 release was MIT.)

## Development

```bash
uv run pytest            # hermetic suite
uv run ruff check src tests
uv run mypy src          # strict
```

There is no build step and no bundler. The dashboard is a plain vanilla-JS/HTML/CSS
SPA committed as static assets under `python/src/outfall/gateway/site/` and
served directly by the gateway. Edit it in place and reload the browser.

Dependencies are kept minimal: `fastapi` + `uvicorn` + `httpx` + `pydantic`.
The worker's runtime is not a Python dependency: `outfall init` sets up an
Ollama worker when Ollama is present, or acquires a pinned `llama-server` and a
GGUF with `--llama-cpp`; either way it proves the worker and writes the config,
and the dashboard manages the models after that.

## Documentation

Everything lives in [`docs/`](docs/README.md) — that file is the index. The four to start
with: [`WHAT-IS-OUTFALL.md`](docs/WHAT-IS-OUTFALL.md) (the product in plain language: what
it is, what it does, and why), [`STATUS.md`](docs/STATUS.md) (where the product is now),
[`FAILURES.md`](docs/FAILURES.md) (what already went wrong on the training path, and the
rule that now guards it), and [`WORKER-MODES.md`](docs/WORKER-MODES.md) (the two modes in
detail).

## Use

```python
import asyncio

from outfall.core.config import ConfigManager
from outfall.core.router import Outfall


async def main() -> None:
    config = await ConfigManager.load()
    router = Outfall(config)

    res = await router.chat("what is the capital of france?")
    print(res.text)   # worker answers directly: "Paris."

    res2 = await router.chat("design a microservice architecture for my app")
    print(res2.text)  # worker says DELEGATE -> routed to the configured remote

    for event in res2.events:          # every phase is observable
        print(event.kind, event.data)


asyncio.run(main())
```

### Configuration (`outfall.config.json`, `~/.outfall/config.json`, `.outfallrc`)

```jsonc
{
  "local": {
    // Two worker hosts. "openai" is any OpenAI-compatible endpoint that returns
    // native tool calls — the local Ollama host (http://127.0.0.1:11434/v1) is the
    // default. "completions" is a llama.cpp server: a bare completion engine, so
    // Outfall renders the prompt and parses the reply itself (as in this example).
    // Both keep the worker contract; "ollama" and "node-llama-cpp" as provider
    // values are refused — see docs/WORKER-CONTRACT.md §3.
    "provider": "completions",
    "modelPath": "phi4-mini-Q4_K_M.gguf",   // the GGUF the server was started on
    "nCtx": 4096,                            // above phi4-mini's window, calls become prose
    "baseUrl": "http://127.0.0.1:8899/v1",
    "apiKey": ""                             // sent as a bearer token if the host needs one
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
    "defaults": { "maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120 }  // maxCost → hard output-token cap when provider pricing is set
  },
  "privacy": {
    "enabled": true,
    "mode": "redact",                // deterministic. "rewrite" is accepted for compatibility and behaves the same
    "blockOnCritical": true,         // hard-block outbound call if critical info survives redaction
    "patterns": [                    // extra enterprise patterns
      { "label": "codename", "regex": "project-blackrock", "severity": "critical" }
    ],
    "auditLogPath": "/var/log/outfall/audit.jsonl"
  },
  "legacyDelegation": false,         // accepted for compatibility; the gate turns off only with privacy.enabled=false
  "style": {                         // output-token savers (caveman / terse prompt directives)
    "worker": "none",                // "none" | "caveman" | "terse"
    "remote": "none"
  },
  "requestLog": {                    // JSONL usage log → `outfall usage`
    "enabled": false,
    "path": "~/.outfall/requests.jsonl"
  }
}
```

The registry is dynamic — providers can be added/removed at runtime via
`router.config.addProvider(...)` / `removeProvider(...)`, not just at startup.

### Events & cost

Every phase emits a `RouterEvent`, and `chat()` returns them on `result.events` (or streams them
through `ChatOptions(on_event=...)`). A `request` start/end pair names the path the turn took;
the rest are `text`, `ask_sent` / `ask_result`, `delegation_sent` / `delegation_result`,
`privacy_sanitized`, `crossing_recorded` / `crossing_result`, `context_compacted`,
`brief_incomplete`, `fallback`, `quota_skip`, `cost_update`, `error`. The `CostTracker` keeps a
per-tier breakdown — worker (local, $0) vs remote (frontier, real money).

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
- **Usage analytics** — optional JSONL request log; `outfall usage` prints totals,
  per-provider spend, failures, and a 14-day trend.

## Gateway — OpenAI + Anthropic compatible endpoints

`Outfall` can be exposed as a drop-in server for existing OpenAI and Anthropic SDKs/clients.
The gateway is built on **FastAPI**; the SSE streaming handlers are async generators that write
directly to the raw response, so live output is untouched by framework overhead.

| Endpoint | Protocol | Streaming |
|---|---|---|
| `POST /v1/chat/completions` | OpenAI Chat | SSE (`stream: true`) |
| `POST /v1/responses` | OpenAI Responses (stateless; Codex-style clients) | SSE |
| `POST /v1/messages` | Anthropic | SSE (`stream: true`) |
| `POST /v1/messages/count_tokens` | Anthropic (advisory estimate) | — |
| `GET /v1/models` | both | shape sniffed from `x-api-key` header |
| `GET /v1/capabilities` | — | JSON field contract a harness codes against |
| `GET /health` | — | liveness |

```bash
# from the repository root
uv run --project python outfall serve --config outfall.config.json \
  --port 8787 --api-key sk-local                     # http://127.0.0.1:8787
```

```python
import asyncio
import os

from outfall.core.router import Outfall
from outfall.gateway.gateway import LlmGateway


async def main() -> None:
    router = await Outfall.init()
    gateway = LlmGateway(router, port=8787, auth_token=os.environ.get("API_KEY"))
    port = await gateway.start()
    print(f"listening on http://127.0.0.1:{port}")


asyncio.run(main())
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
# from the repository root
uv run --project python outfall chat --config outfall.config.json "write a haiku about routers"
uv run --project python outfall chat --config outfall.config.json "build me a full blog platform"
uv run --project python outfall serve --config outfall.config.json \
  --port 8787 --api-key sk-local   # then point OpenAI/Anthropic clients at it
```

### Offline scripted demo

For a fast demo with no provider key and no model download, run the scripted
harness. The worker and frontier replies are canned; the gateway, routing,
privacy gate, vault, audit log and dashboard are the real implementation.

```bash
cd python
uv run python tools/demo_offline.py
```

Open the dashboard URL it prints and ask something containing a path or email:

```text
Refactor /home/you/project/auth.py and email alice@corp.com
```

The terminal prints the brief the frontier model actually received (`[file]`,
`[email]`), while the answer you see has the original values restored locally.
The demo writes its config and audit log under `/tmp/outfall-demo-*` and never
touches your real config.

To show the dashboard from another device on the LAN, bind all interfaces. The
script prints a LAN URL and generates a random token for this run:

```bash
uv run python tools/demo_offline.py --host 0.0.0.0
```

## CLI

Installed as `outfall` (or `uv run outfall` from `python/` in this repo):

```bash
outfall chat "write a haiku about routers"   # one-shot, or no arg for an interactive REPL
outfall status                                # worker / remotes / privacy / quotas / cost
outfall audit --limit 20 --outcome blocked    # tail the privacy audit log
outfall config --json                         # merged config, secrets redacted, validated
outfall usage                                 # usage analytics: per-provider spend + 14-day trend
outfall serve --port 8787 --api-key sk-local  # gateway + dashboard
outfall connect pi --url http://127.0.0.1:8787 # add the router to pi's models.json
outfall kill                                 # stop serve instances (TERM → KILL) from anywhere
```

From this checkout, prefix those with `uv run --project python` (run at the repo
root) and add `--config outfall.config.json` if you have moved the config.

Every command accepts `--config <path>` to point at a specific config file.

`serve` shuts down gracefully on Ctrl+C or SIGTERM (closes the gateway, drops SSE
streams) — so it can be stopped with `kill`, `systemctl`, or a supervisor without
leaving a port or orphans behind. `outfall kill` finds every running
`serve` instance (any binary name starting with `outfall`), sends SIGTERM,
escalates to SIGKILL after 2s, and reports what it stopped; `kill --force`
skips straight to SIGKILL.

## Dashboard

`outfall serve` also serves the dashboard — a Swiss instrument-panel control room
(vanilla JS + HTML + CSS, no framework, no build step) at `http://127.0.0.1:8787/dashboard`
(reuses the gateway's auth; when `--api-key` is set, open it with `?token=YOUR_API_KEY`):

| View | What it shows |
|---|---|
| Status | One-glance state and the live request diagram. First run opens a 3-step setup ("pick a local runner → pick a model → start the worker") |
| Chat | Send a request the way a client would; every answer reports the route it took |
| Models | Weights on disk; add one, then load it on the Worker tab |
| Runtimes | vLLM (servers / cloud GPU boxes) and llama.cpp (laptops / local) worker engines, plus Unsloth: detect, launch, read the log |
| Worker | The local model that answers first — a managed vLLM or llama.cpp server, or an OpenAI-compatible endpoint |
| Provider keys | One key per vendor, masked after saving; live test and model discovery |
| Events | Live router trace over SSE: asks, privacy, delegation, crossings |
| Usage | Requests, model calls, tokens and cost by tier and provider — the same numbers `outfall usage` prints |
| Privacy audit | What left the machine, and whether it was generalised, redacted, or blocked |
| Crossings | The prepared record written before every provider call, the result, and the kept fraction |
| Decisions | The shadow record of each routing choice and the signals it saw; never read back to route |
| Config | Point-and-click edits of the whole configuration, with an advanced-JSON patch editor for the rest |

Narrowing changes — disabling the privacy gate, stopping the critical block, removing
patterns — require explicit confirmation in the UI; `serve --read-only` locks every form.

The SPA is plain static assets under `python/src/outfall/gateway/site/`.
There is no dev server and no bundler — edit `index.html` / `app.js` / `styles.css`
in place and reload the browser.

Backing API: `GET /api/status`, `GET /api/audit`, `GET/POST /api/config`, `GET /api/events` (SSE).

## Scope discipline

This package is deliberately **not** a coding agent toolkit:
- **no tool executor** — no registry, no allow-list, no text protocol. Model text is
  inert here. The agent loop belongs to the harness that drives this router; the router
  only relays the harness's tool definitions and tool calls to and from the **local**
  worker, and building an executor here is what broke it before
- **tool turns stay local** — a request carrying `tools` or tool history is the harness's
  whole conversation, not a worker-authored handover, so the conversation never takes the
  remote path. A stuck worker may still borrow a *plan* with a brief it wrote (gate +
  ledger), and `model: "local"` disables even that. An explicit remote target on a tool
  turn is rejected with a 400
- the CLI is subcommands and plain text; the dashboard is one self-contained page — no TUI
  framework, no per-user frontend build (the SPA is bundled once at release time)
- the model lifecycle is ours, because the runtime is: `outfall init` (or the
  dashboard) sets up and proves the worker — an Ollama host when present, a pinned
  `llama-server` + GGUF with `--llama-cpp` — and the completion host receives the
  prompt bytes verbatim, since a sidecar that templates the tools block cannot host
  the protocol-trained worker (`docs/WORKER-CONTRACT.md` §3)
- the remote stays a specialist, not an agent: it receives a thin worker-authored
  handover for a prose task, and there is no remote tool path to widen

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

which states exactly which request fields are honoured. `tools` and `tool_choice`
are honoured on the local route; anything it cannot honour — `stop`, `seed`,
`response_format`, `n`, the penalty fields — is **rejected with a 400 naming the
field**, never silently dropped. That is deliberate: a harness that quietly gets
different behaviour than it asked for is the failure mode that cost this project
its context-window bug.

The split: **your harness owns the tool loop and sessions. The router keeps the
worker, the escalate-or-answer decision, the privacy gate, quotas, and the
audit.** See [`docs/HARNESS-INTEGRATION.md`](docs/HARNESS-INTEGRATION.md).
