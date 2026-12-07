# Phase 1 blueprint — the universal hybrid

**Status:** rewritten 2026-12-06. **Owner:** Product Designer. **Ratifies:**
Solution Architect for contracts and threat model; the lead for scope, defaults
and the release call. **Supersedes:** the gateway-shaped blueprint of the same
date (paused), and the `prepare/execute` core. **Frame:** the agent-native
re-conception; the harness is the proving ground, the base URL is the
destination.

**Phase 1 in one sentence:** Outfall is a hybrid agent you own, reachable from
any OpenAI/Anthropic harness with one base URL; the Pi harness is the reference
client that proves the full control surface.

**Release mapping:** 0.3.0 (the boundary engine) ships first. Phase 1 is **0.4.0**
for the runtime/base URL and **0.1.0** for `@outfall/pi`. The 0.3.0 release is not
changed; phase 1 builds on the merged tree.

---

## 1. The product contract

### User

The privacy-first developer or technical analyst working in a local repository.
They want an agent that runs on their machine, keeps the conversation local,
remembers their work, and borrows frontier reasoning only for the step that
needs it.

Phase 1 is coding first. The harness is not a general desktop agent.

### The core product

A new hybrid mode for AI:

1. **The user owns the data.** The conversation, the memory and the model are
   local. The frontier receives a derived artifact, never the transcript.
2. **Personalized intelligence without hassle.** The agent remembers tasks,
   decisions and preferences automatically; the worker’s context is assembled
   from that memory; the user can inspect and revoke it. No training is required
   for the memory to be useful.
3. **Frontier performance when the task needs it.** The frontier is a capability
   the agent invokes: `consult` (a procedure) or `delegate` (a plan/result). It
   is not the default and not the destination.

### The two frontier modes

| Mode | What the frontier gets | What comes back | Who applies it |
|---|---|---|---|
| **Consult** (guide) | a goal artifact derived from the task | a procedure | the local worker, with its tools |
| **Delegate** (subagent) | a worker-authored brief, plan-only in phase 1 | a complete result or plan | the local worker, with its tools |

No tool results cross in phase 1. A tool-using subagent is phase 2.

### The two clients, one runtime

| Client | What it is | What it gets |
|---|---|---|
| **Universal base URL** | any OpenAI/Anthropic harness: OpenCode, Cline, Codex, Claude Code, pi, an SDK | the local worker + tools, the hybrid capability call, the gate, the ledger, the constitution, the receipt in the dashboard/API |
| **Outfall reference client** | the Pi package | the same, plus inline capability calls, pre-flight approval, memory and receipt views, the strongest control surface |

The base URL is the **agent’s API**, not a compatibility shim. The Pi package is
the reference client; it cannot depend on an endpoint the base URL cannot reach.

### Scope

**In:** coding tasks; local worker with tools; consult; plan-only delegate; the
universal base URL; the Pi reference client; memory v0; constitution v0;
provenance receipts; private mode; one frontier provider minimum; one external
harness acceptance.

**Out:** training or personalization weights; tool-using subagent; multi-user;
hosted; non-coding tasks; MCP; vision; automatic escalation without a visible
policy; future domain-specialized workers.

### Success metric

One real coding task where:

- the local worker performs the majority of the tool steps;
- at least one consult or delegate capability call is prepared and recorded;
- the ledger shows exactly what left, for which capability, from which memory
  items, and why;
- no conversation bytes appear in any payload;
- private mode crosses nothing even when the worker fails;
- a denied capability call is recorded and the task continues locally;
- the same task shape works through the base URL in a second harness.

### Release criterion

A clean install of the Outfall runtime and the Pi reference client, pointed at a
local worker and one frontier provider, completes the task in under 15 minutes;
consult and delegate both work; the base URL works in a second harness; the
memory and receipt views work; the approval and denial paths work; the failure
matrix passes.

### What not to say

- “The frontier never sees your work.” Consult sees a goal artifact; delegate
  sees a brief. The claim is **the conversation never crosses**.
- “Fully autonomous.” Phase 1 is a supervised hybrid with a visible capability
  call.
- “Works with every harness” until the external-harness acceptance passes; the
  claim is “one base URL” for the tested harnesses.
