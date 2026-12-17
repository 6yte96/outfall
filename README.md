# outfall

> **Beta** — the core loop, gateway, CLI and dashboard are functional and tested. The
> measured cloud worker (`Qwen4-35B-A3B-FP8` on one H100, vLLM) clears the 80 % six-tool
> bar at **87.5 %** (n = 32); laptop workers remain model-dependent (see
> [`docs/STATUS.md`](docs/STATUS.md)). Minor breaking changes are expected before 1.0.

Outfall is a **local-first AI agent with a frontier boundary** for developers and teams who
want a small worker model to answer first and a frontier model to see only what the worker
authored. It ships as a library, an OpenAI/Anthropic-compatible gateway, a CLI, and a bundled
dashboard control plane — all pure Python, with no Node toolchain or build step.

The premise is simple: **the worker answers every request first**. When work genuinely needs
more, it leaves only through a deterministic **privacy gate** (generalise machine context →
redact credentials → rescan → block) and a **prepared crossing ledger** written before the
provider is called. The conversation itself never crosses. The harness driving Outfall owns
the agent loop and tool calls; Outfall relays tools to the local worker and never executes them.

## The invariant

> **The worker authors every byte that leaves the machine.**

| | **Mode 1 — Guide** | **Mode 2 — Delegated** |
|---|---|---|
| Who works | the **worker**, using a teacher's procedure | a **frontier model** the worker drives |
| What leaves | a goal-shaped envelope only | the worker's **brief** — a task, not a conversation |
| Use it when | you want a procedure instead of the worker's own attempt | the work genuinely needs stronger reasoning |
| Repeat cost | **$0** while the local knowledge note is fresh (default 30 days) | normal provider cost |

- **Guide** has explicit entry points (`model: "guide"`, `?ask …`, `target: {mode: "ask"}`) plus
  two bounded paths: a worker-emitted `ASK {...}` on a prose turn gets one recovery turn when a
  teacher is configured, and a relay turn can auto-ask on a failed tool result when
  `teacher.autoAsk` is set (`"on-tool-error"`; off by default). The returned guide is kept as a
  local knowledge note. On a local tool turn, the router can also offer its own `outfall_consult`
  tool when a frontier is available.
- **Delegated** work crosses only as a thin handover the worker wrote. Empty, whole-task and
  over-4,000-character handovers are refused; a brief that depends on material carries a
  bounded slice (or gets one corrective turn). A specialist answer is never rewritten — an
  optional `delegation.handback: true` gives the worker one short readback under
  `**Worker's read**`.
