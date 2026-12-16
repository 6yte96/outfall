# Integrating an external agent harness

outfall has **no agent loop and no tool executor**. It is a router: a local
worker answers what it can, and anything genuinely hard is delegated to a
frontier model through a deterministic privacy gate. The agent loop — tool
calling, retries, sessions — belongs to a harness you choose. The router will
**relay** a harness's tool definitions and tool calls to and from the **local
worker**; it never acts on one, and a tool turn never sends the harness
conversation. A stuck worker may borrow a plan with a brief it authored, and
`model: "local"` disables that.

This document is the contract such a harness codes against. It is
**harness-agnostic**: nothing here mentions any specific product. The layer
stack, the three wire surfaces and the harness matrix are in
[`HARNESS-ARCHITECTURE.md`](HARNESS-ARCHITECTURE.md).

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
first, and escalation is automatic. In an agentic turn (tools present) the turn
runs on the local worker — see §6.

Harnesses on the OpenAI Responses API (Codex CLI and newer SDKs) use the same
base URL with `/v1/responses`; they are stateless and must send the full input
on every turn:

```toml
# Codex CLI
[model_providers.outfall]
name = "Outfall"
base_url = "http://127.0.0.1:8787/v1"
env_key = "OUTFALL_API_KEY"
wire_api = "responses"

[profiles.outfall]
model = "router"
model_provider = "outfall"
disable_response_storage = true
```

### Auth

Any of:

```
Authorization: Bearer <token>
x-api-key: <token>
```

