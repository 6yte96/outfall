# Remote worker configuration — the worker is the trust boundary

**Date:** 2026-12-09. **Question:** should the remote worker be configured in
Outfall, and does it behave like the local worker? **Answer:** yes. It is
configured in Outfall's `local` block; Pi only points at Outfall. The name
`local` means the **private/trusted worker side**, not the physical machine.

## The two sides

```
Pi / harness
  → Outfall gateway
      → local (the worker: local machine, GPU box, or a test API)
      → providers (the frontier: only a checked brief/procedure crosses)
```

- `local` is the worker. It answers first, uses tools, and is the side that
  holds the conversation.
- `providers` is the frontier. The deterministic gate and the prepared crossing
  receipt apply to it.
- A remote GPU box is still the worker. A rented worker host is a **trust
  boundary** (`docs/team/threat-model.md`); the gate protects the frontier, not
  the worker host.

Pi's `models.json` only holds the Outfall provider (`router`, `local`, `guide`).
It does not configure the worker. `outfall connect pi` writes that provider; the
worker lives in Outfall's config.

## The two remote worker paths

| `local.provider` | Wire | Use it for | Same as local |
|---|---|---|---|
| **`openai`** | OpenAI chat + native tools | vLLM/Qwen3-Coder (`qwen3_xml`), Ollama, Groq, OpenRouter | local Ollama worker |
| **`completions`** | Outfall renders `contracts/worker_protocol.py`, parses the reply | remote vLLM or llama.cpp `/completions`; a protocol-trained worker | local llama.cpp worker |

Both support `baseUrl`, `apiKey`, `modelPath` (the served model id), and `nCtx`.
The `completions` host also sends the bearer key when configured.

## The GPU box (remote vLLM)

On the laptop, `~/.outfall/config.json` (or the config file `outfall serve`
uses):

```json
{
  "local": {
    "provider": "openai",
    "modelPath": "qwen3-coder-30b",
    "nCtx": 262144,
    "baseUrl": "http://127.0.0.1:8000/v1",
    "apiKey": "<vLLM api key>"
  },
  "providers": [
    {
      "name": "frontier",
      "type": "openai-compat",
      "baseUrl": "https://api.example.com/v1",
      "apiKey": "<frontier key>",
      "models": ["<frontier model>"],
      "defaultModel": "<frontier model>",
      "enabled": true
    }
  ]
}
```

- `modelPath` **must equal** `--served-model-name` on vLLM.
- `nCtx` **must equal** `--max-model-len` (262144 on 80 GB, 16–32k on 24 GB).
- `baseUrl` is the SSH tunnel to the GPU box (`ssh -L 8000:127.0.0.1:8000`);
  do not expose the vLLM port publicly.
- `apiKey` is vLLM's `--api-key`; the file is `0600`.

For the **protocol** path instead of native tools, set
`"provider": "completions"` and the same remote `baseUrl`; Outfall then renders
the worker prompt and parses the reply exactly as it does for a local llama.cpp
server. Use `openai` for stock Qwen3-Coder native tool calls; use `completions`
for a worker trained on Outfall's protocol.

## A remote API worker (test only)

Groq/OpenRouter are configured the same way, under `local`, with
`provider: "openai"`, their base URL, key, model id and context. This is a
**test** profile: the conversation leaves for that vendor, so the local/privacy
claim does not hold for the worker host. The gate still protects the frontier.
The Groq/OpenRouter runs in
`product/handoffs/2026-12-09-free-model-e2e.md` and
`product/handoffs/2026-12-09-groq-qwen3.8-27b.md` used exactly this path.

## What `outfall init` does — and does not

`outfall init` sets up a **local** Ollama/llama.cpp worker and writes the config.
It has no remote-worker flag; a remote worker is a config edit today. The
dashboard's config view can also patch the `local` block. A first-class
`outfall worker set --url ... --model ... --context ... --api-key-env ...`
command is the natural convenience; it is not in the frozen 0.3.0 scope.

## Why the remote worker behaves like the local one

The router builds the same turn (`_worker_prompt`, context pack, tool surface)
and calls the same `ILocalProvider` interface. The only difference is the host:

- `openai` uses the host's chat template and native tool parser;
- `completions` uses Outfall's rendered prompt and parser.

The gate, the ledger and the delegate/guide paths are unchanged. That is why
the Groq remote worker answered `router`, the guide path crossed with an `ask`
receipt, and the tool relay executed `read` — the remote host is the worker, not
a frontier provider.

## One line

**Configure the worker in Outfall under `local`; Pi only points at Outfall. A
remote GPU box is the worker, and the gate still covers only the frontier.**