- “Learns your work” in the present tense about weights. Phase 1 remembers in
  memory; training is later.
- A tuned worker, 80 %, a cost saving, a savings percentage.

---

## 2. The strategy

**Why harness first.** Pi is the proving ground. It gives the full control
surface — tools, an extension API, inline approval, memory and receipt views — and
lets us test the hybrid against a real agent loop. It is not the destination.

**Why the base URL is the destination.** The final product is a hybrid agent any
harness can use by changing one base URL, the way a client switches between
OpenAI and Anthropic. The runtime owns the hybrid, the memory, the constitution
and the receipt; the harness is a client.

**Future.** Multiple domain-specialized workers behind the same base URL. The
hybrid selects the worker; the boundary, memory and receipt are unchanged. Not
phase 1.

**What we are not building.** Another generic router, another policy proxy, a
Pi-only agent, a new wire protocol. The gateway is the agent’s port; the
constitution is the agent’s operating contract; the capability broker is the
agent’s capability model.

---

## 3. The system picture

```
Pi reference client ─┐
OpenCode / Cline   ──┼── one base URL (/v1) ──→ Outfall runtime
Codex / SDK / curl ─┘                           │
                                                ├─ local worker + tools
                                                ├─ memory (local, provenance)
                                                ├─ constitution (local, versioned)
                                                ├─ capability broker
                                                │    local | consult | delegate
                                                ├─ deterministic gate
                                                ├─ crossing ledger + receipt
                                                └─ provider chain (frontier)
                                                          │
                                                          ▼
                                                   frontier model
```

**Trust boundary.** The runtime, the local worker, the memory, the constitution
and the ledger are the local trusted base. The frontier is untrusted. A harness
is a client; the base URL accepts its requests and enforces the boundary. The Pi
package is part of the trusted local base; third-party Pi extensions are not.

**One language for the core.** The runtime and base URL stay pure Python. The Pi
package is a TypeScript client in a separate repo, like the site. It adds no Node
toolchain to the Python core.

---

## 4. The universal base URL contract

### Wire surfaces

The existing surfaces remain:

- `POST /v1/chat/completions` (OpenAI Chat)
- `POST /v1/responses` (OpenAI Responses)
- `POST /v1/messages` (Anthropic Messages)
- `POST /v1/messages/count_tokens`
- `GET /v1/models`
- `GET /v1/capabilities`

### Models

The hybrid catalog is **`router`** and **`local`**:

- **`local`** — the worker only; no capability call; no crossing. The harness
  executes the worker’s tool calls.
- **`router`** — the worker first; if the worker emits a capability token
  (`DELEGATE <brief>` or `ASK <goal>`), the runtime executes the capability under
  the constitution, applies the result locally, and returns one normal response.

Remote provider model ids are **not advertised** on the hybrid catalog. The
provider chain is internal. A client that sends a provider id gets a clear 400
naming `router`/`local`. This removes the old “select gpt-4o and get the worker”
trap.

### Capability tokens

The worker has two capability tokens:

- `DELEGATE <brief>` → **delegate**: the worker-authored brief crosses; the
  frontier returns a plan/result; the worker applies it.
- `ASK <goal>` → **consult**: the goal artifact crosses; the frontier returns a
  procedure; the worker applies it.

The exact token names are an Architect decision; the recommendation is to reuse
`DELEGATE` and `ASK` rather than add a third protocol. The tokens are stripped
from the client-visible prose.

### How the base URL runs a capability

`model: router`:

1. the local worker answers, or emits `DELEGATE`/`ASK`;
2. the runtime builds the artifact (brief or goal), runs the handover guard/brief
   check and the deterministic gate;
3. the constitution decides: `auto`, `deny`, or `ask` (see below);
4. `auto` → the ledger writes the prepared record, the provider chain is called,
   the result is injected into a local apply turn, and the client receives the
   final answer/tool calls;
5. `deny` → nothing crosses; the worker gets a nudge and continues locally;
6. `ask` → not supported inline on the base URL in phase 1; the runtime treats it
   as `deny` with a clear event, and the client is told to use the reference
   client for per-crossing approval. (The reference client uses the inline
   extension in §8.)

