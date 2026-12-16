# Contracts — Hybrid Beta (0.3.1)

**Date:** 2026-12-16 (initial 0.3.0 contract 2026-12-08). **Owner:** Architect.
**Source of truth:** this page for the interfaces;
`product/plans/2026-12-08-hybrid-beta-contract.md` for the build detail;
`product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md` for the
measured worker. Nothing here is a feature list; it is what the two halves code
against.

## 1. Wire surfaces

All three surfaces share `gateway/resolve.py` and therefore the same model ids.

| Surface            | Path                        | Streaming | Tools                                  |
| ------------------ | --------------------------- | --------- | -------------------------------------- |
| OpenAI Chat        | `POST /v1/chat/completions` | SSE       | relay                                  |
| OpenAI Responses   | `POST /v1/responses`        | typed SSE | relay (stateless)                      |
| Anthropic Messages | `POST /v1/messages`         | SSE       | relay                                  |
| Models             | `GET /v1/models`            | —         | lists `router`, the worker id, `guide` |
| Capabilities       | `GET /v1/capabilities`      | —         | the honoured-field contract            |

Auth: `Authorization: Bearer <token>` or `x-api-key`. `?token=` is not an API
method. `--llm-key` covers `/v1/*` only.

## 2. Model ids and precedence

| `model`                             | Route                                                                               | Crosses?               |
| ----------------------------------- | ----------------------------------------------------------------------------------- | ---------------------- |
| empty / `router`                    | worker first; delegate only if the worker writes `DELEGATE`                         | only a brief           |
| `local` / the worker's model id     | worker only; `DELEGATE` gets one nudge, then normal completion; no auto-ask/teacher | never                  |
| `guide` (alias `ask`)               | teacher path: knowledge cache first, then the frontier procedure                    | only the guide request |
| a provider name or `provider/model` | direct remote, gate still applies                                                   | the sanitized payload  |
| anything else                       | worker first (auto)                                                                 | only a brief           |

`guide` is resolved **before** the local and provider checks: neither a worker
model id nor a provider named `guide` can shadow the capability.
`GET /v1/models` lists it, and `outfall connect pi` writes `router`, `local` and
`guide` so the reference client can select the consult path without hand-editing
`models.json`. `x-outfall-private: true` (or the body marker) wins over `guide`:
the request is a **400** (`private mode forbids the teacher path`), not a silent
local answer.

## 3. Worker host contract

`local` is the worker/trust boundary, not the machine: a remote GPU host is
configured here. Pi only points at Outfall.

`local` config (the existing `LocalModelConfig`):

| Field             | Value for 0.3.1                                           |
| ----------------- | --------------------------------------------------------- |
| `provider`        | `"openai"` — the OpenAI-compatible host                   |
| `modelPath`       | the served model name, `qwen4-35b-a3b`                    |
| `nCtx`            | `262144` on 80 GB H100/H200 (no 24 GB Qwen4 claim)        |
| `baseUrl`         | `http://127.0.0.1:8000/v1` (or the Modal/private address) |
| `apiKey`          | the Modal Proxy Token / vLLM `--api-key`; never in a log  |
| `reasoningEffort` | `"none"` for fast worker turns (optional)                 |

The measured host is `Qwen/Qwen4-35B-A3B-FP8` at revision
`96ea0a8503cae69ab63ba4710bce595e50d2998e`, image
`docker.io/vllm/vllm-openai@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286`
(vLLM `0.1.dev26393+gf247de72b`; `qwen4` tool and reasoning parsers; `nvfp4` KV;
MTP speculative config; Modal Proxy Token auth). The remote worker relays native
`tool_calls`; it does not render Outfall's completion-protocol prompt. For a
smaller cloud host or a laptop, llama.cpp remains the completion-engine path
(`local.provider: "completions"`).

## 4. Guide (consult) contract

- Request: a normal chat request with `model: "guide"`. Tools are ignored (the
  teacher returns a procedure, not a call).
