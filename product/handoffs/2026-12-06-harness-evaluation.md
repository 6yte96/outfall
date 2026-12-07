# Harness evaluation — mini-swe-agent, Pi, OpenCode

**Date:** 2026-12-06. **For:** the lead. **Method:** TinyFish/Exa search,
repo docs, and the GitHub API (license, stars, last push). **Scope:** the
phase-1 hybrid harness — local worker + tools, guide, plan-only subagent,
pre-flight control, session ledger.

## Verdict

**Pi package for phase 1. OpenCode is the full-harness alternative;
mini-swe-agent is a research loop and benchmark, not the product harness.**

- **Pi** is the smallest integration that keeps the hybrid logic in an Outfall
  package, leaves the core upstream, and exposes custom providers, extensions,
  RPC and an SDK.
- **OpenCode** is the strongest out-of-the-box harness: native subagents,
  native permissions, LSP, MCP, a server/SDK, and a very active project. It is
  also a much larger codebase to integrate and audit.
- **mini-swe-agent** is a ~100-line Python research agent: bash-only, no tool
  calling, no subagents or MCP, confirm-mode only, host execution by default.
  It is excellent as an agent-loop reference and a benchmark baseline. It is not
  a harness shell for a privacy/control product.

## What “OpenCode on top of Pi” is

Search shows **OpenCode Console now supports Pi as an external harness**; Pi can
use OpenCode’s pay-as-you-go and Go providers. That is a **model-access
integration**, not “OpenCode built on Pi.” They are separate MIT projects:
OpenCode is a full harness; Pi is a minimal harness with extensions.

For Outfall, the provider in that stack should be the **Outfall gateway**, not
OpenCode Console. So “OpenCode on top of Pi” is not a third harness option; the
choice is Pi vs OpenCode as the harness, and Outfall as the provider in either.

## The candidates

### mini-swe-agent — the research loop

- MIT, Python, ~10.3k stars, active (Nov 2026).
- ~100 lines of agent logic; **bash-only**, no tool-calling interface, linear
  history, any model via LiteLLM/OpenRouter; local, Docker/Podman, Singularity,
  bubblewrap and remote environments; CLI, Python bindings, trajectory browser.
- Scores **>74 % on SWE-bench Verified**; built by the SWE-bench/SWE-agent team.
- **Not a harness:** no subagents, no MCP, no plan mode, no permission system
  beyond a confirm prompt, no provider/extension seam beyond LiteLLM.
- Security report (safetycard.dev, 2026-10-05) scores the default CLI **4.0/10**:
  commands run on the host as the user with the full environment (including API
  keys), keys are plaintext in `.env`, trajectories are unredacted, and confirm
  mode can be disabled by config. Sandbox backends exist but are opt-in.
- **Use it as:** the baseline for the hybrid agent loop, the benchmark harness
  for “worker + frontier” comparison, and a reference for a minimal loop. Do not
  ship it as the product shell without the permission, secret and audit layers.

### Pi — the minimal extensible harness

- MIT, TypeScript, ~125.8k stars, active (Dec 2026).
- Minimal core: four tools (read/write/edit/bash), no built-in subagents,
  permission popups or plan mode; **extensions** add tools, commands, providers,
  event interception, permission gates, subagents, MCP and UI.
- **Custom providers** and models; **RPC** (JSONL over stdin/stdout), **SDK**
  (TypeScript), print/JSON modes; `pi-subagents` is a mature MIT package for
  child agents; MCP built in.
- Extensions run in-process with the same OS permissions, so the Outfall package
  is part of the trusted base. The launcher must ship only the Outfall provider.
- **Use it as:** the harness distribution — Pi + `@outfall/pi` + a
  launcher/profile. The package registers Outfall as the provider, adds the
  guide command, the plan-only subagent tool, the tool-call gate and the ledger
  view.

### OpenCode — the full harness

- MIT, TypeScript, ~231k stars, very active (Dec 2026).
- Native **agents and subagents** (Markdown agent files, child sessions), native
  **permissions** (`allow` / `deny` / `ask` per action/resource, including
  `subagent`), LSP, MCP, server/SDK, terminal/desktop/IDE surfaces.