The client sees one normal response. The capability call and the receipt are in
the ledger/dashboard.

### The apply step

The frontier result is **advice**, not execution. The runtime injects it into a
local worker turn with a label:

- consult: “A teacher returned this procedure. Apply it with your tools; do not
  assume it executed anything.”
- delegate: “A specialist returned this plan/result. Apply it with your tools;
  the conversation and tool results stayed local.”

The worker may answer, or emit tool calls for the harness to execute. The remote
never receives tool results in phase 1.

### Session and task identity

`x-outfall-session: <id>` is optional. When present, the ledger groups the
session; when absent, the runtime generates a task id per request. The Pi package
sets it. The base URL works without it.

### Capabilities

`/v1/capabilities` adds:

```json
"outfall": {
  "hybrid": true,
  "modes": ["local", "router"],
  "capabilities": ["consult", "delegate"],
  "inlineApproval": "prepare_execute",
  "memory": true,
  "constitution": true,
  "sessionHeader": "x-outfall-session",
  "api": "v1"
}
```

The Pi package checks these at startup.

---

## 5. The runtime

### Worker and tools

- The local worker answers and chooses tools. The harness executes the tools.
- The runtime assembles the worker context from the task, the tool state, the
  caller instructions and the **memory block** (below).
- The 256k–512k target reduces the need for compaction; the current fit check
  remains. The target worker is a **Qwen3-Coder-30B-A3B-class** model on
  **Linux + vLLM at 256k**; the Mac/laptop tier is **Qwen3.8-27B** on
  MLX/Ollama. The 4B phi4-mini is the baseline, not the target. See
  `handoffs/2026-12-07-model-os-runner.md`.

  **Runner packaging:** the wheel stays pure Python. Two **managed** runners:
  mistral.rs (portable/package) and vLLM (target server). `outfall init` detects
  any OpenAI-compatible endpoint; if none, it offers the mistral.rs
  installer/binary (Rust, MIT, GGUF/safetensors, OpenAI+Anthropic). Ollama/MLX/
  SGLang are BYO endpoints, not managed. llama.cpp is rejected after the demo.
  The base URL does not change.

### Memory v0

A local, provenance-aware store at `~/.outfall/memory.sqlite3`, owner-only (0600),
stdlib `sqlite3`:

| Column | Meaning |
|---|---|
| `id` | stable id |
| `kind` | task_summary, decision, preference, artifact, lesson_candidate (later) |
| `text` | the memory content |
| `source` | session/task/tool/user |
| `session_id`, `task_id` | provenance |
| `created_at`, `last_used_at` | time |
| `sensitivity` | private, internal, shareable |
| `confidence` | 0–1 |
| `pinned` | user pin |
| `revoked_at` | soft delete |

**What is automatic, without hassle:**

- a task summary and outcome at the end of a session/turn (worker/runtime
  generated, bounded);
- decisions and preferences the agent explicitly records (`remember`);
- the memory is local; the user can inspect, pin, revoke and export.

**What the worker sees:** a bounded memory block: pinned items, recent items, and
items relevant to the task (deterministic lexical score; no model). The runtime
never dumps the whole store into the prompt.

**What a capability artifact may carry:** only `sensitivity=shareable` items;
the broker builds a provenance manifest listing the memory ids included and the
items omitted. The user sees it in the approval/receipt.

**What it is not:** a training set. Phase 1 memory is context, not weights.
`lesson_candidate` rows are recorded but not promoted; training is phase 2.

**User commands:** `outfall memory list|show|pin|revoke|export|delete` and the Pi
`/memory` view. The data is the user’s; export/delete are first-class.

### Constitution v0

A local YAML file at `~/.outfall/constitution.yaml`, owner-only, versioned:

```yaml
version: 1
memory:
  auto_remember: true
  default_sensitivity: private
  shareable_kinds: [task_summary, preference]
capabilities:
  local: allow
  consult: ask        # ask | auto | deny
  delegate: ask
clients:
  base_url: auto      # auto | deny; ask is not inline on the base URL
  reference: ask      # the Pi package uses the inline approval
approval:
  session_allow: [consult]
providers:
  frontier: [openai, anthropic]   # configured provider names
```