- Response: the teacher's text, prefixed `[teacher <provider>/<model>]`, or
  `[local knowledge] ...` when the cache serves.
- Ledger: one `kind="ask"` record, written before the provider call.
- Events: `ask_sent`, `crossing_recorded`, and the enclosing `request` pair.
- No provider / no teacher: the knowledge cache is consulted; if it misses, a
  **200 normal completion** carrying the no-teacher message, plus a `fallback`
  event. The body must not be error-shaped; a harness reading the message
  content must receive it.
- Timeout / provider failure: the normal provider failover; the ledger keeps the
  attempt; the turn returns the router's error shape.

## 5. Delegate contract

- The worker emits `DELEGATE <brief>` as a single line, or the tool-turn state
  machine borrows a plan from a brief the worker authored.
- `core/handover.py` refuses empty, whole-task and >4,000-character handovers;
  `core/brief.py` checks that the brief does not point at material it did not
  carry; the router attaches the material or gives one corrective turn.
- The gate runs generalise → redact → rescan → block.
- The prepared crossing record is written **before** the provider call; an
  unwritable ledger blocks the crossing.
- Events: `delegation_sent`, `privacy_sanitized` (when it fires),
  `brief_incomplete` (when it fires), `crossing_recorded`, `fallback`.

## 6. Ledger and events

- One prepared record per crossing, then one result record; both carry the same
  `taskId`; neither carries the conversation.
- `crossings` CLI and `/api/crossings` read the same file; the dashboard agrees.
- Event names used by the release gate: `request` (start/end pair),
  `delegation_sent`, `ask_sent`, `privacy_sanitized`, `brief_incomplete`,
  `fallback`, `crossing_recorded`, `context_compacted`, `error`.
- A privacy claim without a ledger row is not a claim; the test asserts the row.

## 7. Errors

| Case                                       | Result                                                                                                             |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------ |
| private + `guide`                          | **400 on stream and non-stream** (marker or `privacy.defaultPrivate`), before SSE; no provider call, no ledger row |
| `guide` + no provider / no teacher         | 200 **normal completion** with the message; `fallback` event                                                       |
| `model: local` worker dead end             | 200 **normal completion** with the local-only message; `fallback` event; no provider call, no ledger row           |
| private or `local` worker `ASK` / auto-ask | no sanitizer, teacher, provider, crossing or audit row; normal private/local completion                            |
| worker turn too large for `nCtx`           | 400; the client can shrink the task                                                                                |
| unknown model                              | worker first (auto), not an error                                                                                  |
| unwritable ledger                          | the crossing is blocked; error event; no provider call                                                             |
| remote tool target                         | 400 (remote tool relay is retired)                                                                                 |
| read-only gateway `/api/*` POST            | 403; danger actions need `x-confirm-danger: true`                                                                  |

## 8. Idempotency and ordering

1. Resolve the model → target.
2. Build the turn (context pack, tool surface).
3. If a crossing is needed: author → check → gate → **write prepared record** →
   provider call → write result.
4. Stream the answer; the client disconnect cancels upstream.
5. One `request` row per finished turn beside the per-call rows.

A retry after a provider error re-enters at step 3 with the same `taskId`; the
ledger keeps both attempts, so a retry cannot erase the first crossing.

## 9. Limits the page must carry

- The worker number is the measured scorecard with its runtime — **87.5 %**
  `six_tool_call%` (n=32; full bar n=96) on Qwen4-35B-A3B-FP8, one H100, vLLM
  `0.1.dev26393+gf247de72b`; the 37.5 % phi4-mini demo stays the baseline. No
  laptop Qwen4 claim.
- 256k (served 262,144) is an 80 GB server capability; there is no 24 GB Qwen4
  claim — use llama.cpp with a smaller GGUF on a laptop.
- Guide is user/harness-invoked; the worker does not auto-consult.
- Single operator, one process; no multi-user, SSO, approval flow or hosted
  offer.
- `model: "local"` (and the worker model id) never delegates; a forced-local
  dead end is a normal 200 completion + `fallback`, not a 500.
