---
type: tracker
description: What this project is, who it serves, and the constraints every decision derives from.
generated:
  by: human:founder
  at: 2026-11-30T00:00:00Z
---

# Product

Outfall — a local-first AI agent with a frontier boundary. Every claim below
comes from `README.md`, `AGENTS.md`, `docs/STATUS.md`, or
`python/pyproject.toml`; the verified baseline is dated 2026-12-16. Detail:
[STATUS](../STATUS.md), [WHAT-IS-OUTFALL](../WHAT-IS-OUTFALL.md),
[WORKER-MODES](../WORKER-MODES.md),
[HARNESS-INTEGRATION](../HARNESS-INTEGRATION.md).

## What is it

A local-first AI agent with a frontier boundary, in beta. A small **worker**
model answers every request first and only work it cannot do is escalated to a
frontier model. The harness that drives the router owns the agent loop and the
tool calls, so the router relays tools but executes none: model text is inert.

Escalation crosses a **deterministic privacy gate** — generalise machine context
→ redact credential-shaped values → rescan → block if still critical — and a
**prepared crossing record** with the exact payload is written before every
provider call. An unwritable record blocks the crossing. The worker authors
everything that crosses: it writes the brief, and the gate is the floor under
that authorship, not a replacement for it.

Two modes: **Guide** (the worker answers, the common case) and **Delegated**
(the worker emits `DELEGATE <brief>` and a redacted brief goes to a frontier
model). With `providers: []` delegation does not exist and dead ends return a
normal completion plus a `fallback` event, never a 500. Ships as a library, a
gateway for three wire surfaces (OpenAI Chat, OpenAI Responses, Anthropic
Messages), a CLI, and a bundled dashboard.

## Users

- Developers driving local coding-agent harnesses (Codex-style clients, pi, any
  OpenAI or Anthropic SDK) who want one control point in front of remote AI
  traffic.
- Privacy-sensitive and self-hosted users: the machine context stays local, and
  every crossing is auditable after the fact.
- Small teams that want frontier capability only for the work that needs it,
  with no remote provider spend for the rest of the work.

Not for: people who want the router to be the coding agent or to own the tool
loop; anyone who needs vision or file inputs (refused); anyone who wants an MCP
host today (planned, not built); anyone who wants a hosted multi-tenant service
(state is single-process files, one gateway).

## Stack

- **Pure Python**, `requires-python >= 3.12`. The whole product — gateway,
  router, CLI, and the bundled dashboard SPA — lives under `python/`. There is
  no second language.
- FastAPI + uvicorn for the gateway, pydantic at every boundary, asyncio
  throughout, httpx as the only HTTP client. Four runtime dependencies;
  `outfall train` needs an optional `train` extra.
- Tests: pytest (hermetic — no network, no daemon, no GitHub), ruff, and mypy
  `--strict`. Run with `uv` from `python/`: `uv run pytest`,
  `uv run ruff check src tests`, `uv run mypy src`.
- Worker engines (runner order): vLLM first, behind `local.provider: "openai"`
  (OpenAI-compatible chat, native tool calls; managed `vllm serve` runner in
  ADR-001), then llama.cpp behind `local.provider: "completions"` (a bare
  completion engine — Outfall renders and parses the protocol itself). Ollama
  behind `openai` remains `outfall init`'s zero-install compatibility host.
  `outfall init` sets up and proves the worker; the dashboard manages models.
- Dashboard: plain `index.html` / `app.js` / `styles.css` served as static
  assets. **No build step, no bundler, no Node toolchain in the product.**
- The marketing site is a separate Next.js repository (`outfall-site`) and is
  deliberately not in this tree.

## Constraints

- **One language.** Pure Python; no TypeScript, no bundler, no Node toolchain.
  The dashboard is plain JS edited in place.
- **The gate stays deterministic and on the path.** No model in the loop:
  generalise → redact → rescan → block, with the prepared crossing record before
  the provider call. `mode: "rewrite"` is accepted for compatibility and behaves
  as `"redact"`.
- **The worker authors everything that crosses.** The harness conversation is
  never what crosses; a tool turn sends the harness conversation nowhere.
  `model: "local"` disables even the borrowed plan on a tool turn.
- **Model text is inert.** No tool executor, no registry, no allow-list, no text
  protocol. The router relays tool definitions and `tool_calls` to and from the
  local worker; it never executes.
- **Single-process file state.** Quota, audit, request log, decision log, and
  crossings are single-process files — fine for one gateway, not a clustered
  deployment.
- **`nCtx` changes the worker.** Above 4096, llama.cpp swaps Phi's long-rope
  factors and tool calls come back as prose (15/15 at 4096 vs 0/20 at 8192), so
  the codespace runner defaults to 4096.
- **No tuned adapter yet.** The worker today is stock; the fine-tune is built
  and tested but the sixth training run has not produced a published adapter.

## Verified baseline (2026-12-16)

| Claim              | Value                                                                                                                                                                                                |
| ------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Test suite         | 1,136 passing, hermetic                                                                                                                                                                              |
| Lint / types       | ruff clean, mypy `--strict` clean, 91 source files                                                                                                                                                   |
| Cloud worker       | **87.5 %** `six_tool_call%` (n=32; full bar n=96) on Qwen4-35B-A3B-FP8, one H100 80 GB, vLLM `0.1.dev26393+gf247de72b`, 262,144 served context, 155.3 tok/s baseline; phi4-mini demo baseline 37.5 % |
| Privacy corpus     | **0/23 leaks**, **0/25 over-redactions** (both asserted at zero)                                                                                                                                     |
| Real delegated run | **90.56 %** of a 4,574-char task stayed local (432 chars crossed)                                                                                                                                    |

The kept fraction is a character ratio from one run, not a savings claim.

## Non-goals

- Executing tools or owning the agent loop — the harness owns both.
- Remote tool relay: an explicit remote tools target is a 400.
- Vision and file inputs; the worker is text-only.
- MCP / the agent-to-agent layer (planned M12, not started).
- A second language, or a Node toolchain for the dashboard.
- The marketing site in this repo — it is a separate repository.

## Changelog

- 2026-11-30 — workspace initialized.
- 2026-12-02 — filled from `README.md`, `AGENTS.md`, `docs/STATUS.md`, and
  `python/pyproject.toml`; no claim added beyond those sources.