- The runtime validates the file; an invalid constitution falls back to the
  safe default (`local` only) and reports it.
- The dashboard/CLI/Pi can edit it; every change is versioned.
- The constitution is the agent’s operating contract, not a proxy policy.
- A capability the constitution denies does not cross; the worker is nudged and
  continues locally.

### Capability broker

One broker for every client:

| Capability | Artifact | Producer | Result | Apply |
|---|---|---|---|---|
| `local` | none | — | worker answer/tools | local |
| `consult` | goal artifact | the worker/ASK envelope | procedure | local worker |
| `delegate` | brief artifact | the worker/`DELEGATE` | plan/result | local worker |
| `train` (later) | curated dataset | memory + consent | adapter | local worker |

The broker owns: artifact construction, the handover guard/brief check, the gate,
the provenance manifest, the ledger, the provider chain and the receipt. The
existing `privacy/`, `handover.py`, `brief.py`, `crossing.py` and provider
registry are reused.

### Receipts

The crossing ledger becomes the receipt. New fields:

- `capability` (`consult`/`delegate`)
- `sessionId`, `taskId`, `preparedId`
- `artifactHash`
- `memoryIds` (the provenance manifest) and `memoryOmitted`
- `rule` (the constitution rule that allowed it)
- `approval` (`ui`/`policy`/`auto`)
- `gate` (outcome, hits, generalised)
- `provider`, `model`, `payload`, `payloadHash`
- `result` (ok, latency, tokens, cost, error)

The `prepared` record is written immediately before the provider call; an
unwritable ledger blocks. `denied` records the denial. The dashboard, CLI and Pi
`/receipts` read the same ledger.

---

## 6. The hybrid behavior

### A local turn

The worker answers or chooses tools; the harness executes; the memory block is
available; nothing crosses. The runtime records a task summary candidate at the
end (bounded, private by default).

### A consult call

1. The worker emits `ASK <goal>` (base URL) or the agent calls
   `outfall_consult` (reference client).
2. The broker builds the goal artifact from the task and the shareable memory.
3. The handover check and gate run; the constitution says auto/ask/deny.
4. The ledger writes the prepared record; the provider chain is called.
5. The procedure is injected into the worker’s next turn; the worker applies it.
6. The receipt links the procedure to the memory and the rule.

### A delegate call

1. The worker emits `DELEGATE <brief>` (base URL) or the agent calls
   `outfall_delegate` (reference client).
2. The broker runs the worker’s brief authorship, the handover guard and the brief
   check; it attaches at most a thin slice of referenced material under the
   existing cap.
3. The gate runs; the constitution decides.
4. The ledger writes; the provider chain is called; the frontier returns a plan.
5. The plan is injected into the worker’s next turn; the worker applies it with
   tools.
6. The receipt links the plan to the brief, the memory and the rule.

### Private / no remote / failure

- **Private:** no capability call; the worker answers locally or says it cannot.
- **No provider:** `no_target`; the worker continues locally.
- **Gate blocked:** no crossing; the worker gets a nudge; the event carries the
  gate outcome.
- **Audit/ledger unwritable:** fail closed; nothing crosses.
- **Provider failure:** the chain falls back; if all fail, the task stays local
  with the error.
- **Denied:** recorded; the worker continues locally.
- **Base URL `ask`:** treated as `deny` with a clear event; the reference client
  is the inline-approval path.

---

## 7. The Pi reference client

### Provider

- Register `outfall` with the base URL (`/v1`) and an **LLM-scoped key**.
- Models: `outfall/local` (default) and `outfall/router` (opt-in).
- The launcher writes a profile with only the Outfall provider.

### Main model and tools

- Default main model: `outfall/local` — the worker with tools, **no hidden
  crossings**.
- The agent’s capability tools: `outfall_consult`, `outfall_delegate`,
  `outfall_remember`, `outfall_recall`.
- Commands: `/consult <goal>`, `/delegate <task>`, `/memory`, `/receipts`,
  `/outfall`.
- `outfall/router` is opt-in with a warning: the worker may auto-escalate under
  the constitution.

### Inline approval

The package uses the optional inline extension (§8):

