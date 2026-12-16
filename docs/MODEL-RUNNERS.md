# Local Model Command Center — model runners

The dashboard is a control plane for the machine's local models, not a status
page.

> **Two managed worker engines, in order: vLLM first, llama.cpp second.**
> **Deployment rule: vLLM is for servers / cloud GPU boxes; llama.cpp is for
> laptops / local machines.**
>
> 1. **vLLM** — server / cloud GPU worker engine. It speaks the
>    OpenAI-compatible chat endpoint and returns native tool calls, so its
>    worker config is `local.provider: "openai"` (ADR-001;
>    `core/runners/vllm.py`).
> 2. **llama.cpp** — laptop / local worker engine. `llama-server` serves a GGUF
>    as a bare completion engine (`local.provider: "completions"`); Outfall
>    renders and parses the worker protocol itself (`WORKER-CONTRACT.md` §3;
>    `core/runners/llamacpp.py`).
>
> Ollama stays a zero-install compatibility host for `outfall init` (also
> `provider: "openai"`); it is not a managed runner. Every launch path in
> `core/runners/` is checked by `tests/worker_host_conformance_test.py` to
> write only the sanctioned providers (`openai` or `completions`).

The runners still converge on the same thing — a local OpenAI-compatible
endpoint — so the router's worker stack and the ASK/privacy/delegation pipeline
never change: the panel just points `config.local` at the live server.

## Runners

| runner     | role                   | detection                                                | managed process            |
|------------|------------------------|----------------------------------------------------------|----------------------------|
| `vllm`     | server / cloud GPU engine (1st) | `vllm` binary (PATH or `OUTFALL_VLLM_BIN`)        | `vllm serve` subprocess    |
| `llama.cpp`| laptop / local engine (2nd) | `llama-server` binary (PATH or env) · models dir scan | `llama-server` subprocess  |
| `unsloth`  | GGUF builder (not a server) | `import unsloth` probe via `python3` (env override)  | conversion subprocess      |
| `codespace`| the same llama.cpp, hosted elsewhere | authenticated `gh` CLI (`gh auth status`) | codespace + `gh cs ports forward` |

### Environment

| var                          | default                          |
|------------------------------|----------------------------------|
| `OUTFALL_MODELS_DIR`    | `~/.outfall/models`         |
| `OUTFALL_VLLM_BIN`      | `vllm` via PATH                  |
| `OUTFALL_VLLM_LOG_DIR`  | `~/.outfall/logs`                |
| `OUTFALL_LLAMACPP_BIN`  | `llama-server` via PATH          |
| `OUTFALL_UNSLOTH_PYTHON`| `python3`                        |
| `OUTFALL_GH_BIN`        | `gh` via PATH                    |
| `OUTFALL_CODESPACE_NAME`| `outfall-worker` (display name)  |
| `OUTFALL_CODESPACE_HOME`| `$HOME` inside the codespace     |

## Smart launch

`POST /api/runner/launch {model, runner?, nCtx?, nGpuLayers?, toolParser?, kvDtype?, tensorParallel?}`
launches a worker on one of the two managed engines:

- `runner: "vllm"` — starts `vllm serve <model>` (a Hugging Face model id or
  directory), waits for `/v1/models` and one probe completion, then patches
  `local.provider: "openai"` with the served URL. Defaults:
  `toolParser: "qwen3_xml"` (pass `""` to omit the tool-call flags), `nCtx`
  from the hardware probe unless given; `kvDtype` and `tensorParallel` are
  optional.
- `runner: "llama.cpp"` (or a `.gguf` model) — serves a GGUF on `llama-server`
  and takes the flags from the hardware probe (`nvidia-smi` present → full
  offload `-ngl -1`, CPU-only → `-ngl 0` + conservative ctx 4096), patching
  `local.provider: "completions"`.

With no `runner`, a GGUF pick goes to llama.cpp and any other model id goes to
vLLM when a `vllm` binary is present (llama.cpp otherwise). The chosen config
is hot-applied through `router.apply_config` — the worker reloads live, no
gateway restart.

## Endpoints (auth: same bearer/x-api-key/?token= as the rest; read-only
gateways get 403 on every POST)

