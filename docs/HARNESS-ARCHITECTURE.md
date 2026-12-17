# Harness architecture — one router, three wire surfaces, no harness fork

**Status:** current. Read this before adding a harness-specific branch or another
prompt rule. Outfall is not a harness; it is the control plane a harness talks
to. A harness is a client of the OpenAI or Anthropic wire contract, not a
special case inside the router.

The test of the architecture is simple: **a harness that already speaks one of
the three surfaces works by changing a base URL and a key.** If it needs a
branch in `core/router.py`, the missing thing is a protocol adapter or a
control-layer rule, not a prompt.

---

## 1. The layers, bottom up

| Layer | Module / surface | What it owns |
|---|---|---|
| **1. Transport** | `gateway/gateway.py` | Auth, scopes, Host/Origin checks, body limits, SSE, route registration. |
| **2. Protocol adapters** | `gateway/openai.py`, `gateway/responses.py`, `gateway/anthropic.py` | Parse each wire format, validate fields, normalize to one internal `ChatMessage` list and one canonical `tool_calls` shape, serialize the answer back in that protocol. |
| **3. Wire normalization** | `contracts/tool_calls.py`, `gateway/util.py` | Roles, content parts, `developer` → `system`, function/custom tools, streaming deltas, usage, error shapes, `finish_reason` / `stop_reason`. |
| **4. Turn classification** | `core/router.py` `_is_agentic` | Prose turn (worker may answer or delegate) vs harness-owned tool turn (local relay). The harness conversation is the private task. |
| **5. Context assembly** | `core/context_pack.py`, `contracts/tool_surface.py` | Current-state block, bounded caller instructions, group-aware history compaction, bounded tool results, schema compaction and narrowing, hard fit check. |
| **6. Decoding** | `providers/local/completion_host.py`, `contracts/worker_protocol.py`, `contracts/tool_grammar.py` | Rendered worker bytes, parser, GBNF constraints (terminal call, offered names, schema keys, `tool_choice`, `parallel_tool_calls`). |
| **7. Tool-turn control** | `core/tool_plan.py` | Pure decision: relay / borrow a plan / nudge / strip. No model, no I/O. |
| **8. Delegation** | `core/handover.py`, `core/brief.py`, `privacy/`, `providers/registry.py` | Worker-authored brief → permission ceiling → gate → crossing record → provider chain → remote plan/answer. |
| **9. Execution boundary** | the harness | The router never executes a tool. Tool calls are relayed; the harness runs them and sends results back. |
| **10. Observability** | `protocol.py`, `core/request_log.py`, `/api/events`, `/api/crossings` | `request` pairs, `delegation_sent`, `crossing_recorded`, `context_compacted`, usage, cost, privacy outcome. |
| **11. Prompt** | `core/router.py` prompts | The last mile: identity and the two protocol tokens. It teaches the model; it does not implement the behaviour. |

Every layer below 11 is deterministic and testable without a model. That is the
point: a weak worker produces a worse **decision**, not a broken router.

---

## 2. The three wire surfaces

| Surface | Endpoint | Who speaks it |
|---|---|---|
| OpenAI Chat Completions | `POST /v1/chat/completions` | most coding agents: Cline, Roo Code, Continue, Goose, OpenCode, Cursor, Zed, Aider, OpenHands (via LiteLLM), pi |
| OpenAI Responses | `POST /v1/responses` | Codex CLI (`wire_api = "responses"`), newer OpenAI SDKs |
| Anthropic Messages | `POST /v1/messages` | Claude Code, Anthropic SDK clients, Zed's Anthropic provider |

Supporting endpoints:

- `GET /v1/models` — catalog, OpenAI and Anthropic shapes.
- `GET /v1/capabilities` — the authoritative field contract.
- `POST /v1/messages/count_tokens` — advisory estimate for Anthropic clients.
- `GET /health`, `/healthz` — liveness.

