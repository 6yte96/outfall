# Demo on your own machine — Ollama + Outfall + pi

No Colab, no tunnel, no runtime to recycle. The worker, the gateway and pi all
run locally; only the delegated turn goes to the internet.

```
pi ──▶ gateway :8787 (worker-first) ──▶ local worker (Ollama :11434)
                    │
                    └─ DELEGATE brief ──▶ OpenRouter (free model)
```

## 1. Prerequisites

- macOS or Linux, 16 GB RAM recommended for `qwen3.5:4b` (8 GB runs `:2b`).
- [`uv`](https://docs.astral.sh/uv/), `git`, [`ollama`](https://ollama.com/download), and `pi`.
- An OpenRouter key. The free tier is enough; only `:free` models are used below.

```bash
git clone -b architecture https://github.com/6yte96/outfall.git
cd outfall/python
uv sync
uv run pytest -q          # 920 passed
```

## 2. The worker

```bash
ollama serve              # if it is not already a service
ollama pull qwen3.5:4b
```

Pin it, so the first demo turn is not a 1–2 minute load:

```bash
curl -s http://127.0.0.1:11434/api/chat -H 'content-type: application/json' \
  -d '{"model":"qwen3.5:4b","stream":false,"keep_alive":-1,
       "messages":[{"role":"user","content":"ok"}],"options":{"num_predict":2}}'
```

## 3. The config

`outfall.config.json` is gitignored. Put it at the repo root (or
`~/.outfall/config.json`) and replace the key:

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
        "nvidia/nemotron-3.5-lightning:free",
        "cohere/north-mini-code:free"
      ],
      "defaultModel": "nvidia/nemotron-3.5-lightning:free",
      "pricing": { "inputPerMtok": 0, "outputPerMtok": 0 },
      "reasoningEffort": "none",
      "enabled": true
    }
  ],
  "delegation": {
    "targets": [
      {
        "provider": "openrouter",
        "model": "nvidia/nemotron-3.5-lightning:free",
        "fallback": [
          { "provider": "openrouter", "model": "cohere/north-mini-code:free" }
        ]
      }
    ],
    "defaults": { "maxCost": 0.5, "maxIterations": 3, "timeoutSec": 180 }
  },
  "privacy": {
    "enabled": true,
    "mode": "redact",
    "blockOnCritical": true,
    "auditLogPath": "~/.outfall/audit.jsonl",
    "crossingLogPath": "~/.outfall/crossings.jsonl"
  },
  "requestLog": { "enabled": true, "path": "~/.outfall/requests.jsonl" },
  "teacher": {
    "targets": [
      { "provider": "openrouter", "model": "nvidia/nemotron-3.5-lightning:free" }
    ],
    "autoAsk": "on-tool-error",
    "maxAsksPerTask": 2,
    "maxOutputTokens": 800
  },
  "knowledge": {
    "dir": "~/.outfall/knowledge",
    "topK": 3,
    "maxNotes": 500,
    "stalenessDays": 30
  },
  "style": { "worker": "none", "remote": "none" }
}
```

Why these values:

- **`provider: "openai"`** is Ollama’s OpenAI-compatible endpoint. `completions`
  is the llama.cpp protocol host, not this setup.
- **`reasoningEffort: "none"`** maps to Ollama `think: false` and to OpenRouter’s
  reasoning off. A thinking model can otherwise spend the whole output budget on
  hidden reasoning and return empty `content`.
- **`pricing: 0/0`** is honest for a `:free` model; the usage cost columns stay $0.
- **A fallback** to the other free model survives a 429 from one of them.

## 4. Gateway + dashboard

```bash
cd outfall/python
uv run outfall serve --config ../outfall.config.json --port 8787 --api-key demo-token
```

Open `http://127.0.0.1:8787/dashboard?token=demo-token`. The page reads the token
from the URL once, then keeps it in a header; do not put it back in the URL.

## 5. pi

```bash
export OUTFALL_API_KEY=demo-token
uv run outfall connect pi --url http://127.0.0.1:8787 --context 4096 --api-key-env OUTFALL_API_KEY
```

That writes/merges `~/.pi/agent/models.json` (owner-only) with an `outfall`
provider and a `router` model. Check it with:

```bash
pi --provider outfall --model router --no-tools --no-session -p "Say OK"
```

## 6. The two beats

**Boundary (dashboard Chat).** Paste
[`python/tools/demo_dossier.txt`](../../python/tools/demo_dossier.txt). The worker
writes a brief, the gate generalises the machine context, OpenRouter answers.
Watch **Events** (`privacy_sanitized`, `delegation_sent`) and **Crossings**
(prepared/result, kept fraction).

**Remote plans, worker implements (terminal).**

```bash
cd outfall/python
./tools/pi_demo.sh tools/agent_loop_task.txt /tmp/pi-demo
```

It runs `pi --no-tools` for the plan, normalises the plan to just the file
bodies, runs `pi --tools write,bash` for the implementation, and verifies with
pytest. The worker emits the calls; pi executes them; Outfall executes nothing.

Manual equivalent:

```bash
pi --provider outfall --model router --no-tools --no-session -p \
  "…return only the files… This is beyond the local worker — delegate it." > plan.md

# keep only the file bodies (tools/agent_loop.py has extract_files())

pi --provider outfall --model router --no-session -p --tools write,bash \
  "Write each file below exactly with write, then run python -m pytest -q with bash.

$(cat plan-files.md)"
```

## 7. When it does not work

| symptom | cause | fix |
|---|---|---|
| `400` mentioning context/tokens | pi’s tools + prompt exceed `local.nCtx` | `--tools write,bash`, raise `nCtx` and start Ollama with `OLLAMA_CONTEXT_LENGTH=8192`, or shorten the plan |
| worker says **unreachable** | Ollama stopped, or the endpoint is wrong | Worker tab → the pre-filled endpoint → connect; `ollama list` |
| remote `429` | a free model is rate-limited | the configured fallback, or switch the model in the config |
| worker answers “no specialist” | the remote returned empty `content` | keep `reasoningEffort: "none"`; check the provider in Events |
| pytest says **no tests ran** | the remote wrote a module-level assert | `pi_demo.sh` executes those modules directly; or ask for `def test_*` |
| delegation never happens | a tool-carrying turn never delegates | plan with `--no-tools`; apply with tools |
| `private` | not a pi flag | use a plain HTTP client with `x-outfall-private: true`, or `privacy.defaultPrivate` |

The config file holds a live key — it is gitignored, and `outfall connect pi
--api-key-env` keeps the gateway key out of `models.json`. Rotate the key if it
was ever shared.