- **Private and local-only are absolute.** `x-outfall-private: true`, the body marker
  `{"outfall": {"private": true}}`, or `privacy.defaultPrivate` means no sanitizer, teacher,
  provider, crossing or audit row. `model: "local"` (and the worker's model id) never crosses
  either — including on `DELEGATE`, `ASK`, failed-tool auto-ask, consult and tool turns.
- **The gate is the floor, not the feature.** The worker authors the outbound text; the
  deterministic gate runs regardless of what it wrote, so untrusted content cannot talk its way
  across the boundary. Full detail: [`docs/WORKER-MODES.md`](docs/WORKER-MODES.md).

## How it fits together

```
harness / CLI / SDK
        │  OpenAI Chat, OpenAI Responses, Anthropic Messages (SSE, tools relayed)
        ▼
  Outfall gateway  ── auth ── routes ── events ── dashboard
        │
        ├─▶ local worker (vLLM server / cloud GPU  or  llama.cpp laptop)
        │       ├─ answer directly ─────────────────────────────▶ client
        │       ├─ DELEGATE <brief> ─▶ privacy gate ─▶ prepared ledger row ─▶ frontier specialist
        │       │                                              └─▶ answer (optional Worker's read)
        │       └─ guide / ASK / consult ─▶ privacy gate ─▶ prepared ledger row ─▶ teacher
        │                                                     └─▶ instruction applied locally
        └─ every turn emits RouterEvent; crossings + audit stay on this machine
```

Outfall owns the privacy gate, routing decision, guard behaviour, quota/cost accounting and
delegation contract. **The calling harness owns the agent loop, sessions and tool execution.**
Model text is inert here: the router relays structured `tool_calls` and never executes a tool.

## What is verified

- **Measured cloud worker:** `Qwen4-35B-A3B-FP8` (revision `96ea0a85…`) on **one H100 80 GB**
  with the Qwen4 vLLM image (observed vLLM `0.1.dev26393+gf247de72b`, `qwen4` tool/reasoning
  parsers, `nvfp4` KV, served context **262,144**).
- **Scorecard** (full 96-row chat set, 72 six-tools rows; baseline and `--required` arms
  identical): `six_tool_call%` **87.5** (n=32, bar ≥ 80); `structured_call%` 100 (n=44);
  `no_tool_needed%` 100 (n=24); `tool_absent%` 100 (n=4); `overall%` 75.0 (n=96);
  `held_out_overall%` 100 (n=32); 155.3 tok/s baseline. The stock phi4-mini demo baseline
  remains 37.5 % — laptop worker quality depends on the local model you run.
- **256k context proof:** 258,793 prompt tokens answered the needle in 8.95 s with no OOM.
- **Hybrid E2E:** local answer, worker-authored delegate with prepared + result ledger rows,
  guide teacher path, private `guide` refused with 400 before SSE, private/local turns with zero
  crossings, no-provider normal completion, mid-turn worker stop clean error; crossings CLI
  and `/api/crossings` agree. Pi plan/implement demo writes both files and passes a real
  `1 passed` pytest; the full dossier delegate returns 200 with `**Worker's read**`.
- **Suite and packaging:** 1,131 hermetic tests pass; `ruff` and `mypy --strict` clean; wheel
  and sdist pass `twine check` and clean-venv install smoke; metadata is `Apache-2.0` /
  version `0.3.1`.
- **Privacy corpus:** 0/23 leaks and 0/25 over-redactions, asserted at zero.

More context: [`docs/STATUS.md`](docs/STATUS.md) and
[`docs/WHAT-IS-OUTFALL.md`](docs/WHAT-IS-OUTFALL.md).

## Install

**Release status:** **0.3.1** is the current release (Apache-2.0); the previous 0.3.0
release is yanked. The GitHub release `v0.3.1` carries the verified wheel and sdist assets;
until `0.3.1` is published to PyPI, install the release wheel directly:

```bash
pip install https://github.com/6yte96/outfall/releases/download/v0.3.1/outfall-0.3.1-py3-none-any.whl
```

Or install from the tagged source/built wheel below and check `pip show outfall` is `0.3.1`.

From a checkout of tag `v0.3.1` (the current working tree):

```bash
cd python
uv sync                      # or: pip install -e .
uv run outfall --help
uv run pytest -q             # 1,131 hermetic tests, no network needed
```

Once 0.3.1 is live on PyPI:

```bash
uv tool install outfall==0.3.1    # or: pip install outfall==0.3.1
outfall --help
```

### 60-second quickstart

```bash
cd python
uv run outfall init            # set up a worker: Ollama if present, or --llama-cpp to fetch llama.cpp + GGUF
uv run outfall                 # start the gateway; prints the token and dashboard URL
uv run outfall chat "summarise this in one sentence: the deploy failed after the tests passed"
```

`outfall init` proves the worker and writes `outfall.config.json` beside you. `outfall` /
`outfall serve` starts the API and dashboard on `127.0.0.1:8787`. **Point any harness at the
base URL — Pi is not required:**

```bash
# OpenAI Chat / Responses-compatible clients and SDKs
# base_url = http://127.0.0.1:8787/v1   api_key = <gateway token>   model = router
export OPENAI_BASE_URL=http://127.0.0.1:8787/v1
export OPENAI_API_KEY=sk-local

# Anthropic Messages-compatible clients (Claude Code, Anthropic SDKs)
export ANTHROPIC_BASE_URL=http://127.0.0.1:8787
export ANTHROPIC_API_KEY=sk-local
# model = router
```

Any harness that can set one of those base URLs can connect with no adapter. The exact
honoured fields are at `GET /v1/capabilities`; per-harness recipes and their certification
status (Certified / Recipe / Gap) are in
[`docs/HARNESS-ARCHITECTURE.md`](docs/HARNESS-ARCHITECTURE.md) §6. Pi remains available as an
optional reference client via `outfall connect pi`, not as a requirement.

From the repository root, use `uv run --project python outfall …` or pass
`--config ../outfall.config.json`; see [`docs/DEMO.md`](docs/DEMO.md) for the full local demo.

## Worker engines and configuration

Outfall's managed engine order is **vLLM first** (`local.provider: "openai"`, servers / cloud GPU
boxes) and **llama.cpp second** (`local.provider: "completions"`, laptops / local machines).
Ollama remains `outfall init`'s zero-install compatibility host. A worker host is a trust
boundary: a rented GPU box is "a host you control", not a laptop; use synthetic/approved data,
keep auth on, and stop/delete the host when done.

`outfall.config.json` (gitignored) is searched in the working directory, then
`~/.outfall/config.json` / `.outfallrc`, or pass `--config <path>`. Minimal examples:

