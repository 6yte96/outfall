# Re-conception — from router/gateway to the owned agent

**Status:** discussion draft, 2026-12-06. **Why:** the phase-1 blueprint is still
shaped like a gateway with a policy layer. That is the wrong product. This note
restates the approach from the agent outward, before the decisions are signed.

## The critique

A router, gateway or policy layer sits **between** the user and the models. It
competes with LiteLLM/Portkey/DLP proxies on traffic control. It makes the
frontier the center and the worker a routing decision. It turns privacy into a
proxy filter and control into a receipt after the fact.

The blueprint's `prepare/execute` API is a better gateway. It is not a different
product. If we build it as written, we will have reinvented the wheel we said we
were not building.

The bet is ownership: **the agent, its memory, its model**. The frontier is
borrowed capability, not the destination.

## The new frame

**Outfall is an owned agent that runs with the user.** It has:

- a **local worker** — the model it owns;
- a **local memory** — the work it keeps, with provenance;
- **tools** — the work it does;
- a **constitution** — what it may remember, share and delegate;
- **capability calls** — the frontier it borrows;
- **provenance receipts** — the proof.

The frontier is not a provider or a destination. It is a **capability** the agent
invokes:

| Capability | What happens | What the frontier gets |
|---|---|---|
| `local` | the worker + tools | nothing |
| `consult` | the agent asks for a procedure; the worker applies it | a goal envelope derived from the task |
| `delegate` | the agent hands a plan-only brief to a frontier subagent; the worker applies it | a derived brief |
| `train` (later) | the agent exports a curated dataset to a sandbox and gets an adapter back | a derived dataset |

The unit of control is the **capability call**, not the HTTP request. The
boundary is **data provenance**, not a proxy filter.

## Four shifts

| Old shape | New shape |
|---|---|
| request → provider through a gate | task/session → capability call with a derived artifact |
| router / gateway | agent runtime + harness; the HTTP gateway is the agent's universal port |
| policy layer | constitution + provenance + consent |
| payload filtering | data ownership: memory labels, derivation, receipt |

## The universal base URL is the destination

The harness is how we prove the hybrid; **the base URL is how it reaches
everyone**. The final product is not a Pi-only agent. It is a hybrid agent that
any harness can use by changing one base URL, the way a client switches between
OpenAI and Anthropic.

Two tiers, one runtime:

| Tier | Who uses it | What they get |
|---|---|---|
| **Base URL** | any OpenAI/Anthropic harness: OpenCode, Cline, Codex, Claude Code, pi, an SDK | the local worker + tools, the hybrid frontier call, the gate, the ledger, the constitution, the receipt in the dashboard/API |
| **Outfall package** | the Pi reference harness | the same, plus inline capability calls, pre-flight approval, memory and receipt views, the strongest control surface |

The base URL is not a compatibility shim or a legacy adapter. It is the
**agent's API**. The Pi package is the reference client that proves the full
experience; the base URL proves the universal one.

**Progressive enhancement, not private APIs.** Every capability the Pi package
uses must be reachable through the gateway contract. The inline approval UI can
be an extension the package uses, but the underlying capability call, the
policy, the memory and the receipt must work without it. A harness that only
changes the base URL gets the hybrid with the default constitution and the
dashboard receipt; a harness with the package gets inline control.

**The phase-1 acceptance test includes both:** the Pi full-control task, and a
second harness pointed at the same base URL with model `router`. Both go through
the same runtime; both produce a receipt. The one-base-URL change is a phase-1
test, not a future feature.

## Memory and constitution

**Memory** is the personalization asset and the privacy boundary in one:

- items: task, decision, preference, lesson, artifact;
- each item carries source, time, sensitivity, shareability, confidence;
- the agent's context is assembled from memory;
- a capability artifact is derived from shareable/derived items;
- the user can inspect and revoke items.

**The constitution** is a local, versioned file:

- memory rules: what is private, what may be shared;
- capability rules: what is allowed, what needs approval;
- provider rules: which frontier class may be used;
- sandbox rules: later, for training.

The receipt links the capability call to the memory items and the rule that
allowed it. That is the product: not a filter, an ownership record.

## The harness

- **Pi + `@outfall/pi`** is the agent's surface.
- The agent's tools include `consult`, `delegate`, `remember`, `recall`. The
  frontier is a **tool**, not a model switch.
- The UI shows memory, capability calls, provenance and receipts.
- The user approves a capability call; the agent applies the result.
- **The HTTP gateway is the agent's universal port.** The Pi harness is the
  reference client; every other harness reaches the same runtime through the
  same base URL. The final destination is any OpenAI/Anthropic-compatible
  harness with one base URL change. The Pi package is the full-control client,
  not the only client.

## What phase 1 becomes

**The owned agent, reachable from any harness.**

- local worker + tools;
- memory v0: task notes, decisions, preferences; provenance; user view; recall;
- constitution v0: private/shareable, capability rules, provider rules;
- capabilities: `consult` + `delegate` (plan-only); no `train`;
- **the universal base URL**: `router`/`local` models, the worker's tools, the
  hybrid frontier call, the gate, the ledger and the receipt, usable by any
  OpenAI/Anthropic harness with a base URL change;
- **the Pi reference client**: the full-control experience — inline capability
  calls, pre-flight approval, memory and receipt views;
- capability call protocol: the gateway contract, with an inline approval
  extension for the package; no private-only path;
- provenance receipts: the ledger links the artifact to the memory items;
- phase-1 acceptance: the Pi task **and** one external harness via the base URL;
- out: training, tool-using subagent, multi-user, hosted, MCP, vision.

## What is reused, what is retired

**Reused as the engine:** worker prompt/context, tool relay, deterministic gate,
handover/brief, crossing ledger, provider chain, quotas, dashboard.

**Retired as the product surface:** “router”, “policy layer”, per-request
model selection, the idea that the gateway is a proxy product.

**Kept and promoted:** the HTTP gateway as the **agent's universal port**; the
Pi package as the reference client; the 0.3.0 boundary engine as the base-URL
contract.

We are not rebuilding the gate, the ledger, the worker or the provider chain. We
are changing what the product is around them.

## What changes in the blueprint

The blueprint's D2/D3/D4/D12 change:

- the main model is always **local**; the frontier is a capability tool;
- the capability call is a **tool call** from the agent, not a separate HTTP
  round-trip;
- the runtime derives the artifact, gates it, shows the provenance, records the
  receipt;
- the HTTP `prepare/execute` remains an adapter for external harnesses, not the
  own harness.

The memory and constitution become **phase 1 decisions**, not later. Training
stays phase 2, but memory v0 is the seed of personalization and must be in
phase 1.

## Open questions for the Architect

- Memory store: SQLite, JSONL, or an embedded store? What is the minimal memory
  item/provenance schema?
- How does the Pi package talk to the runtime: local RPC, a TypeScript SDK, or a
  loopback HTTP adapter?
- Does the own harness need the public gateway at all, or only the compatibility
  adapter for external harnesses?
- What is the constitution format, and how is it edited/versioned?
- How does the agent decide to consult/delegate: a model tool call, a user
  command, or both?
- What is the user-facing receipt view: the artifact, the provenance manifest,
  the memory items, the rule, the result?

## Falsifiers

- If the agent's memory does not improve a real task or the user's control, the
  agent-native frame is not earning its complexity.
- If the capability call is a renamed `prepare/execute` with no provenance or
  memory, we have rebuilt the gateway.
- If the harness cannot show provenance and approval cleanly, the control claim
  fails.
- If the worker cannot drive the capability tools, the agent frame collapses
  back into a proxy.

## The one-line product

**Outfall is a hybrid agent you own, reachable from any harness with one base
URL: it keeps your work, remembers it with provenance, and borrows frontier
reasoning only through a capability you can see, approve and audit.**