- prepare → show the artifact, the provenance manifest, the provider chain, the
  gate summary, the char counts, the rule;
- approve/deny; deny with a reason; “allow consult for this session”;
- execute → the result is injected; the agent applies it.
- The UI never prints secrets the gate removed; the artifact is already sanitized.

### Memory and receipts

- `/memory` lists items, provenance, sensitivity, pinned/revoked; pin/revoke;
  export.
- `/receipts` shows the session’s capability calls, memory ids, rules, providers,
  gate outcomes and results.
- The package reads them through the runtime’s `/v1/outfall/*` read endpoints
  (LLM-scoped), not the control-plane key.

### Tool policy

`tool_call` hook:

- allow `read`, `glob`, `grep`;
- ask for `write`, `edit`, `bash`;
- deny paths matching secrets (`.env`, keys, credential stores) by default;
- network commands ask;
- configurable; visible in `/outfall`.

This is separate from the capability gate. The product says: frontier
capabilities are gated and receipted; local tools are under the harness policy.

### Distribution

- Separate repo `outfall-pi` (MIT), package `@outfall/pi` (fallback
  `pi-outfall`), peer Pi `>=1.x <2`.
- `outfall harness` checks the runtime, worker and Pi; writes the profile;
  starts Pi. It prints install commands rather than silently installing Node or
  third-party code.
- The package is tested against a pinned Pi version with a fake runtime; the core
  repo gains no Node toolchain.

---

## 8. The optional inline capability extension

For the reference client and any harness that can show a payload before sending:

- `POST /v1/outfall/prepare` — runs the worker/artifact/guard/gate, returns the
  exact payload, hash, provenance manifest, provider chain, rule, expiry and a
  prepared id.
- `POST /v1/outfall/execute` — verifies the prepared id, session and hash; writes
  the prepared ledger record; calls the provider; returns the result.
- `POST /v1/outfall/deny` — records the denial; discards the prepared payload.

This is a **progressive enhancement**, not the product’s only path. The base URL
runs the hybrid without it. Any harness that implements the three calls gets the
inline control; the Pi package is the reference implementation.

The same broker, gate, ledger and receipt sit behind both paths. The extension
does not create a second policy layer.

---

## 9. Security and privacy

**The invariant.** The conversation never crosses. Consult gets a goal artifact;
delegate gets a worker-authored brief; no tool results in phase 1.

**Controls, in order:**

1. **Local worker first.** The worker handles the task; the frontier is a
   capability, not the default.
2. **Artifact authorship.** The worker writes the brief/goal; a client never
   assembles outbound text.
3. **Handover guard and brief check.** Empty, whole-task, over-4,000-char and
   uncarried-material briefs are refused or repaired.
4. **Deterministic gate.** Generalise → redact → rescan → block.
5. **Constitution.** Auto/ask/deny; memory sensitivity; provider classes.
6. **Approval.** The reference client shows the exact artifact and provenance;
   the base URL uses policy auto/deny with the gate/ledger.
7. **Prepared receipt.** Written before the provider call; unwritable ledger
   blocks.
8. **Private mode.** No capability call, no provider.
9. **Local tool policy.** Read allow; write/edit/bash ask; secrets deny; network
   ask.

**What this does not protect against:**

- A compromised local process with the gateway token can call `/v1` without the
  UI. The approval is a product control, not a defense against local root.
- A base-URL harness on `router` auto can trigger a capability without a
  per-crossing prompt. The user’s controls are `local`, `deny`, the constitution
  and the receipt; the reference client adds approval. The claim must say this.
- A pattern gate does not catch every semantic secret; the user sees the artifact
  in the reference client; the base URL gets the gate and the receipt.
- A malicious remote plan can try to steer local tool calls; phase 1 is plan-only;
  the local tool policy applies.
- A user who adds a direct frontier provider in their harness bypasses the base
  URL. The reference launcher ships only Outfall; the docs say so.

**Threat tests:** conversation bytes cannot reach an artifact; whole-task/empty
briefs refused; private never prepares; denied has no prepared; unwritable ledger
blocks; expiring prepared ids refused; memory manifest matches the payload;
capability artifact excludes private memory; direct provider bypass warned; local
secret path denied.

