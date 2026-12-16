# Demo: local worker, real gateway, one crossing

The demo has one point: a real request is answered on **your** machine, and when it
is not, the only thing that leaves is a brief the worker wrote after the gate
cleaned it. Nothing is scripted; both legs are real inference.

```
pi / curl / dashboard
        │
        ▼
  gateway :8787 ──▶ local worker (Ollama :11434)   answers most turns
        │
        └─ DELEGATE brief ──▶ privacy gate ──▶ OpenRouter :free model
```

## 1. Prerequisites

- macOS or Linux; 16 GB RAM for `qwen3.5:4b` (8 GB runs `:2b`).
- `uv`, `git`, [`ollama`](https://ollama.com/download), and optionally `pi`.
- An OpenRouter key. The free tier is enough; only `:free` models are used below.

```bash
git clone -b architecture https://github.com/6yte96/outfall.git
cd outfall/python
uv sync
uv run pytest -q          # 1014 passed
```

## 2. The worker

```bash
ollama serve              # if it is not already a service
ollama pull qwen3.5:4b
```

Pin it, so the first turn is not a one-minute load:

```bash
curl -s http://127.0.0.1:11434/api/chat -H 'content-type: application/json' \
  -d '{"model":"qwen3.5:4b","stream":false,"keep_alive":-1,
       "messages":[{"role":"user","content":"ok"}],"options":{"num_predict":2}}'
```

Why 4B and not 0.8B: on the demo dossier, `qwen3.5:0.8b` echoed the prompt
placeholder as its brief, `:2b` copied the prompt's example and mixed it with the
task, and `:4b` wrote the task faithfully. The router refuses an unusable brief; it
cannot make a tiny model author a good one.

## 3. Config

`outfall.config.json` is gitignored. Put it in `python/` (or use `--config`), and
replace the key:

```json
{
  "local": {
    "provider": "openai",
    "modelPath": "qwen3.5:4b",
    "nCtx": 4096,
    "nGpuLayers": -1,
    "baseUrl": "http://127.0.0.1:11434/v1",
    "apiKey": "",
    "reasoningEffort": "none"
  },
  "providers": [
    {
      "type": "openai-compat",
      "name": "openrouter",
      "apiKey": "sk-or-v1-REPLACE_ME",
      "baseUrl": "https://openrouter.ai/api/v1",
      "models": [
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "cohere/north-mini-code:free"
      ],
      "defaultModel": "nvidia/nemotron-3.5-super-vl:free",
      "pricing": null,
      "reasoningEffort": "none",
      "enabled": true
    }
  ],
  "delegation": {
    "targets": [],
    "fallback": [
      { "provider": "openrouter", "model": "nvidia/nemotron-3.5-super-vl:free" },
      { "provider": "openrouter", "model": "nvidia/nemotron-3-ultra-550b-a55b:free" },
      { "provider": "openrouter", "model": "cohere/north-mini-code:free" }
    ],
    "defaults": { "maxCost": 0.5, "maxIterations": 3, "timeoutSec": 180 },
    "handback": true
  },
  "privacy": {
    "enabled": true,
    "mode": "redact",
    "blockOnCritical": true,
    "auditLogPath": "/absolute/path/.outfall/audit.jsonl",
    "crossingLogPath": "/absolute/path/.outfall/crossings.jsonl"
  },
  "requestLog": { "enabled": true, "path": "/absolute/path/.outfall/requests.jsonl" },
  "decisionLog": { "enabled": true, "path": "/absolute/path/.outfall/decisions.jsonl" },
  "style": { "worker": "none", "remote": "none" }
}
```

Why these values:

- **`provider: "openai"`** is Ollama's OpenAI-compatible endpoint. `completions` is
  the llama.cpp bare-completion host, not this setup.
- **`reasoningEffort: "none"`** maps to Ollama `think: false` and to OpenRouter's
  reasoning off. A thinking model otherwise spends the whole output budget on
  hidden reasoning and returns empty `content`.
- **`fallback` lists the default first.** A non-empty `fallback` is the whole
  chain, so the default must be in it; the others survive a 429 from one model.
- **`handback: true`** appends one short worker turn under the remote answer
  (`**Worker's read**`), so the chat keeps one voice. It costs one extra local call.
- **Absolute log paths** keep state together and out of the repo.

## 4. Gateway and dashboard

```bash
cd outfall/python
uv run outfall serve --config outfall.config.json --port 8787 --api-key demo-token
```

Open `http://127.0.0.1:8787/dashboard?token=demo-token`. The page reads the token
from the URL once, keeps it in a header and strips it from the URL.

## 5. pi (optional)

```bash
export OUTFALL_API_KEY=demo-token
uv run outfall connect pi --url http://127.0.0.1:8787 --context 4096 --api-key-env OUTFALL_API_KEY
pi --provider outfall --model router --no-tools --no-session -p "Say OK"
```

`connect pi` merges an `outfall` provider into `~/.pi/agent/models.json`
(owner-only); `--api-key-env` keeps the gateway key in the environment.

## 6. The two beats

**Boundary, in the dashboard Chat.** Paste
[`python/tools/demo_dossier.txt`](../python/tools/demo_dossier.txt). The worker
writes a brief, the gate generalises the machine context, the free model answers,
and with handback on the worker reads it back. Watch **Events**
(`privacy_sanitized`, `delegation_sent`) and **Crossings** (prepared/result, kept
fraction). The Status card follows the same request: worker path or delegated path,
with the route named.

**Remote plans, worker implements (terminal).**

```bash
cd outfall/python
./tools/pi_demo.sh tools/agent_loop_task.txt /tmp/pi-demo
```

It runs `pi --no-tools` for the plan, normalises it to file bodies, runs
`pi --tools write,bash` for the implementation, and verifies with pytest. The
worker emits the calls; pi executes them; Outfall executes nothing.

## 7. What the real runs proved

| run | result |
|---|---|
| delegated, 2026-10-28 | **90.56 %** of a 4,574-char task stayed local; 432 chars crossed; worker-only and private runs crossed nothing and added no ledger record |
| delegated, 2026-11-10 | Colab T4 + Ollama `qwen3.5:4b`: **79.16 %** of a 3,085-char task stayed local; 643 chars crossed; a native tool call relayed in 1.1 s; the private run left the ledger untouched |
| accelerator gate | the Colab cell fetched `b11724` CUDA plus its `cudart` companion and the gate **accepted `CUDA0: Tesla T4 (14912 MiB)`** before serving a token |
| free models | `nvidia/nemotron-3.5-super-vl:free`, `nvidia/nemotron-3-ultra-550b-a55b:free` and `cohere/north-mini-code:free` answered with content; `google/gemma-4-*:free` returned 429; `anthropic/claude-sonnet-4` is gone from OpenRouter (404) |

Caveats: the remote was free, the kept fraction is a **character ratio** for one
task, not a savings claim, and the free tier has its own daily rate limit.

## 8. Colab instead of local

The same product path runs with the worker on a Colab T4:

1. run `kaggle/colab_worker.py` in a cell: it serves `llama-server` or Ollama,
   passes its own accelerator gate, and prints the tunnel URL plus a WORKER
   CONNECT block;
2. paste that block into **Dashboard → Local worker → connect endpoint**;
3. keep `reasoningEffort: "none"` for a thinking worker.

If the tunnel fronts Ollama, the Host header must be rewritten to
`127.0.0.1:11434` (`--http-host-header`) or Ollama answers 403. The repo is
private, so the VM gets its source by upload, not by clone; do not put a GitHub
token on it. Stop the session when done.

## 9. When it does not work

| symptom | cause | fix |
|---|---|---|
| `400` mentioning context/tokens | pi's tools plus prompt exceed `local.nCtx` | narrow `--tools`, raise `nCtx` (and `OLLAMA_CONTEXT_LENGTH`), or shorten the plan |
| worker says **unreachable** | Ollama stopped or wrong endpoint | Worker tab → reconnect; `ollama list` |
| remote `429` | a free model is rate-limited | the next entry in `delegation.fallback` |
| worker answers "no specialist" | the remote returned empty `content` | keep `reasoningEffort: "none"`; check the provider in Events |
| delegation never happens | tool-carrying turns never delegate | plan with `--no-tools`; apply with tools |
| `pytest` says no tests ran | the remote wrote a module-level assert or misnamed test file | `pi_demo.sh` runs uncollected `test_*` functions / top-level asserts directly and fails if nothing actually executed |

The config holds a live key: it is gitignored, keep `connect pi` on
`--api-key-env`, and rotate any key that was shared.