- Larger codebase and configuration surface; more to integrate, audit and keep
  in sync. The open-source harness is separate from the commercial OpenCode
  Console.
- **Use it as:** the full-featured alternative if native subagents/permissions
  and a richer UX matter more than the smallest diff. A plugin/SDK integration
  with Outfall is possible; it is not a small package.

## Scorecard (phase-1 fit)

| Criterion | mini-swe-agent | Pi | OpenCode |
|---|---|---|---|
| License | MIT | MIT | MIT |
| Language | Python | TypeScript | TypeScript |
| Core size / auditability | ~100 lines | minimal | large |
| Tool loop | bash only | 4 tools + extensions | full |
| Subagents | none | extension / `pi-subagents` | native |
| Permissions | confirm only | extension | native allow/deny/ask |
| Custom provider | LiteLLM / OpenAI-compatible | custom provider | provider config |
| RPC / SDK | Python bindings, CLI | RPC + SDK | server + SDK |
| Local models | yes | yes | yes |
| Audit / ledger | trajectory, unredacted | extension | logs, not a crossing ledger |
| Security default | 4/10, host + plaintext keys | in-process extensions, gates added | native permissions |
| Phase-1 fit | **low as harness**, high as loop reference | **high** | **medium-high** |
| Best role | research baseline | Outfall harness distribution | full-harness alternative |

## Why Pi wins for phase 1

1. **The hybrid logic is a package, not a fork.** The guide command, the
   plan-only subagent, the provider mapping, the tool-call gate and the ledger
   view all fit Pi’s extension API. Upstream stays Pi.
2. **The provider seam is clean.** Pi registers a custom provider; every model
   call can go to the Outfall gateway. The gateway stays the boundary.
3. **The control surface exists.** RPC and SDK let the Outfall dashboard start
   sessions, stream events and surface approvals without a second UI stack.
4. **The core is small enough to audit.** For a privacy product, the harness
   surface matters. Pi’s minimal core is easier to reason about than a large
   full-featured harness.
5. **The gaps are our features.** No built-in subagents/permissions/plan mode is
   exactly the layer Outfall owns; `pi-subagents` covers the child-agent part.

## When OpenCode wins

- If native subagents and native permissions are worth more than the smallest
  diff, and the team is willing to integrate with a large TypeScript codebase.
- If the product wants a full terminal/desktop/IDE harness out of the box rather
  than a minimal TUI plus our package.
- If the team prefers configuration/plugins over a custom package and does not
  need to fork.

## When mini-swe-agent wins

- As the **benchmark baseline**: run the same model/task through mini and through
  the Outfall hybrid, and compare resolved tasks, tokens and crossings.
- As a **reference loop** for a future Outfall-owned minimal agent, if the team
  decides to build the harness shell itself. It is not the shell today.

## Next proof

1. Build `@outfall/pi` as a prototype: custom provider (`router`, `local`,
   `guide`, `subagent`), one guide command, one plan-only subagent tool.
2. Point the main agent at `outfall/router`; run one coding task through the
   ledger on a clean machine.
3. Compare the same task on mini-swe-agent as the baseline; record solved,
   tokens, and what crossed.
4. Only if Pi’s extension API or UX blocks the hybrid, evaluate an OpenCode
   plugin/SDK integration.

## Sources

- mini-swe-agent: <https://github.com/SWE-agent/mini-swe-agent>,
  <https://mini-swe-agent.com/latest/>,
  <https://safetycard.dev/reports/mini-swe-agent.md>
- Pi: <https://pi.dev>, <https://github.com/earendil-works/pi>,
  <https://pi.dev/docs/latest/how-pi-works>,
  <https://pi.dev/docs/latest/extensions>,
  <https://pi.dev/packages/pi-subagents>
- OpenCode: <https://opencode.ai/docs/agents/>,
  <https://opencode.ai/docs/permissions/>,
  <https://opencode.ai/v2/docs/console/harnesses/pi>
- GitHub API: license, stars and last push for all three repos, 2026-12-06.
