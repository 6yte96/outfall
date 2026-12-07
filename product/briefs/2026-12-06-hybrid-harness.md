# Product brief — Phase 2: the hybrid harness

> **Superseded 2026-12-06 by the universal hybrid blueprint.** The harness is the
> Pi reference client; the base URL is the destination; the gateway is the agent's
> universal port. Read `plans/2026-12-06-phase-1-blueprint.md` and
> `plans/2026-12-06-agent-native-reconception.md`. The harness comparison below is
> retained as history.

**Status:** superseded 2026-12-06 by the universal hybrid blueprint. Owner:
Product Designer. The lead decides the phase boundary; the Architect owns the
contracts and the privacy model.

## Problem

The current product is a router and gateway for other harnesses. The hybrid mode
— the local worker handles the task with tools, and the frontier is used only for
the steps that need it — cannot be completed inside a harness we do not own. The
harness owns the loop, the router cannot execute a tool, and a remote tool target
is a 400. The result is the layer gap: the coding-agent workflow, where the
product is most useful, is the one where it is weakest.

The first phase is an Outfall harness distribution — a proven open-source loop
plus our package — that runs the hybrid and controls every model call.

## User

The privacy-first developer or technical analyst who wants an agent to work on
their machine, keep the conversation local, and borrow frontier reasoning only
for the steps that need it. Coding first: the harness is a coding harness, not a
general desktop agent.

## The bet

A local worker with tools, plus a deliberate frontier escalation policy, is
better for private work than either local-only or frontier-only. The two
escalation paths, initially:

1. **Guide** — the worker asks the frontier *how*; the frontier returns a
   procedure; the worker implements it locally. The frontier sees a goal-shaped
   envelope, not the task.
2. **Subagent** — the worker writes a brief; a frontier subagent receives the
   brief and returns a complete result or plan; the worker applies it locally.
   In phase 1 the subagent is **plan-only**: no tools, no multi-turn tool loop.

The boundary covers both. Every frontier call goes through the deterministic gate
and the crossing ledger. The conversation never crosses. A tool-using subagent is
phase 2, because every tool result is a new crossing and needs its own policy.

## Why our own harness

The gateway remains the product for bring-your-own-harness (OpenCode, Cline,
Codex, Claude Code, pi). The own distribution is the reference implementation of
the hybrid, not a replacement for the gateway. It does not have to fork the loop:
the Outfall package owns the hybrid orchestration, the provider seam and the
control surface on top of a proven harness. It exists because the hybrid needs:

- ownership of the tool loop and the subagent spawn;
- a pre-flight control surface for guide and subagent crossings;
- a session-scoped ledger and, later, a tool-result policy;
- a model contract that can say “frontier subagent” without running the worker
  first;
- one place where the user sees what left and can say no before it leaves.

An external harness can call the gateway, but its loop is not ours; the hybrid
orchestration and the control surface would be fragmented across two products.

## Harness decision

Criteria: permissive license; active project; CLI/TUI; a real tool loop;
agent/subagent support; provider-agnostic and local-model friendly; a way to add
approvals/permissions; a clean integration seam (custom provider, extension, SDK
or RPC); Python preferred, and a TypeScript client acceptable only if it is a
separate package that keeps the core pure Python; every model turn can go through
the Outfall gateway.

| Base | License | Language | Fit | Risk |
|---|---|---|---|---|
| **Aider** | Apache-2.0 | Python | guide-first; architect/editor mode is exactly “frontier proposes, local implements”; repo map; git; lint/test; small | no native subagents; slower release cadence |
| **OpenHands SDK** | MIT | Python | native subagents, tools, sandbox, agent server; proven | a platform/SDK, not a small CLI fork; heavier integration; legacy CLI |
| **OpenCode** | MIT | TypeScript | native agents/subagents; most active; best terminal UX | second language and toolchain; large codebase; separate repo |
| **Pi** | MIT | TypeScript | minimal core; custom providers; extension hooks; RPC and SDK; `pi-subagents`; MCP; active | no built-in subagents, permissions or plan mode; TypeScript; extensions run in-process |
| **Cline** | Apache-2.0 | TypeScript | subagents, plan/act, approvals, SDK | IDE-first; second language |
| **Goose** | Apache-2.0 | Rust | subagents/recipes, MCP, local models | Rust; different product shape |

**Recommendation: ship an Outfall package for Pi, not a fork.** Pi is the
smallest integration that still gives a real TUI, a custom-provider seam, an
extension system for the hybrid modes, and RPC/SDK control for the dashboard. The
release is “Pi + `@outfall/pi` + a launcher/profile” — our harness distribution,
with Pi upstream and our diff in a package.

