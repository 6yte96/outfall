# Local Model Command Center — model runners

The dashboard is a control plane for the machine's local models, not a status
page. Three runners converge on the same thing — a local OpenAI-compatible
endpoint — so the router's worker stack, ASK/privacy/delegation pipeline never
changes: the panel just points `config.local` at whichever runner is live.

## Runners

| runner     | role                   | detection                                                | managed process            |
|------------|------------------------|----------------------------------------------------------|----------------------------|
| `ollama`   | daemon + library       | HTTP probe `GET /api/version` · `ollama` binary          | `ollama serve` (one click) |
| `llama.cpp`| GGUF server            | `llama-server` binary (PATH or env) · models dir scan    | `llama-server` subprocess  |
| `unsloth`  | GGUF builder (not a server) | `import unsloth` probe via `python3` (env override)  | conversion subprocess      |

### Environment

| var                          | default                          |
|------------------------------|----------------------------------|
| `ALONE_ROUTER_OLLAMA_URL`    | `http://127.0.0.1:11434`         |
| `ALONE_ROUTER_MODELS_DIR`    | `~/.alone-router/models`         |
| `ALONE_ROUTER_LLAMACPP_BIN`  | `llama-server` via PATH          |
| `ALONE_ROUTER_UNSLOTH_PYTHON`| `python3`                        |

## Smart launch

`POST /api/runner/launch {model, runner?, nCtx?, nGpuLayers?}` picks the runner
from the model (ollama library name → ollama; `.gguf` → llama.cpp), and the
flags from the hardware probe (`nvidia-smi` present → full offload `-ngl -1`,
CPU-only → `-ngl 0` + conservative ctx 4096). The chosen config is hot-applied
through `router.apply_config` — the worker reloads live, no gateway restart.

## Endpoints (auth: same bearer/x-api-key/?token= as the rest; read-only
gateways get 403 on every POST)

| method | path                    | body / notes                                       |
|--------|-------------------------|----------------------------------------------------|
| GET    | `/api/runners`          | snapshot: hardware, runners, models, tasks, worker |
| GET    | `/api/models`           | unified model library                              |
| POST   | `/api/models/pull`      | `{model}` → ollama pull (task, live progress)      |
| POST   | `/api/models/download`  | `{repo, file}` → HuggingFace GGUF (task)           |
| POST   | `/api/models/convert`   | `{repo, quant}` → unsloth → GGUF (task)            |
| POST   | `/api/models/upload`    | multipart `.gguf` from the browser (40 GB cap)     |
| POST   | `/api/runner/launch`    | `{model, runner?, nCtx?, nGpuLayers?}` smart launch|
| POST   | `/api/runner/stop`      | stop the managed llama.cpp server                  |
| POST   | `/api/runners/boot`     | `{runner}` start daemon / validate binary          |

Long operations (pull/download/convert) return immediately and report progress
in the `tasks` ledger inside the snapshot; the SPA renders them as progress
bars. Task statuses: `queued → pulling/downloading/converting → done|error`.

## Dashboard

`/dashboard` now serves the bundled command center (`gateway/site/` — plain
HTML/CSS/JS, no build step). Layout:

- **runners** — per-runner card: status dot, binary/endpoint, one-click pull /
  HF download / unsloth convert / upload, daemon boot
- **model library** — unified table with per-row `launch`
- **worker** — live config, ctx/gpu controls, reload/stop
- **event console** — SSE `/api/events` stream with filters (ask / delegate /
  privacy / tool / error)
- **footer** — task progress bars, hardware probe, read-only badge

The old React dashboard stays buildable in `dashboard/` but is no longer
served; set `ALONE_ROUTER_DASHBOARD_DIR` to a directory to override `site/`.

## Verified end-to-end (dev machine, CPU only)

`boot ollama daemon → pull qwen2.5:0.5b (progress 1→100) → launch (CPU probe →
ctx 4096) → worker loaded → chat via /v1/chat/completions → "12*8 = 96"`