---

## 10. Phase 1 acceptance

### A. Pi reference client (full control)

- A real coding task with Pi’s tools.
- One `consult` or `delegate` call: prepare → show artifact/provenance → approve →
  execute → result injected → worker applies.
- The memory block is used; a preference is remembered and recalled in a later
  session; the user pins/revokes it.
- The receipt shows the capability, memory ids, rule, provider, gate, result.
- `deny` records the denial and the task continues locally.
- Private mode crosses nothing.

### B. External harness via the base URL (universal)

- One harness (OpenCode, Cline, or Freehand in a container) points at `/v1`,
  model `router`. Freehand is a candidate, not the reference client.
- A real coding task; the worker emits `DELEGATE`/`ASK`; the runtime executes
  under the constitution, applies the result, returns one response.
- The same memory store is used; the receipt appears in the dashboard.
- No conversation bytes; the ledger verifies.
- This is the one-base-URL test. If it fails, phase 1 is not done.

### C. Clean install

- `outfall harness` + Pi + `@outfall/pi` on a clean machine in under 15 minutes,
  with a local worker and one frontier provider.
- The base URL harness setup is documented and tested with the same runtime.

---

## 11. Build plan

### Workstreams

| Workstream | Owner | Output |
|---|---|---|
| Contracts, threat model | Solution Architect | base URL capability contract, memory/constitution/receipt schema, inline extension, capabilities |
| Runtime/base URL | Backend Builder | memory v0, constitution, broker, `router`/`local`, capability tokens, receipts, dashboard/API |
| Reference client | Frontend Builder / Builder | `@outfall/pi`: provider, tools/commands, inline approval, memory/receipt views, tool policy |
| Launcher/install/docs | Builder / DevOps | `outfall harness`, profile, quickstart, clean-machine test |
| Verification | QA | base URL E2E, Pi E2E, privacy red-team, failure matrix, clean install |
| Product/claims | Product Designer | scope, UX copy, claims, release note |

### Gates

| Gate | What must be true | Falsifier |
|---|---|---|
| **G0 — decisions** | D1–D17 signed; the target model/OS/runner bake-off is run and the winner named; contracts frozen; no prototype | A decision still changes the base URL contract |
| **G1 — contracts** | base URL capability behavior, memory/constitution/receipt schemas, inline extension, capabilities | The base URL cannot expose the hybrid without private APIs |
| **G2 — runtime/base URL** | `router`/`local`, capability tokens, broker, memory v0, constitution, receipts; fake worker/provider tests | The worker cannot author a usable artifact/apply the result |
| **G3 — external harness** | OpenCode/Cline/Freehand (container) at the base URL; hybrid + receipt + no conversation bytes | The base URL works only with the Pi package |
| **G4 — reference client** | Pi provider/tools/commands/inline approval/memory/receipts; E2E | Pi’s extension API blocks the provider/tools |
| **G5 — QA/release** | clean install <15 min; privacy red-team; both clients; ledger verifies | Any P0/P1 privacy or control failure |

**Order:** G0 → G1 → G2 → **G3 (base URL first)** → G4 → G5.

The external-harness gate comes before the Pi client. The universal path is the
destination; the reference client is the full-control layer.

### Test plan

- **Unit:** artifact construction, guard/brief, gate, constitution, memory
  retrieval, receipt, capability tokens, model catalog.
- **Integration:** fake worker/provider; `router` auto/deny; `local`; consult;
  delegate; private; no target; gate block; ledger unwritable; provider fallback;
  apply step; expiry (inline).
- **Base URL E2E:** OpenCode/Cline/Freehand (container); real worker/provider; one capability; receipt;
  no conversation bytes.
- **Pi E2E:** provider, tools/commands, inline prepare/approve/execute/deny,
  memory/receipts, tool policy.
- **Privacy red-team:** conversation bytes; private memory in an artifact;
  whole-task brief; secret path; direct provider; malicious plan; ledger failure.
- **Baseline:** the same task on mini-swe-agent for solved/tokens/crossings; not a
  release gate.

---

## 12. Decisions to sign