The Responses surface is **stateless**: `store` is always false,
`previous_response_id` is accepted but ignored, and the full input must be sent
on every turn. Function tools are relayed; Codex's `apply_patch` custom tool is
exposed to the worker as a one-string function and returned as a `custom_tool_call`.
OpenAI-hosted tools (web search, file search, code interpreter, computer use,
hosted MCP) cannot be executed by the router; they are skipped and reported in
`outfall.ignoredTools` and `x-outfall-ignored-tools`, never silently dropped.

---

## 3. Normalization rules

The adapters are the only place that knows a wire shape.

- **Messages**: OpenAI `system`/`developer`/`user`/`assistant`/`tool`;
  Responses `message` / `function_call` / `function_call_output` /
  `custom_tool_call` / `custom_tool_call_output`; Anthropic `system` plus
  `text` / `tool_use` / `tool_result` blocks. All become the internal
  `ChatMessage` list.
- **Tools**: OpenAI `{"type":"function","function":{…}}`; Responses
  `{"type":"function","name",…}` and `{"type":"custom","name",…}`; Anthropic
  `{"name","description","input_schema"}`. All become the OpenAI function shape
  internally. Custom tools carry one `input` string argument.
- **Calls**: every provider's call is normalized to
  `{"id","type":"function","function":{"name","arguments"}}`, with arguments as
  JSON text. A nameless call is dropped; a call for a tool nobody offered is not
  a call.
- **Streaming**: OpenAI `chat.completion.chunk` + `delta.tool_calls`; Responses
  typed events (`response.output_text.delta`, `response.function_call_arguments.delta`,
  `response.custom_tool_call_input.delta`); Anthropic `content_block_*` plus
  `input_json_delta`.
- **Roles**: `developer` is `system`; an unknown role is a 400, never coerced.
  Anthropic `thinking` / `redacted_thinking` are opaque and dropped; images and
  files are refused on every surface because the local worker reads text.

---

## 4. A tool turn is still a local turn

A request carrying `tools` or tool history is a **harness-owned tool turn**. The
harness owns the loop, the session and the execution. The router:

1. classifies the turn as agentic;
2. builds the worker context (state, bounded caller instructions, compacted
   history, compacted/narrowed tool surface);
3. asks the local worker for one turn;
4. relays the worker's `tool_calls` back verbatim;
5. receives the tool result as the next harness turn and repeats.

The harness conversation never goes to a remote. Tool arguments reach the
harness byte-for-byte because they never left the machine. The router has no
tool executor and no allow-list.

---

## 5. Transparent tool-turn delegation

The worker can be stuck in the middle of a harness loop. The old answer was
"the harness must run a separate prose phase". The current answer is a
control-layer state machine (`core/tool_plan.py`) that keeps the harness out of
it:

```
harness turn (tools + history)
  → local worker
      ├─ tool_calls                         → relay to the harness
      ├─ text                               → relay to the harness
      └─ DELEGATE <worker-written brief>
            → one plan maximum per turn
            → handover guard + privacy gate + crossing record
            → provider chain (no tools, no conversation)
            → remote plan
            → plan injected as local guidance
            → local worker retry
                ├─ tool_calls                 → relay to the harness
                └─ text                       → relay to the harness
```

Rules enforced below the prompt:

- **Only the worker-authored brief crosses.** The harness conversation, tool
  definitions and tool results stay here. The remote sees a description of the
  next step, not the machine.
- **The crossing is recorded before it happens.** `privacy/crossing.py` writes
  the prepared record; an unwritable record blocks the call.
- **One plan per harness turn.** A second `DELEGATE` is stripped, never granted.
- **Private and no-remote are normal outcomes.** The worker gets one corrective
  turn with the private/solo nudge; the harness still gets a 200 with text.
- **The plan is advice, not execution.** The local worker still emits the tool
  call; the parser and grammar still validate it; the harness still runs it
  under its own permissions. The plan is labelled as untrusted guidance in the
  worker's context, and a conflict with the caller's rules is resolved in the
  caller's favour.
- **The harness sees one normal turn.** `outfall.planDelegated: true` and the
  crossing summary expose what happened; the tool-call response model stays the
  local worker.

The state machine is pure and tested without a model. The prompt only teaches
the `DELEGATE` token. A model that never emits it behaves exactly as before.