**Fallback A — Python-only:** fork **Aider** (Apache-2.0, Python). Its
architect/editor split is the guide path already; no native subagents; the diff is
ours to maintain. Choose this if the pure-Python rule is non-negotiable.

**Fallback B — native tool-using subagent in phase 1:** use the **OpenHands SDK**
(Python, MIT, native subagents/tools). Heavier integration, but no custom
subagent loop.

**Not first:** OpenCode (best UX and most active, but a second language and a
large fork), Cline (IDE-first), Goose (Rust).

## Pi integration shape

Pi is deliberately minimal: no built-in subagents, permission popups or plan mode.
That is the seam, not the blocker. The Outfall package adds exactly the parts the
product needs:

- **Custom provider.** Register `outfall` with the gateway base URL and the model
  ids `router`, `local`, `guide`, `subagent`. Every model call goes through the
  gateway; the user never configures a direct remote provider in the Outfall
  profile.
- **Guide command/tool.** Ask the frontier *how* through the `guide` mode; the
  procedure returns to the Pi session and the local worker applies it. No task
  data crosses.
- **Subagent tool.** Spawn a child for a worker-authored brief through the
  `subagent` mode, plan-only in phase 1. Use `pi-subagents` (MIT, active) or a
  minimal child-session extension; restrict the child to the Outfall provider and
  no tools.
- **Tool-call gate.** `pi.on("tool_call")` adds the local approval policy and the
  pre-flight remote-crossing check. The authoritative remote gate stays in
  Outfall; the extension is the UX.
- **Ledger view.** A `/outfall` command reads the gateway's crossings, usage and
  status, so the receipt is in the harness, not a separate dashboard tab.
- **Distribution.** A Pi package (`pi install npm:@outfall/pi` or a pinned git
  ref) plus a launcher/profile that installs Pi, the package and the config. Pin
  the Pi version; the package is a client, not a fork.

**Trust boundary.** Pi extensions run in-process and can execute code; the
Outfall package is part of the trusted base. A user who adds a direct remote
provider or a third-party extension outside the Outfall profile can bypass the
gateway. The product must say that plainly, and the launcher should ship only the
Outfall provider.


## Contracts the Architect owns

- A **`subagent` mode** on the gateway: a frontier call with a worker-authored
  brief, **no worker-first**, gated and ledgered; plan-only in phase 1.
- A **`guide` mode** the harness can request (the existing ASK envelope), user- or
  worker-triggered.
- A **model contract** the harness can use: `router`, `local`, `guide`,
  `subagent` — or equivalent headers — with a clear error when a mode is not
  available.
- A **session-scoped crossing ledger** so a hybrid task's guide and subagent
  crossings share one task id and one receipt.
- A **pre-flight control** for guide and subagent calls: show the envelope or
  brief, let the user approve or deny, with an always-allow policy.
- Phase 2 only: a **tool-result policy** for a tool-using subagent; every result
  is a crossing and must be gated before it leaves.

## Scope

**In:** coding tasks; local worker with tools; guide mode; plan-only subagent;
one CLI; pre-flight control; crossing ledger; private mode; a clean install.

**Out:** tool-using subagent; multi-user; hosted; non-coding tasks; MCP; vision;
automatic escalation without a policy the user can see; a tuned worker as a
release dependency.

## Success metric

One real coding task completed with the local worker and at least one frontier
escalation (guide or subagent), where:

- the local worker handles the majority of the steps;
- the crossing ledger shows exactly what left, for which mode, and why;
- no conversation bytes appear in any crossing;
- private mode crosses nothing even when the worker fails.

## Release criterion

A clean install of the Outfall harness, pointed at a local worker and one
frontier provider, completes the task in under 15 minutes; the guide and
plan-only subagent paths both work; the ledger verifies; the user can deny a
crossing before it happens.

## What not to say

- “The frontier never sees your work.” The guide sees a goal; the subagent sees a
  brief. The claim is **the conversation never crosses**.
- “Fully autonomous.” Phase 1 is a supervised hybrid with a visible escalation.
- “Works with every harness.” The own harness is the reference; the gateway
  covers the listed wire surfaces.
- A tuned worker, an 80 % score, or a cost saving as a release claim.
- A “local” training promise. Training usually happens in a sandbox the user
  authorizes; the lifecycle boundary is a separate bet.