| # | Decision | Recommendation |
|---|---|---|
| D1 | Core product | hybrid agent; base URL universal port; Pi reference client |
| D2 | Runtime ownership | runtime owns worker, memory, constitution, capabilities, receipts; clients are thin |
| D3 | Base URL models | `router`/`local`; remote ids hidden/rejected; one model contract |
| D4 | Capability tokens | reuse `DELEGATE` (delegate) and `ASK` (consult); strip from client prose |
| D5 | Base URL policy | `auto`/`deny`; `ask` only with the inline client; default `auto` with gate/ledger |
| D6 | Pi default | `local` + explicit capability tools; `router` opt-in; inline approval |
| D7 | Memory v0 | SQLite, provenance-aware; auto task summaries/preferences; pin/revoke/export; no training |
| D8 | Constitution | local YAML; memory/capability/provider rules; per-client defaults; versioned |
| D9 | Receipt | extend crossing ledger with capability, artifact, memory ids, rule, approval |
| D10 | Capability modes | consult (goal) + delegate (brief, plan-only); worker applies; no tool results |
| D11 | Session | optional `x-outfall-session`; base URL works without |
| D12 | Keys | LLM-scoped key for `/v1/*` and `/v1/outfall/*`; control key for dashboard/admin |
| D13 | Reference distribution | separate `outfall-pi` repo; `outfall harness`; pin Pi; tool policy |
| D14 | External acceptance | OpenCode, Cline or Freehand (container) via base URL, before the Pi client; Pi remains the reference |
| D15 | Worker class | Qwen3-Coder-30B-A3B class on Linux/vLLM 256k; Qwen3.8-27B Mac tier; 4B is baseline only |
| D16 | Out of phase 1 | training/weights, tool-using subagent, multi-user, hosted, MCP, vision, domain workers |
| D17 | Runner packaging | two managed runners: mistral.rs portable, vLLM target; other OpenAI-compatible endpoints BYO; llama.cpp rejected; no hard dependency; wheel stays pure Python |

If a decision is reversed, name the contract change before G1. No prototype before
G0.

---

## 13. Open questions for the Architect

- `ASK` vs a new `CONSULT` token; does the current ASK parser fit the hybrid?
- How does the base URL apply the result in one request: a second worker turn,
  a handback, or a streamed phase? What does the client see?
- Memory schema/retrieval: exact columns, lexical score, bounds; SQLite vs JSONL.
- Constitution schema and validation; how per-client defaults are selected.
- Receipt schema: memory ids, artifact hash, rule id, approval source.
- Inline extension: prepared-id lifetime, hash binding, session binding, denial.
- Token scopes for `/v1/outfall/*` read endpoints (memory/receipts).
- How the base URL handles `ask`: deny-with-event vs a pending approval endpoint.
- Model catalog: hide remote ids or reject them; migration from 0.3.0.
- Pi package: provider header support, tool schema, approval UI, package name.
- External harness acceptance: OpenCode vs Cline; the exact config.
- The 0.3.0 release: no changes; phase 1 is 0.4.0.

---

## 14. Falsifiers

- The base URL cannot run the hybrid without the Pi package → we built a
  reference-only product; stop and fix the contract.
- The worker cannot author a usable artifact or apply the result → guide-only or
  a stronger worker; the hybrid thesis is not proven.
- The memory does not improve a real task or the user’s control → the
  personalization frame is not earning its complexity.
- The artifact contains conversation bytes or private memory → stop; fix the
  broker/gate/guard before any release.
- The base URL auto path is indistinguishable from a router → the product has not
  differentiated; revisit the capability/provenance model.
- The reference client cannot show the artifact/provenance cleanly → the control
  claim fails; fix the UI or the artifact model.

---

## 15. Out of scope

Training on user data, sandbox orchestration, adapter return, weight-based
personalization, tool-using subagents, tool-result crossings, MCP, multi-user,
hosted, vision, non-coding tasks, future domain-specialized workers, cost/budget
as a product story.

---

*The phase is one question: can the worker do the work, and when it cannot, can
the user — or any harness through one base URL — hand the frontier exactly the
artifact they chose, see it, and keep the receipt? The Pi client proves the full
control; the base URL proves the destination.*