---

## 6. Compatibility matrix

**Status labels (ADR-004):** **Certified** = wire-fixture test + documented
recipe + a recorded live end-to-end run on a named version; **Recipe** =
uses a supported surface/fields and has a setup snippet but no live
certification yet; **Gap** = documented unsupported field/feature (400 names
it). Currently the OpenAI Chat, Responses and Anthropic wire contracts are
covered by hermetic tests and the Qwen4 gateway E2E evidence, and Pi has a
recorded live run; **the other rows below are recipes pending per-harness live
certification** — do not advertise them as tested integrations until certified.

| Harness | Surface | Setup | Notes |
|---|---|---|---|
| **Claude Code** | Anthropic Messages | `ANTHROPIC_BASE_URL=http://127.0.0.1:8787`, `ANTHROPIC_API_KEY=…`, `--model router` | tools, tool_use/tool_result, count_tokens, system arrays; `cache_control` ignored; `thinking` accepted no-op |
| **Codex CLI** | OpenAI Responses | provider block with `base_url = ".../v1"`, `wire_api = "responses"`, `disable_response_storage = true` | function tools + `apply_patch` custom tool; stateless; hosted tools reported as ignored |
| **Cline / Roo Code** | OpenAI Chat | provider `OpenAI Compatible`, base `.../v1`, model `router` | native tool calling |
| **Continue** | OpenAI Chat | `provider: openai`, `apiBase: .../v1` | native tool calling |
| **Goose** | OpenAI Chat | `OPENAI_HOST=http://127.0.0.1:8787` | native tool calling |
| **OpenCode** | OpenAI Chat | OpenAI-compatible provider, base `.../v1` | `AGENTS.md` is harness context |
| **Cursor / Zed** | OpenAI Chat / Anthropic | custom OpenAI base or Anthropic base | provider support varies by client version |
| **Aider** | OpenAI Chat | `OPENAI_API_BASE=.../v1`, `--model openai/router` | unknown model ids resolve to `router`; architect mode is two calls |
| **OpenHands** | OpenAI Chat via LiteLLM | `[llm] base_url = .../v1`, model `openai/router` | LiteLLM normalizes the wire |
| **pi** | OpenAI Chat | `outfall connect pi` | `--tools` controls the surface; `--no-tools` is the prose/delegation phase |

Aider's `openai/` prefix and any unknown model id resolve to the worker-first
`router` path. That is deliberate: a harness should not have to know the local
worker's model id.

---

## 7. What is intentionally not supported

These are not missing branches; they are outside the router's job:

- **Tool execution.** The harness executes. The router never runs a command.
- **Remote tool relay.** A remote never receives the harness conversation or a
  tool schema.
- **OpenAI-hosted tools** (web search, file search, code interpreter, computer
  use, hosted MCP). They are reported as ignored; the harness may execute its
  own equivalent.
- **Stateful Responses storage** (`store: true`, response retrieval,
  conversations). The router persists no completion.
- **Vision and file inputs.** The worker is text; every surface refuses
  images/files rather than silently dropping them.
- **MCP server management.** An MCP client harness can execute MCP tools and
  send the results back; Outfall relays tools; it does not host MCP servers.

---

## 8. How to add a harness

1. Identify the wire format it speaks (Chat, Responses, Anthropic). If one of
   the three, only configuration is needed.
2. If it sends a field the router refuses, add the field to the relevant
   `*_SUPPORTED` set with a real behaviour, or to `*_NOOP` with a reason.
   Do not add a harness name to `core/router.py`.
3. If it sends a new tool shape, add the conversion in the protocol adapter and
   a test that the worker sees the canonical shape and the harness gets its own
   shape back.
4. If it sends a control-flow requirement, put the decision in a pure module
   (like `core/tool_plan.py`), not in a prompt string.
5. Add the harness to §6 and to `HARNESS-INTEGRATION.md` only when the wire path
   is pinned by a test.

The contract is the protocol, not the harness. That is what makes a new client
a configuration change instead of a fork.