| method | path                    | body / notes                                       |
|--------|-------------------------|----------------------------------------------------|
| GET    | `/api/runners`          | snapshot: hardware, runners, models, tasks, worker |
| GET    | `/api/models`           | unified model library                              |
| POST   | `/api/models/download`  | `{repo, file}` → HuggingFace GGUF (task)           |
| POST   | `/api/models/convert`   | `{repo, quant}` → unsloth → GGUF (task)            |
| POST   | `/api/models/upload`    | multipart `.gguf` from the browser (40 GB cap)     |
| POST   | `/api/runtime/acquire`  | `{accelerator?, build?, download?}` → get and prove a `llama-server` (task) |
| POST   | `/api/runner/launch`    | `{model, runner?, nCtx?, nGpuLayers?, toolParser?, kvDtype?, tensorParallel?}` smart launch (`runner`: `vllm` or `llama.cpp`) |
| POST   | `/api/runner/stop`      | stop the managed vLLM / llama.cpp server           |
| POST   | `/api/runners/boot`     | `{runner}` validate the `vllm` or `llama-server` binary |
| GET    | `/api/runners/log?runner=vllm\|llama.cpp` | tail the managed engine log — survives the process |
| GET    | `/api/codespace`        | live inventory: `gh`, codespaces, tunnel (network) |
| POST   | `/api/codespace/up`     | `{codespace?, repo?, machine?, idleTimeout?, modelUrl?, modelId?, llamaBuild?, llamaTarball?, nCtx?, remotePort?, localPort?, create?}` → task |
| POST   | `/api/codespace/down`   | `{stop?, delete?}` · `delete` needs `x-confirm-danger` |
| GET    | `/api/codespace/log`    | remote `llama-server.log` + the runner's own trace  |

Long operations (download/convert/acquire/codespace-up) return immediately and
report progress in the `tasks` ledger inside the snapshot; the SPA renders them
as progress bars. Task statuses: `queued → downloading/converting/starting →
done|error`.

## Codespace worker host

A fourth "runner" that is not on this machine. Any box with an authenticated
`gh` can host the worker model in a GitHub Codespace: the gateway creates or
reuses one, installs llama.cpp + the GGUF there, starts `llama-server` on
loopback, and forwards that port back to a free local port. The router is then
pointed at `http://127.0.0.1:<local>/v1` with `provider: "completions"` — the
same worker stack, just 2 compute-hours away.

- **Reuse first.** `$HOME` persists across stop/start, so the 2.4 GB model is
  downloaded once per codespace, ever. `up` starts a stopped codespace over the
  REST API, bootstraps in an idempotent shell script, then opens the tunnel and
  *only then* patches `config.local` — runtime-only, like every launch path: the
  config *file* stays the user's.
- **The bootstrap is idempotent and context-aware.** It reuses a running
  server only if the `/props` context matches what was asked for; otherwise it
  restarts it. A live server with the wrong context would silently truncate
  turns the router's context guard had already allowed.
- **The context default is the model's window, not a capacity knob.** `nCtx`
  defaults to **4096**, phi4-mini's `rope.scaling.original_context_length`.
  Above it llama.cpp stops using Phi's short-rope factors and picks the
  long-rope ones (`llama_model::get_rope_factors`, b11724) — a different
  positional encoding. Measured with identical prompt bytes on the pinned
  build and GGUF: n_ctx 4096 → the canonical call 15/15, 4097 → prose 0/3,
  8192 → prose 0/20; through the gateway itself, `tool_calls` at 4096 and prose
  at 8192. A larger `nCtx` is still allowed — another GGUF or a fine-tune may
  be fine up there — but the task detail says what it measured, because a
  worker host whose calls quietly stop being calls is worse than a smaller
  context.
- **Cost.** A 2-core box bills 2 core-hours per hour (free tier: 120/month), so
  `down` defaults to stopping the codespace, and `create` defaults to
  `--idle-timeout 30m`. Deleting is the only irreversible option here.
- **Three `gh` quirks are load-bearing** (measured, gh 2.46):
  `gh cs ssh` returns exit code 0 for a remote failure; an inline command makes
  it swallow the first output line; and it *hangs* rather than failing or
  starting a stopped codespace. So scripts are piped on stdin, report their own
  status in an `OF:EXIT:<code>` marker the runner parses, and waking a codespace
  goes through `POST /user/codespaces/{name}/start` + state polling.