```jsonc
// Cloud / server worker (vLLM OpenAI-compatible endpoint; measured Qwen4 recipe)
"local": {
  "provider": "openai",
  "modelPath": "qwen4-35b-a3b",
  "nCtx": 262144,
  "baseUrl": "https://<your-worker-host>/v1",
  "apiKey": "<Modal Proxy Token or vLLM API key>",
  "reasoningEffort": "none"
}
```

```jsonc
// Laptop / local worker (llama.cpp bare completion host)
"local": {
  "provider": "completions",
  "modelPath": "phi4-mini-instruct-q4_k_m.gguf",
  "nCtx": 4096,
  "baseUrl": "http://127.0.0.1:8899/v1"
}
```

A full configuration shape (providers, delegation fallback chains, quotas, privacy, logging)
is in [`outfall.config.example.json`](outfall.config.example.json). Provider keys are
masked in responses and never printed by the CLI; keep real keys out of git.

```jsonc
"providers": [
  {
    "type": "openai-compat",           // or "anthropic"
    "name": "deepseek",
    "apiKey": "sk-...",
    "baseUrl": "https://api.deepseek.com/v1",
    "models": ["deepseek-chat"],
    "defaultModel": "deepseek-chat",
    "pricing": { "inputPerMtok": 0.27, "outputPerMtok": 1.1 },
    "enabled": true
  }
],
"delegation": {
  "targets": [],
  "fallback": [{ "provider": "deepseek", "model": "deepseek-chat" }],
  "defaults": { "maxCost": 0.5, "maxIterations": 3, "timeoutSec": 120 },
  "handback": true
},
"privacy": {
  "enabled": true,
  "mode": "redact",                    // deterministic; "rewrite" is a compatibility alias
  "blockOnCritical": true,             // block if critical info survives redaction
  "auditLogPath": "~/.outfall/audit.jsonl"
}
```

Provider accounts, quotas, fallback chains, style directives, request logging and the shadow
decision log are described in [`docs/STATUS.md`](docs/STATUS.md),
[`docs/MODEL-RUNNERS.md`](docs/MODEL-RUNNERS.md) and the
[config example](outfall.config.example.json).

## Gateway — OpenAI + Anthropic compatible

`outfall serve` exposes the router as a FastAPI gateway with SSE streaming. All three chat
surfaces share model resolution, tools relay and the privacy contract.

| Endpoint | Protocol | Notes |
|---|---|---|
| `POST /v1/chat/completions` | OpenAI Chat | SSE; tools relayed to the local worker |
| `POST /v1/responses` | OpenAI Responses (stateless) | SSE; Codex-style clients; function/custom tools |
| `POST /v1/messages` | Anthropic Messages | SSE; `tool_use` / `tool_result` |
| `POST /v1/messages/count_tokens` | Anthropic | advisory estimate |
| `GET /v1/models` | OpenAI / Anthropic shapes | includes `router`, `local`, `guide` and configured providers |
| `GET /v1/capabilities` | JSON | the exact harness field contract |
| `GET /health`, `GET /healthz` | plain | liveness |

Auth is `Authorization: Bearer <token>` or `x-api-key`; `--api-key` is full scope and
`--llm-key` covers `/v1/*` only. Query-string tokens are not an API auth method — the dashboard
page reads `?token=` once, moves it to a header and strips it from the URL.

### Choosing a route with `model`

| `model` | Behaviour |
|---|---|
| `router` (default / empty) | Worker first; a prose turn may delegate via the worker-authored brief. Tool turns stay local. |
| `local` or the worker's model id | Worker only: never delegates or calls a teacher; a dead end returns a normal 200 completion + `fallback`, never a crossing or 500. |
| `guide` (alias `ask`) | Teacher path: local knowledge cache first, then one frontier procedure with an `ask` ledger row. Private requests get **400** before SSE. |
| `<provider>` or `<provider/model>` | Force one remote provider for a **prose** turn; the gate still runs. A tools turn is **400** (remote tool relay is retired). |
| anything else | Worker first (auto resolution). |

**Private mode** wins over every teacher/remote path. Send `x-outfall-private: true` (or
`{"outfall": {"private": true}}`) and nothing crosses: no sanitizer, teacher, provider,
crossing or audit row. Unsupported request fields are rejected with a 400 naming the field
rather than silently dropped; `GET /v1/capabilities` is the authoritative list. A field that
cannot be honoured is never quietly ignored.

### Python library

```python
import asyncio

from outfall.core.config import ConfigManager
from outfall.core.router import Outfall


async def main() -> None:
    config = await ConfigManager.load()
    router = Outfall(config)

    res = await router.chat("what is the capital of france?")
    print(res.text)          # local worker answers directly

    for event in res.events:  # every phase is observable
        print(event.type, event.data)


asyncio.run(main())
```

## CLI and dashboard