Set with `outfall serve --api-key <token>`.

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
                 "outfall", "parallel_tool_calls", "seed", "stop", "stream",
                 "temperature", "tool_choice", "tools", "top_p"],
    "rejects_unknown_params": true,
    "unsupported": {
      "function_call": "the legacy function_call spelling is not honoured; use tools/tool_choice",
      "logprobs": "not available from the local worker"
    },
    "accepted_noop": { "user": "...", "service_tier": "..." }
  },
  "responses": {
    "path": "/v1/responses",
    "streaming": true,
    "state": "stateless; store is always false, previous_response_id is ignored",
    "tools": "function tools relayed; Codex custom tools returned as custom_tool_call; "
             "OpenAI-hosted tools reported in outfall.ignoredTools"
  },
  "anthropic_messages": {
    "path": "/v1/messages",
    "streaming": true,
    "supports": ["max_tokens", "messages", "metadata", "model", "stop_sequences",
                 "stream", "system", "temperature", "thinking", "tool_choice",
                 "tools", "top_k", "top_p"],
    "tools": "Anthropic tools / tool_use / tool_result are relayed ..."
  },
  "tools": { "supported": true, "relay": "...", "route": "tool turns always run locally",
             "history": "...", "context": "large turns are compacted, not refused" },
  "handover": { "policy": "the worker authors the only content that may cross ...",
                "record": "prepared before every provider call ...",
                "ledger": "GET /api/crossings" },
  "private": { "marker": "x-outfall-private: true or outfall.private ...",
               "effect": "no sanitizer, no provider ..." },
  "models": { "router": "...", "local": "...", "provider/model": "..." },
  "privacy": { "redaction": "deterministic — detect, redact, rescan, block ...",
               "audit": "append-only JSONL of every outbound call" }
}
```

`supports` is generated from the same constant the handler enforces against, so
it cannot drift from reality.

Anthropic clients that budget before composing a turn can use
`POST /v1/messages/count_tokens`. It returns the router's advisory
~4-chars-per-token `input_tokens` estimate, makes no model call, and is not the
hard context check — that is still the turn itself.

---

## 3. Unsupported parameters are rejected, not ignored

If you send a field the router cannot honour, you get a **400** naming the
field and why:

```json
{ "error": {
    "message": "Invalid request body: unsupported parameter(s): logprobs — logprobs (not available from the local worker)",
    "type": "invalid_request_error",
    "param": "logprobs"
} }
```

This is deliberate. Silently dropping a field means you get behaviour you did not
ask for and no signal that you did not get it — the exact failure that produced
the `num_ctx` bug, where Ollama quietly ignored a context size the client
believed it had set.

**What to do on a 400:** treat `error.param` as authoritative. Turn the field off
at the harness, map it to the listed equivalent (`function_call` →
`tools`/`tool_choice`), or route around this router for that session. Do not
retry.

---

## 4. Honoured parameters

| Field | Behaviour |
|---|---|
| `model` | `router` (default), `local`, a worker model id, `provider`, or `provider/model` |
| `messages` | Standard roles. In a prose turn, client `system` messages are forwarded **untrusted** — wrapped so they cannot act as router instructions. In an agentic turn (tools or tool history present) `system`/`developer` messages are kept as a **bounded caller-context excerpt** inside Outfall's worker prompt; `user`, `assistant.tool_calls` and `tool` history are relayed. |
| `stream` | SSE. Chunks are OpenAI `chat.completion.chunk`; terminates with `data: [DONE]`. `/v1/messages` emits Anthropic events. |
| `tools` | Relayed to the **local worker**. OpenAI definitions go to `/v1/chat/completions`; Anthropic `{name, description, input_schema}` go to `/v1/messages`. Tool calls come back as `message.tool_calls` / `delta.tool_calls`, or Anthropic `tool_use` blocks / `input_json_delta`. **Nothing executes server-side.** Tool turns never call a remote. |
| `tool_choice` | Honoured. `auto`, `none` (remove the surface and answer in prose), `required`, or a named function. A named tool narrows the surface to that tool; `required` makes the completion-host grammar insist on a call, and a chat-shaped host also receives the field plus the state line. |
| `parallel_tool_calls` | Honoured on the local route. `false` states one call and caps the completion-host grammar at one; `true` leaves the model's own choice. A chat-shaped host is directed to one call but its runtime decides. |
| `stop` / `stop_sequences` | Applied to **local worker generation** (including tool turns). Not forwarded on a delegated prose turn: a caller's stop text is not part of the worker-authored brief and must not cross the gate unrecorded. |
| `top_p`, `top_k`, `seed` | Forwarded where the wire supports them; local generation applies them. Determinism is the runtime's, not a router guarantee. |
| `user`, `service_tier`, Anthropic `metadata`/`thinking` | Accepted for client compatibility; listed under `accepted_noop` in `/v1/capabilities`. They do not change routing. `thinking` content is not returned. |
| `outfall` | `{"private": true}` marks the whole task private: no sanitizer, no teacher, no provider. `x-outfall-private: true` is the header spelling; a malformed value is a 400, never a silent downgrade. `privacy.defaultPrivate` makes it the install-wide default. |
| `temperature` | Accepted and applied on both routes. |
| `max_tokens` / `max_completion_tokens` | **This is the real bound on a remote call.** Enforced as a hard provider limit, not a request. On the local route it is capped to the room the worker's context has left (and a `length` finish reason says if that cap was hit). |
| `response_format` | `{"type": "text"}` is accepted as a no-op. `json_object` / `json_schema` are refused with the field named: the worker answers in prose and does not guarantee a schema. |
| `store` | `false` only. The router persists no completion, so `true` is refused — with the field named, not ignored. |
| `stream_options.include_usage` | Honoured. Usage always rides the final chunk; any other key in the object is refused. |

Message roles in an agentic turn: `system`, `developer` (mapped to `system`),
`user`, `assistant` (with `tool_calls`), and `tool` (with `tool_call_id`, and an
optional `name`). The legacy `function` role is rejected rather than dropped.

### Responses fields

`/v1/responses` is stateless. It honours `input` (string or typed items),
`instructions`, `tools` (function and Codex custom), `tool_choice`,
`parallel_tool_calls`, `stream`, `store: false`, `max_output_tokens`,
`temperature`, `top_p`, `text.format: {"type":"text"}`, and `outfall`.
`previous_response_id`, `reasoning`, `include`, `metadata`, `user`,
`service_tier`, `prompt_cache_key`, `safety_identifier`, `truncation`, and
`max_tool_calls` are accepted no-ops; `store: true` and `background: true` are
refused. History must carry `function_call` / `function_call_output` (or
`custom_tool_call` / `custom_tool_call_output`) items with matching `call_id`s.

---

## 5. Tools are relayed, never executed

The router has no allow-list and no executor: whatever a model writes, the router
does not act on it. Tool definitions travel to the local worker and tool calls
travel back; the harness runs them. Pinned by
`test_tool_lines_in_worker_text_are_inert` (model text is inert) and by
`test_tools_reach_the_worker_and_calls_come_back` (relay, not execution).

All three wire formats relay. On `/v1/messages`, an assistant `tool_use` block
becomes an OpenAI-shaped call in the worker's history, a user `tool_result`
becomes a `role: "tool"` message, and the worker's call returns as a `tool_use`
block (streamed as `input_json_delta`). On `/v1/responses`, function tools and
Codex `custom` tools are converted for the worker; the call returns as a
`function_call` or `custom_tool_call` item, with the `call_id` the harness sends
back. Images and documents are refused rather than dropped: a worker that cannot
see an attachment must not answer as if it could.

### Hidden tool-turn delegation

A tool turn is still local, but a stuck worker no longer needs the harness to run
a separate prose phase. The worker may emit one `DELEGATE <brief>` line; the
router sends only that brief through the gate and crossing ledger, gets a plan
from the delegation chain, injects it as local guidance, and retries the worker.
The harness sees one normal tool-call turn. `outfall.planDelegated` and the
crossing summary expose what happened. The pure state machine is
`core/tool_plan.py`; the prompt only teaches the token. Private turns and
installs with no remote get one corrective nudge, never a crossing.

**Your harness keeps:**

- tool definitions and schemas
- the tool loop, retries, and iteration budget
- session and turn state
- streaming assembly and cancellation

**The router keeps:**

- the local worker, its fitting context (current state, bounded history and tool
  surface), and the decision to escalate
- the privacy gate on every outbound delegation
- the crossing ledger: a prepared record with the exact payload before any
  provider call
- quota windows, fallback chains, cost accounting
- the audit log

That split is the point. If a harness needs to bypass the gate, the only switch is
`privacy.enabled: false` in the config — there is no tool, header, or per-request
flag that does it. `legacyDelegation` is accepted for config compatibility and is
deliberately visible: `/api/status` reports it as ignored, with a warning.

### One privacy topology: the worker-authored handover

A prose turn that escalates sends only the brief the worker wrote, after the
deterministic handover guard (`core/handover.py`) and the gate. The harness
conversation never leaves. That is the whole outbound story now:

- **Tool turns run locally.** The harness conversation is the private task, so
  there is no thin handover to send. The old remote-relay topology — gate over
  the whole conversation, rehydrated tool arguments — was retired with it. Tool
  arguments reach the harness byte-for-byte because they never left the machine.
- **No brief, no crossing.** There is no fallback to the conversation, even when
  the worker is missing, the gate blocks, or the ledger cannot be written.
- **Private is absolute.** `x-outfall-private: true` or `outfall.private` means
  no sanitizer and no provider, even if the worker fails.

`privacy.rehydrateToolArgs` is still accepted in config for compatibility, but
with no remote tool relay there are no remote-authored arguments to restore.

---

## 6. Model selection

| Value | Behaviour |
|---|---|
| `router` | Local worker first; escalate when it cannot answer. **Default.** With tools present, runs the local worker only — a tool turn carries the harness conversation, not a worker-authored handover, so there is nothing to send. |
| `local` | Force the worker. No delegation, so nothing leaves the machine. A `DELEGATE` gets one corrective nudge; if the worker still will not answer, the turn returns a **normal completion** with a `fallback` event — never a 500 and never a crossing. A worker-emitted `ASK` or a failed-tool auto-ask/consult never reaches a teacher either; private and local-only turns have no sanitizer/teacher/provider path. |
| `<worker model id>` | Same as `local`, matched against the loaded model. |
| `<provider>` or `<provider/model>` | Force one remote for a **prose** turn. Still privacy-gated. On a tools turn it is a 400: remote tool relay is retired. |

`GET /v1/models` lists every routable id. Each id it advertises round-trips
through the router — a catalog entry you cannot call is worse than none.

---

## 7. Streaming and cancellation

`stream: true` emits OpenAI-shaped chunks with `finish_reason: null` until the
final chunk carries `finish_reason: "stop"` — or `"tool_calls"` when tool calls
were relayed — then `[DONE]`. Tool calls arrive as `delta.tool_calls` with an
`index`; a harness that concatenates `function.arguments` by index works
unchanged.

The router streams as it generates. Disconnecting cancels the upstream call
rather than buffering to completion.

The local route streams too: the worker runtime is asked for its own stream, so
tokens are emitted as they are generated rather than at the end of a turn that
may take minutes on a CPU box — which is exactly the silence a harness's stream
idle timeout punishes. A runtime that cannot stream is still fine; the answer is
emitted when it arrives.

`finish_reason` is the runtime's own reason, not a polite default. `"length"`
means the model ran out of room — which the worker's context can decide well
below the `max_tokens` you asked for. `/v1/messages` reports the same thing as
`stop_reason: "max_tokens"`.

When a request escalates, the local worker's short decision turn happens first;
the streamed text you receive is the **remote's** answer, not the worker's.

### A provider that fails mid-stream

Failover is only invisible while nothing has been sent. If a provider fails
**before its first token**, the router falls back normally: the client sees the
next provider's answer and a `fallback` event records the failed attempt and its
error class.

If it fails **after** a token, the response cannot be taken back. The router
does not append another provider's answer to the partial one. It ends the
stream with an explicit error frame:

- OpenAI: `data: {"error": {"message": …, "type": "server_error", …}}`, then
  `data: [DONE]`.
- Anthropic: `event: error` with an `error` object, then `event: message_stop`.

A harness must treat that as an incomplete turn even though text arrived: retry
the request, and never execute a tool call assembled from a partial response
(the router sends none after a mid-stream failure). The matching `error` event
carries `midStream: true`, `errorClass`, a redacted `detail` and `tokensOut`.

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

# 3. tool relay: a definition goes in, a call comes out, nothing runs
curl -s -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
     -d '{"model":"router","messages":[{"role":"user","content":"What is the weather in Paris?"}],
          "tools":[{"type":"function","function":{"name":"get_current_weather",
            "parameters":{"type":"object","properties":{"city":{"type":"string"}}}}}]}' \
     http://127.0.0.1:8787/v1/chat/completions | jq '.choices[0].message.tool_calls'

# 3b. Anthropic tool relay: a tool_use block comes back, nothing runs
curl -s -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
     -d '{"model":"router","max_tokens":256,
          "messages":[{"role":"user","content":"What is the weather in Paris?"}],
          "tools":[{"name":"get_current_weather","description":"Weather",
                    "input_schema":{"type":"object",
                      "properties":{"city":{"type":"string"}}}}]}' \
     http://127.0.0.1:8787/v1/messages | jq '.content[] | select(.type=="tool_use")'

# 3c. Responses function call: Codex-shaped tools go in, a function_call item comes out
curl -s -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
     -d '{"model":"router","input":"What is the weather in Paris?",
          "tools":[{"type":"function","name":"get_current_weather",
                    "parameters":{"type":"object",
                      "properties":{"city":{"type":"string"}}}}]}' \
     http://127.0.0.1:8787/v1/responses | jq '.output[] | select(.type=="function_call")'

# 4. the audit log records WHAT was found (locally), not what was sent
jq -r 'select(.kind=="privacy") | "\(.outcome) \(.hits[].label)"' \
   ~/.outfall/audit.jsonl

# 5. a turn the worker's context cannot hold is refused, with numbers
python3 - <<'PY'
import json, urllib.request
body = json.dumps({
    "model": "router",
    "messages": [{"role": "user", "content": "x" * 20000}],
    "tools": [{"type": "function", "function": {"name": "bash", "parameters": {}}}],
}).encode()
req = urllib.request.Request("http://127.0.0.1:8787/v1/chat/completions", body,
                             {"content-type": "application/json",
                              "authorization": "Bearer $TOKEN"})
try:
    urllib.request.urlopen(req)
except urllib.error.HTTPError as e:      # 400, message names ctx and estimate
    print(e.code, json.load(e)["error"]["message"])
PY
```