- **Tests never touch the network.** `tests/codespace_test.py` puts a fake `gh`
  on disk that records every invocation, keeps a codespace inventory, and
  *executes the SSH script locally* against loopback stand-ins — so the
  bootstrap script itself (idempotency, context read-back, exit marker) is
  under test, and a stray external URL fails fast instead of downloading GBs.

## Colab worker host

The codespace pattern on a Google Colab GPU, in one pasted cell:
[`kaggle/colab_worker.py`](../kaggle/colab_worker.py). The same shape —
pinned build `b11724`, the default `modelUrl`, context 4096, the `/props`
read-back, a smoke generation — with the transport and the accelerator gate
done differently because Colab's runtime is different:

- **A cloudflared quick tunnel instead of `gh cs ports forward`.** Colab has
  no inbound network at all (`relay_worker.py`'s docstring records the Kaggle
  comparison), so the tunnel is public and `llama-server --api-key` closes it:
  the cell prints the token as the `apiKey` in its WORKER CONNECT block, and
  the completions host already sends the bearer header (`completion_host_test`
  pins it). A token is what stands between the endpoint and everyone else on
  the internet for that session.
- **The accelerator gate runs by hand.** A CUDA build that cannot see its
  device starts, answers `/health` and generates — on the CPU, at the measured
  2.7 tok/s, with no error anywhere. The cell fetches the companion
  `cudart-llama-…`, runs `--list-devices`, and refuses to print a URL unless a
  CUDA device is named (llama_release's probe, run where no product code
  could). `OUTFALL_FORCE_CPU=1` accepts the slow path explicitly. The
  cell's asset chooser is tested against the same real-b11724 fixture the
  product's resolver is (`colab_worker_test.py`).
- **Handoff prints both dialects.** The dashboard's WORKER CONNECT box reads
  `model`; a config file merge reads `modelPath` — `connect_endpoint` 400s a
  missing `model`, so the cell prints each in its own shape rather than one
  block that works in neither.
- **The exec channel is the fragile part, not the VM.** Measured 2026-11-09:
  a cell whose work takes tens of minutes (downloads + model load) can lose the
  kernel connection ("Connection was lost") while its processes keep running
  on the VM — the local `colab exec` looks stalled with no output. Recover
  server-side state through the file API instead: `colab ls`/`colab download`
  need no kernel and `ps -eo args` shows the live server and tunnel; restart
  cloudflared detached (`nohup setsid … > cloudflared.log &`) so the cell
  returns instantly, then read the URL out of the log. Keep long cells to
  detached launches; treat the exec return value as a convenience, never the
  record.

Differences from the *adapter A/B* path in [`kaggle/relay_worker.py`](../kaggle/relay_worker.py):
that relay serves `transformers` and forwards messages through the model's chat
template — useful for comparing adapters against held-out tags, useless for
protocol measurement (no tool grammar, no `render_worker_prompt()` bytes), and
now bearer-gated the same way. The Colab cell is the arrangement the
worker-contract numbers describe; `relay_worker.py` is the one they don't.

## Dashboard

`/dashboard` now serves the bundled command center (`gateway/site/` — plain
HTML/CSS/JS, no build step). Layout:

- **runners** — per-runner card: status dot, binary/endpoint, one-click HF
  download / unsloth convert / upload, stop server, and the server log
- **model library** — unified table with per-row `launch`
- **worker** — live config, ctx/gpu controls, reload/stop
- **event console** — SSE `/api/events` stream with filters (ask / delegate /
  privacy / tool / error)
- **footer** — task progress bars, hardware probe, read-only badge

The old React dashboard is gone from the repo (preserved at tag
`legacy-ts-final`); `gateway/site/` is the only dashboard. Set
`OUTFALL_DASHBOARD_DIR` to a directory to override it.

## Verified end-to-end (dev machine, CPU only)

`acquire a llama-server (or adopt one via OUTFALL_LLAMACPP_BIN) → download a
GGUF (progress 1→100) → launch (CPU probe → ctx 4096, completion probe passes)
→ worker loaded → chat via /v1/chat/completions`

The older trace through an Ollama daemon and `ollama pull` is kept in
[`history/HANDOFF.md`](history/HANDOFF.md); that path no longer exists.