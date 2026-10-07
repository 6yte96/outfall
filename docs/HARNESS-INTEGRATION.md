# Integrating an external agent harness

alone-router has **no agent loop and no tool surface**. It is a router: a local
worker answers what it can, and anything genuinely hard is delegated to a
frontier model through a deterministic privacy gate. The agent loop — tool
calling, retries, sessions — belongs to a harness you choose.

This document is the contract such a harness codes against. It is
**harness-agnostic**: nothing here mentions any specific product.

---

## 1. Point the harness at the router

The router speaks the OpenAI and Anthropic wire formats. A harness that can talk
to any OpenAI-compatible endpoint can drive it with no adapter logic beyond
configuration:

```yaml
# any OpenAI-compatible harness
base_url: http://127.0.0.1:8787/v1
api_key:  <your router token>
model:    router
```

`model: router` is the default and the recommended value: the local worker tries
first, and escalation is automatic.

### Auth

Any of:

```
Authorization: Bearer <token>
x-api-key: <token>
```

Set with `alone-router serve --api-key <token>`.

---

## 2. Read the capability document first

```bash
curl -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8787/v1/capabilities
```

This is the authoritative statement of what the router honours. Read it before
writing an adapter, so you code against the real surface rather than assuming the
full OpenAI schema:

```json
{
  "role": "privacy-gated router",
  "chat_completions": {
    "path": "/v1/chat/completions",
    "protocols": ["openai", "anthropic"],
    "streaming": true,
    "supports": ["max_completion_tokens", "max_tokens", "messages", "model",
                 "stream", "temperature"],
    "rejects_unknown_params": true,
    "unsupported": {
      "tools": "this router has no tool surface — tool calls belong to the calling harness",
      "stop": "the local worker has no stop-sequence support; ...",
      "seed": "generation is not seeded-deterministic",
      "top_p": "the worker runs at a fixed low temperature for predictable routing",
      "response_format": "the worker answers in prose; ..."
    }
  },
  "tools": { "supported": false, "note": "..." },
  "models": { "router": "...", "local": "...", "provider/model": "..." },
  "privacy": { "redaction": "deterministic — detect, redact, rescan, block ...",
               "audit": "append-only JSONL of every outbound call" }
}
```

`supports` is generated from the same constant the handler enforces against, so
it cannot drift from reality.

---

## 3. Unsupported parameters are rejected, not ignored

If you send a field the router cannot honour, you get a **400** naming the
field and why:

```json
{ "error": {
    "message": "Invalid request body: unsupported parameter(s): tools — tools (this router has no tool surface — tool calls belong to the calling harness)",
    "type": "invalid_request_error",
    "param": "tools"
} }
```

This is deliberate. Silently dropping a field means you get behaviour you did not
ask for and no signal that you did not get it — the exact failure that produced
the `num_ctx` bug, where Ollama quietly ignored a context size the client
believed it had set.

**What to do on a 400:** treat `error.param` as authoritative. If it is `tools` or
`tool_choice`, that harness is configured to ask for tool calling; either disable
that at the harness or route around this router for that session. Do not retry.

---

## 4. Honoured parameters

| Field | Behaviour |
|---|---|
| `model` | `router` (default), `local`, a worker model id, `provider`, or `provider/model` |
| `messages` | Standard roles. Client `system` messages are forwarded **untrusted** — they are wrapped and cannot act as router instructions. |
| `stream` | SSE. Chunks are OpenAI `chat.completion.chunk`; terminates with `data: [DONE]`. |
| `temperature` | Accepted and applied on the delegation path. |
| `max_tokens` / `max_completion_tokens` | **This is the real bound on a remote call.** Enforced as a hard provider limit, not a request. |

---

## 5. No tools here — and that is the design

The router will not execute anything on your behalf. There is no allow-list
because there is no executor: whatever the worker writes, the router does not act
on it. Pinned by `test_tool_lines_in_worker_text_are_inert`.

**Your harness keeps:**

- tool definitions and schemas
- the tool loop, retries, and iteration budget
- session and turn state
- streaming assembly and cancellation

**The router keeps:**

- the local worker, and the decision to escalate
- the privacy gate on every outbound call
- quota windows, fallback chains, cost accounting
- the audit log

That split is the point. If a harness needs to bypass the gate, it cannot — there
is no tool or flag that does it except `legacyDelegation`, which is
deliberately visible and warned about.

---

## 6. Model selection

| Value | Behaviour |
|---|---|
| `router` | Local worker first; escalate when it cannot answer. **Default.** |
| `local` | Force the worker. No delegation, so nothing leaves the machine. |
| `<worker model id>` | Same as `local`, matched against the loaded model. |
| `<provider>` or `<provider/model>` | Force one remote. **Still privacy-gated.** |

`GET /v1/models` lists every routable id. Each id it advertises round-trips
through the router — a catalog entry you cannot call is worse than none.

---

## 7. Streaming and cancellation

`stream: true` emits OpenAI-shaped chunks with `finish_reason: null` until the
final chunk carries `finish_reason: "stop"`, then `[DONE]`.

The router streams as it generates. Disconnecting cancels the upstream call
rather than buffering to completion.

When a request escalates, the local worker's short decision turn happens first;
the streamed text you receive is the **remote's** answer, not the worker's.

---

## 8. Verifying an integration

```bash
# 1. capability contract
curl -s -H "Authorization: Bearer $TOKEN" \
     http://127.0.0.1:8787/v1/capabilities | jq '.chat_completions.supports'

# 2. the gate is on the path — outbound text is redacted
curl -s -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
     -d '{"model":"router","messages":[{"role":"user","content":"mail alice@corp.com"}]}' \
     http://127.0.0.1:8787/v1/chat/completions | jq -r '.choices[0].message.content'

# 3. the audit log records WHAT was found (locally), not what was sent
jq -r 'select(.kind=="privacy") | "\(.outcome) \(.hits[].label)"' \
   ~/.alone-router/audit.jsonl
```

**On the audit log:** it records the detector's *matches* — the raw value, as
evidence of what was caught. That file is local and is itself sensitive data. It
is **not** the outbound payload. To check what was actually sent, read the
outbound text (`charsOut`, or the provider's request log) — the placeholder form
is what leaves:

```json
{ "outcome": "redacted",
  "hits": [{ "severity": "high", "label": "email", "matches": ["alice@corp.com"] }] }
```

Treat `audit.jsonl` with the same care as the secrets it describes.

Test 2 is the one that matters. A harness that appears to work but has quietly
moved your data past the gate is worse than no integration.

---

## 9. The contract in tests

`python/tests/harness_surface_test.py` pins all of the above: the capability
document, rejection of every unhonoured field, that tools are refused, that the
privacy gate applies on the harness-driven path, and that every advertised model
id actually routes.

If you fork this, that file is the specification.