**A worker with a small context will otherwise lie to you.** Ollama (and every
runtime like it) drops whatever does not fit, so the prompt arrives with its tool
definitions half-rendered and the model answers from a damaged context. The
router compacts first — old turns, large tool results, and schemas — and only
refuses when the **live request itself** does not fit: `400`, `error.message`
naming both the context and the estimate, and `outfall.contextTokens` /
`neededTokens` in the event log. Nothing was sent, so there is nothing to retry —
narrow the tool set or raise `local.nCtx`. A remote is not an option for a tool
turn: the harness conversation is the private task, and the turn never leaves the
machine. The same no-silent-truncation rule applies to a prose turn: a request
that does not fit the worker is a `400` with the numbers, never an answer from a
half-read conversation.

Compaction is reported, not silent. The response's `outfall.context` (and the
`context_compacted` event) carries `budgetTokens`, `estimatedTokens`,
`droppedMessages`, `compactedResults`, `compactedTools`, `prunedTools`,
`instructionsChars` / `instructionsTotalChars`, and `omittedChars` — counts only,
never conversation text. A harness that sees `fits: false` has a request problem;
one that sees `droppedMessages` can decide whether its task needs a narrower
turn.

An output request larger than the room left is *capped* rather than refused
(a worker's context can be much smaller than a harness's `max_completion_tokens`
default), and reaching that cap is reported as `finish_reason: "length"`.