```bash
outfall init                         # set up and prove a worker (Ollama, or --llama-cpp)
outfall serve --port 8787 --api-key sk-local   # gateway + dashboard
outfall chat "write a haiku about routers"     # one-shot or interactive REPL
outfall status                       # worker / remotes / privacy / quotas / cost
outfall connect pi                   # merge provider block into pi's models.json
outfall crossings                    # prepared + result crossing ledger
outfall audit --limit 20 --outcome blocked     # privacy audit tail
outfall usage                        # per-provider spend + 14-day trend
outfall config --json                # merged config, secrets redacted
outfall validate                     # config diagnostics
outfall kill                         # stop serve instances (TERM → KILL)
```

`outfall serve` serves the dashboard at `/dashboard` — a plain vanilla HTML/CSS/JS SPA under
`python/src/outfall/gateway/site/` with no build step. Views cover status and request diagram,
chat, models, runtimes (vLLM servers / llama.cpp laptops / Unsloth), worker control, provider
keys, live events, usage, privacy audit, crossings, shadow decisions and config. Configure
`serve --read-only` to lock control-plane writes; danger actions need explicit confirmation.

## Demo

For a five-minute, no-key, no-download walkthrough, run the offline scripted demo. The worker
and frontier replies are scripted; the gateway, router, privacy gate, vault, audit log,
crossing ledger and dashboard are the real implementation.

```bash
cd python
uv run python tools/demo_offline.py
```

Paste a prompt containing a path or email (for example
`Refactor /home/you/project/auth.py and email alice@corp.com`) in the dashboard Chat. The
terminal prints the exact outbound brief (`[file]`, `[email]`) while the answer restores the
original values locally. For the real local/model demo (llama.cpp or Ollama), follow
[`docs/DEMO.md`](docs/DEMO.md).

## Scope and non-goals

- **Not an agent loop.** Outfall does not execute tools. The harness owns the loop, sessions
  and tool execution; Outfall relays tool definitions and calls to and from the **local**
  worker. Tool turns never take the remote path. On tool turns, `model: "local"` disables even
  the plan-borrowing path; a remote tool target is a 400.
- **Not a hosted service or multi-tenant product.** State (quota, audit, crossing ledger,
  request log, decision log) is single-process, file-based; there is no SSO, approval flow or
  fleet management.
- **Not vision or file-input capable yet.** The worker is text-only; image/audio/file inputs
  are refused rather than silently dropped. MCP is planned, not built.
- **Not a trained model release.** The measured quality above is stock Qwen4 with its runtime
  named; the fine-tuned adapter and learning loop are later work. See
  [`docs/FAILURES.md`](docs/FAILURES.md) for the training traps already paid for.
- **No price or “100 % local” guarantee.** The kept-fraction figure is a character ratio from a
  run, not a savings claim. A rented worker host is a trust boundary: “a host you control”,
  not a laptop.

## Development

```bash
cd python
uv run pytest -q                    # 1,131 hermetic tests (no network/daemon/GitHub)
uv run ruff check src tests tools   # lint
uv run mypy src                     # strict types
uv sync --frozen && uv build        # wheel + sdist
uvx twine check dist/*
```

The product is **pure Python** (`requires-python >= 3.12`): FastAPI + uvicorn, pydantic,
asyncio, httpx. There is no bundler, no Node toolchain and no generated frontend; the dashboard
is static assets under `python/src/outfall/gateway/site/`. The package source lives in
`python/src/outfall/`; hermetic tests in `python/tests/`; tooling/evaluation helpers in
`python/tools/`. The marketing site is a separate Next.js repository, deliberately not in this
tree.

## Documentation

The full index is [`docs/README.md`](docs/README.md). Start with:

- [`docs/WHAT-IS-OUTFALL.md`](docs/WHAT-IS-OUTFALL.md) — the product in plain language
- [`docs/STATUS.md`](docs/STATUS.md) — what is verified, measured and next
- [`docs/WORKER-MODES.md`](docs/WORKER-MODES.md) — Guide/Delegated modes and authorship invariant
- [`docs/HARNESS-INTEGRATION.md`](docs/HARNESS-INTEGRATION.md) — the harness contract and wire fields
- [`docs/WORKER-CONTRACT.md`](docs/WORKER-CONTRACT.md) — worker wire format and measurements
- [`docs/MODEL-RUNNERS.md`](docs/MODEL-RUNNERS.md) — vLLM vs llama.cpp worker engines
- [`docs/DEMO.md`](docs/DEMO.md) — run the demo; what real runs proved
- [`docs/ARCHITECTURE-LENS.md`](docs/ARCHITECTURE-LENS.md) — ownership, privacy and decision rules

## License

Apache-2.0 — see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE). The 0.3.0 release was MIT and
is yanked.