**On the audit log:** it records *what* the gate caught without keeping the
secret. A hit carries its label and a fingerprint — first and last four
characters, length, and a salted SHA-256 prefix — so "same key as last time?"
still has an answer:

```json
{ "outcome": "redacted",
  "hits": [{ "severity": "high", "label": "email",
             "matches": ["alic…p.com (len 14, sha 4f9c2a1b7d30)"],
             "fingerprinted": true }] }
```

The audit file and the salt beside it are owner-only (`0600`). `/api/audit`
masks on read as well, so even a log written by an older version cannot serve a
raw value over HTTP. Full values are available only with
`privacy.auditRawMatches: true`, which writes them to that owner-only file for
evidence — they are still never served by the API. The log is **not** the
outbound payload either way; to check what was actually sent, read the outbound
text (`charsOut`, or the provider's request log) — the placeholder form is what
leaves.

Treat `audit.jsonl` with the same care as the secrets it describes.

Test 2 is the one that matters. A harness that appears to work but has quietly
moved your data past the gate is worse than no integration.

---

## 9. The contract in tests

`python/tests/harness_surface_test.py` pins all of the above: the capability
document, rejection of every unhonoured field, that tools are relayed without
being executed on both wire formats, that Anthropic `tool_use` / `tool_result`
history survives conversion, that `tool_choice` / `parallel_tool_calls` reach the
worker, that `/v1/messages/count_tokens` is advisory and never runs the worker,
that a turn too big for the worker's context is compacted first and only
refused when the live request alone does not fit, and that the local route
streams tokens as they are generated. `python/tests/context_pack_test.py` pins
the state block, group-aware dropping, tool-result bounds and the live-request
rule; `python/tests/tool_surface_test.py` pins schema compaction and selection;
`python/tests/responses_test.py` pins the stateless Responses surface and Codex
custom tools; `python/tests/tool_plan_decision_test.py` and
`python/tests/tool_plan_test.py` pin hidden tool-turn delegation (brief only,
one plan per turn, private/no-remote nudge).
`python/tests/privacy_test.py`
(`test_tool_calls_survive_the_gate_with_arguments_sanitized`) pins the gate's
behaviour on tool-call arguments specifically;
`privacy_corpus_test.py` pins the measured leak and over-redaction rates.
`harness_surface_test.py::test_mid_stream_failure_emits_an_error_frame_not_the_fallback`
pins the no-second-answer rule. `test_a_tool_turn_stays_local_even_when_a_remote_is_configured`
pins the local-only tool route, and `handover_test.py` pins the permission boundary:
private, default-private, unwritable ledger, whole-task brief, gate block,
record-before-send ordering, and retry-reuses-the-thin-handover.
`python/tests/gateway_test.py`
(`test_a_capped_answer_is_reported_as_length_not_stop`) pins the honest
`finish_reason` / `stop_reason: max_tokens` mapping.

---

## 10. Worked example: DeepSeek Harness (dsh)

dsh speaks OpenAI to a configured provider, so outfall is a **provider entry**,
not an integration: the harness is not forked, vendored, or copied from, and the
SDK (`deepseek-harness-sdk`) runs it in-process — no Node in the product.

A dsh patch points its `llm-pi-ai` provider at the router. The credential is an
env-var *reference*, so no key is written into the config:

```yaml
- id: llm-pi-ai
  config:
    providers:
      outfall:
        apiKeyEnv: OUTFALL_API_KEY
        displayName: Outfall router
        api: openai-completions
        baseURL: http://127.0.0.1:8788/v1
        models:
          - id: router
            name: Outfall router
        compat:
          supportsDeveloperRole: false
        # CPU inference: a turn can take minutes, and a buffered stream would
        # trip the idle timeout.
        timeoutMs: 900000
        streamIdleTimeoutMs: 900000
```

```python
from deepseek_harness import DeepSeekHarness

with DeepSeekHarness(
    provider="outfall",
    model="router",
    cwd="/path/to/workspace",
    dsh_home="/path/to/dsh-home",
    patches=("/path/to/outfall.patch.yml",),
    env={"OUTFALL_API_KEY": "<gateway token>"},
) as harness:
    result = harness.run("Read hello.txt and tell me exactly what it says.")
    print(result.finish_reason, result.final_response)
```

What the router receives on the first turn is the whole harness: its system
prompt, its runtime-context message, its tool definitions, `store: false`,
`stream_options: {include_usage: true}` and `max_completion_tokens` — all of which
it accepts and relays. What comes back is text, or `tool_calls` with
`finish_reason: "tool_calls"`. dsh runs the call itself; the router sees the
result only as the next turn's `role: "tool"` message, relayed like any other.

The worker does not receive that transcript raw. It gets a deterministic
current-state block built from it — goal, current request, how many calls have
run, the last call and result, the working directory when the prompt states one,
and a bounded excerpt of the harness's own instructions. The live request is
never truncated; history and schemas are what get compacted. See §13.

### The two things that decide whether this works

**1. Tool-surface size against the worker's context.** dsh's stock profile mounts
25 tools — ~26 KB of schemas, roughly 8 K tokens before the system prompt. A
4096-token worker cannot hold that raw. The router now compacts the schemas and,
only if that still does not fit, narrows the surface by relevance; the response's
`outfall.context` names what was left out. If the live request still does not fit,
the turn is refused with the numbers (§8, test 5) rather than truncated. Two config
answers remain: narrow the surface (`- id: tool-web` + `disabled: true`, and the
other `tool-*` rows) or raise `local.nCtx`. With six tools the same turn is ~1450
tokens and fits an 8192 window with room to answer.

**2. Tool-call competence belongs to the model.** A worker that answers a tool turn
with prose — or with a JSON blob inside its text — is not a wire problem: the
definitions were relayed (compacted for the worker's window) and nothing structured
came back to relay. What
a harness needs from a local worker is a well-formed call in the structured field.
An untrained worker in front of a harness looks like an agent that talks about its
tools instead of using them; that gap is the fine-tune's job, and it is measurable
(`python/tools/rewrite_dataset/`).

If you fork this, that file is the specification.

## 11. Worked example: pi

pi (https://pi.dev) is a terminal coding agent that reads providers from
`$PI_CODING_AGENT_DIR/models.json` (default `~/.pi/agent/models.json`). Outfall
is a **provider entry** there — no adapter, no fork:

```bash
outfall serve --port 8890 --api-key sk-local --connect-pi
```

`--connect-pi` writes the block with the key and port the gateway just started
on, so nothing is copied by hand. Against a gateway that is already running:

```bash
outfall connect pi --url http://127.0.0.1:8890 --api-key sk-local
# keep the key out of the file instead:
outfall connect pi --url http://127.0.0.1:8890 --api-key-env OUTFALL_API_KEY
```

Then:

```bash
pi --provider outfall --model router
```

`outfall connect pi` merges into the existing document (every other provider
survives), backs it up, and writes it owner-only (`0600`). `--print` shows the
result without writing; `--pi-config PATH` targets another install; the block
exposes `router` and `local` by default (`--model` narrows or extends it).

What the generated block encodes, and why each part matters:

| Field | Why |
|---|---|
| `baseUrl` ending in `/v1` | pi appends `/chat/completions` to it; without `/v1` the request 404s. |
| `authHeader: true` | sends the key as `Authorization: Bearer`, which the gateway accepts (alongside `x-api-key`). |
| `compat.*` | `supportsDeveloperRole` and `supportsUsageInStreaming` are **on**: `developer` is mapped to `system` and kept as bounded caller context, and `include_usage` is honoured. `supportsStore` stays off because only `store: false` is accepted; `supportsReasoningEffort` stays off because that field is not honoured. |
| `contextWindow: local.nCtx + 4096` | pi clamps `max_tokens` to `contextWindow − prompt − safety`; an exactly-honest window makes pi ask for **1** token on a long task, and the router would carry that cap to the remote. The extra room is pi's budgeting headroom only — the router still refuses a turn that does not fit `local.nCtx`. |
| `maxTokens: min(4096, max(1024, nCtx))` | the remote answer budget. A small cap truncates a specialist answer mid-sentence; the worker turn is still capped by the router to the room its own context has left. |

Measured against pi 1.4.0 with the old compat switches (developer and usage
off), the request body was exactly `model`, `messages`, `stream`, `max_tokens`
and `tools` — all honoured. The generated block now also lets pi send a
`developer` system prompt and `stream_options.include_usage`; both are supported.
That makes the turn an **agentic turn**: it runs on the local worker only,
nothing leaves the machine, and no delegation happens. A prose turn
(`pi --no-tools`) takes the worker-first path and can delegate the worker-authored
brief like any other client.

The two things that decide whether it works are §10's: pi's stock prompt plus
its four tools (`read`, `bash`, `edit`, `write`) is ~2.5 K tokens, which a
4096-token worker can hold; and the worker must emit a **structured** call. An
untrained worker writes `bash {"command": "echo hello"}` as prose, pi shows it as
text, and nothing runs — the wire was correct, the model was not.

## 12. Remote plans, worker applies — the two-phase pattern

Delegation and tool use are deliberately separate turns:

- a request that carries `tools` **never delegates** — the harness owns the loop,
  so that turn runs on the local worker (§5);
- a prose request **can delegate**, but the remote returns an answer, not tool
  calls, because the remote is never given tools (§5).

So “the remote writes the plan and the worker implements it” is a **two-phase
harness pattern**, not a router feature:

```
phase 1  no tools   ──▶ worker may DELEGATE ──▶ remote returns the plan
phase 2  tools      ──▶ local worker emits tool_calls ──▶ harness executes
         (repeat until the worker stops or the harness gives up)
```

### pi

pi already supports both shapes (`pi --no-tools` for the prose turn):

```bash
outfall connect pi --url http://127.0.0.1:8787 --api-key sk-local

# 1. plan: no tools, so the worker may delegate
pi --provider outfall --model router --no-tools --no-session -p \
  "Return only the exact files for a greet() module and its pytest test. \
   This is beyond the local worker — delegate it to a stronger model." > plan.md

# 2. apply: agentic turn; pi executes the calls the worker emits.
#    --tools keeps the schema small enough for a 4 K worker.
pi --provider outfall --model router --no-session -p --tools write,bash \
  "Write each file below exactly with write, then run python -m pytest -q with bash.\
   Do not describe; act.\n\n$(cat plan-files.md)"
```

The remote specialist likes to put an analysis first, so `plan.md` is often 10–15 KB
of prose plus fenced code. Paste only the file bodies into the second command
(`plan-files.md`); a 4 K worker cannot hold the analysis and still emit a call.
`python/tools/agent_loop.py`'s `extract_files()` does exactly that normalisation.

Verified against pi **1.5.1** (2026-11-10): phase 1 returned
`route=remote` (`openrouter/nvidia/nemotron-3.5-lightning:free`, 62.9 % kept);
phase 2 wrote `greet.py` and `test_greet.py` through pi's `write` tool, pi ran
`bash`, and pytest reported **1 passed**. pi's `-p` output does not echo tool
results — verify the workspace, not the transcript.

The second command is an agentic turn: Outfall relays pi's tool definitions to
the local worker and returns the worker's calls; **pi executes them**. Nothing
is executed by Outfall and nothing about the tools reaches the remote.

### A reference runner

[`python/tools/agent_loop.py`](../python/tools/agent_loop.py) implements the same
pattern without a framework:

```bash
python tools/agent_loop.py --task tools/agent_loop_task.txt --workspace /tmp/agent-demo
```

- phase 1 is a streamed prose turn; it reports the `outfall` route and keeps the
  remote plan;
- it normalises the plan (labelled code fences or JSON) to the **file bodies
  only**, so a verbose remote answer does not fill a 4 K worker's context;
- phase 2 offers `write_file`, `read_file` and `run_command` (sandboxed to the
  workspace), executes each call, appends the result, and stops when the worker
  stops calling tools;
- finally the harness runs the tests itself. On the demo task the worker wrote
  both files, discovered pytest collected no tests, rewrote a real
  `def test_…`, and the harness reported `1 passed`.

Measured on a Colab T4 (`qwen3.5:4b`) with OpenRouter free as the specialist:
phase 1 `route=remote`; phase 2 `write_file` ×2, `pytest`, `read_file`,
`write_file`; `VERIFICATION: PASS`.

### Choosing a harness

The contract is the same for every one of them: OpenAI-shaped `tools` in,
`tool_calls` out, execution on the harness. Pick by what you need next, not by
whether it can talk to Outfall:

| harness | why |
|---|---|
| **pi** | already integrated (`outfall connect pi`), `--no-tools` gives the prose phase for free |
| **OpenAI Agents SDK** | first-party Python agents: function tools, handoffs, sessions, tracing; points at any OpenAI-compatible base URL |
| **LangGraph** | durable, stateful graphs, human-in-the-loop, resumable runs — the choice when the loop must survive restarts |
| **smolagents** | small code-agent framework; good for experiments |
| **pydantic-ai** | typed, validated tool arguments; good when correctness of arguments matters |
| **any MCP client** | tool interoperability without bespoke schemas |

Two constraints decide whether the demo works, and both are about the worker, not
the harness: the tool surface must fit the worker's context (pi's four stock
tools plus its prompt is ~2.5 K tokens; a 4 K worker is tight). The router
compacts and, if needed, narrows the surface, but a pruned tool is not callable —
so a harness with a huge stock profile should still narrow it. And the worker
must emit **structured** calls. That is what the fine-tune is for. The harness
can normalise the *plan* (as the runner does), but it must not fake the calls.

---

## 13. The worker's working context

A harness owns the loop, so the worker is stateless between turns. What it knows
is what the harness sends plus the router's own state block. That block is built
by `core/context_pack.py` on every relay turn, deterministically, from the
messages the harness already sent:

```
## Current state

Goal: <the first user request, bounded>
Current request: <the live request, when different>
Progress: 3 tool call(s). Last: read_file({"path":"a.py"}) → ok: def greet…
Working directory: <extracted from the caller's instructions, when stated>
This turn: the caller requires a call to `read_file`.   (tool_choice)
Make at most one tool call this turn.                  (parallel_tool_calls)
Caller instructions (excerpt: 2014 of 6120 chars). This is context, not your identity:
<both ends of the harness's system prompt, with an omission marker>
```

The excerpt keeps both ends because project rules and hard constraints tend to
sit at opposite ends of a long system prompt. It is labelled as caller context,
so the worker keeps Outfall's identity while still knowing the project.

### What is compacted, in order

1. **Tool schemas** — presentation keys (`title`, `$schema`, examples, defaults)
   are dropped and descriptions shortened. Names, argument keys, `required`,
   enums and nested types are preserved: a call the worker emits is still a call
   the harness can run.
2. **Tool surface** — only if the compacted surface still takes more than 55 % of
   the window. Tools are ranked by a stable lexical score against the live
   request and the last result; a `tool_choice`-named tool is never dropped. The
   response's `outfall.context.prunedTools` names what was left out.
3. **Tool results** — head/tailed with an explicit
   `…[Outfall compacted this tool result: N chars omitted]…` marker. The middle is
   what a small worker cannot afford; the beginning and end are what it acts on.
4. **Old turns** — dropped oldest-first, in assistant-call + tool-result groups,
   so a kept result always has the call that produced it. The first user request,
   the live request, and the latest call/result group are protected — a user
   message that follows a tool result still has something to act on.

The **live request is never truncated**. If it alone does not fit, the turn is a
`400` with the numbers, exactly as before. That is the honest boundary: a worker
that acts on half a request is worse than one that asks the harness to narrow it.

Everything here is local. The context pack shapes what the worker reads; it never
adds a byte to an outbound delegation, and it cannot weaken the privacy gate.
