---
type: plan
stage: approved
created: 2026-12-17
description: Task graph for making the base URL the primary surface and broadening harness support through protocol conformance — 0.4.0 slice A, ahead of the Knowledge Box.
tags:
- 0.4.0
- base-url
- harness
- conformance
- integration
- pi
generated:
  by: agent:architect
  at: 2026-12-17T00:00:00Z
---

# Plan — Base URL first + harness conformance (0.4.0 slice A)

**Decision:**
[ADR-004](../architecture/ADR-004-base-url-first-harness-conformance.md).
**Founder direction 2026-12-17:** push base URL + more harnesses now; do not
limit users to Pi. **Knowledge Box**
([ADR-003](../architecture/ADR-003-learning-wheel-knowledge-box.md),
[plan](2026-12-17-knowledge-box.md)) is 0.4.0 slice B; no Songe dependency.
**0.3.1:** tagged; PyPI publish pending founder trusted-publisher fix; not
touched by this plan.

## Goal

A user with **any** OpenAI- or Anthropic-compatible harness can connect with
only a base URL, key and model id. Pi is one optional reference client. Harness
claims are backed by wire tests and, where labelled Certified, a recorded live
run.

## Backend half (`python/src/outfall/`)

| ID        | Task                                                                                                                                                                                                                                                                                                                                                   | Planned files / surfaces                                                                   | Depends | Exit                                                                                                                      |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------ | ------- | ------------------------------------------------------------------------------------------------------------------------- |
| **BE-H1** | Base-URL onboarding output: `outfall` / `outfall serve` startup prints base URLs (`/v1` OpenAI, root Anthropic), auth header scope, model ids and copy-paste blocks for OpenAI Chat, OpenAI Responses, Anthropic and curl/SDK; no Pi mention as required                                                                                               | `cli/serve.py`, `cli/__init__.py`, `cli/up.py` (if needed), tests                          | —       | Startup/`--help`/serve output tested; no secret echoed; snippets copy-paste correct; Pi optional only                     |
| **BE-H2** | Generic connect/info surface: `outfall url` or `outfall connect --list` / env snippet output (final name in contract) for base URL, `OPENAI_BASE_URL`, `ANTHROPIC_BASE_URL`, Responses config; existing `connect pi` remains optional with backup/0600                                                                                                 | `cli/connect.py` (or new CLI), tests                                                       | BE-H1   | Output matches actual gateway URL/auth; no writer required for generic harnesses; Pi helper preserved                     |
| **BE-H3** | Harness conformance fixtures: add hermetic wire fixtures for OpenAI Chat/Responses and Anthropic SDK shapes, Pi, OpenCode, Hermes Agent, Claude Code, Codex CLI, Cline/Roo, Continue, Goose, Aider/OpenHands (turn shapes, system/developer prompts, streaming, tool calls/results, errors); fix real protocol gaps; unsupported fields stay named 400 | `gateway/openai.py`, `responses.py`, `anthropic.py`, `contracts/tool_calls.py`, tests      | —       | Every fixture either passes or documents the exact 400 gap; no harness names in `core/router.py`; capabilities updated    |
| **BE-H4** | Capability + harness matrix contract: `/v1/capabilities` lists surfaces, model ids, supported/no-op fields and gaps; docs matrix rows labelled **Certified / Recipe / Gap** with date/version/evidence; no untested harness shown as tested                                                                                                            | `gateway/gateway.py`, `docs/HARNESS-ARCHITECTURE.md`, `docs/HARNESS-INTEGRATION.md`, tests | BE-H3   | Matrix matches tests + live records; site/README copy can only cite Certified rows                                        |
| **BE-H5** | Optional config writers for non-Pi harnesses only where a file merge is unavoidable; merge/backup/owner-only semantics shared with `connect pi`; no harness-specific runtime branches                                                                                                                                                                  | `cli/connect.py` or module; tests                                                          | BE-H2   | At least one non-Pi writer only if proven necessary; backup/0600 tests; no dependency on Pi; no secrets echoed            |
| **BE-H6** | Live certification harness/protocol: record harness name, version, surface, recipe command, date, runtime/token; store sanitized evidence; CI stays hermetic                                                                                                                                                                                           | docs + evidence files; optional script                                                     | BE-H3/4 | At least OpenAI/Anthropic SDK + one non-Pi harness (e.g. OpenCode or Hermes if available) certified; gaps listed honestly |

## Frontend half (dashboard static SPA, no build step)

| ID        | Task                                                                                                                                                                                                                    | Planned files                                                 | Depends | Exit                                                                                                                                   |
| --------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------- | ------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| **FE-H1** | “Connect a harness” panel in dashboard: base URL, token/scopes, model ids; tabs for OpenAI Chat, OpenAI Responses, Anthropic, curl/SDK; link to harness matrix; copy-to-clipboard; empty/loading/error/read-only states | `gateway/site/index.html`, `app.js`, `styles.css`             | BE-H1/4 | Static assets only; no build step; no token printed in logs; read-only gateway shows no write controls; matches actual base URL/status |
| **FE-H2** | Docs/site-facing onboarding copy: README quickstart leads base URL + env/SDK; Pi demoted to reference harness; harness matrix states Certified vs Recipe; remove Pi-only wording                                        | `README.md`, docs pages (separate site repo is founder-owned) | BE-H4   | docs_test green; no untested harness claim; Pi remains documented as optional reference                                                |

## QA / docs / gates

| ID         | Task                                                                                                                                                                                                                                                         | Depends  | Exit                                                                                                       |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------- | ---------------------------------------------------------------------------------------------------------- |
| **QA-H1**  | Hermetic conformance audit: all surface tests, new fixtures, strict 400 behavior, tool relay/local-only/private/guide invariants, capability document matches; review matrix labels                                                                          | BE-H1–5  | Full suite + ruff + mypy clean; no P0/P1; no untested harness labelled Certified                           |
| **QA-H2**  | Live harness acceptance (where tools are available/installable): attach an OpenAI-compatible and an Anthropic-compatible client/harness by base URL only; verify a real local answer and tool turn if supported; record commands/versions/status in evidence | BE-H6    | At least two independent non-Pi surfaces/clients pass with no repo modification; failures recorded as gaps |
| **DOC-H1** | Update README, `docs/STATUS.md`, `docs/HARNESS-*`, `docs/team/contracts.md`/architecture/state; mark Pi optional; update 0.4.0 priority (base URL slice A, Knowledge Box slice B)                                                                            | BE/QA/FE | `verify-state`, `check-contract`, `docs_test` green; no Pi-only claims                                     |

## Priority and release map

| Release/slice           | Contents                                                                                           |
| ----------------------- | -------------------------------------------------------------------------------------------------- |
| **0.4.0 slice A (now)** | BE-H1..H6, FE-H1..H2, QA-H1/H2, DOC-H1 — base URL onboarding + honest harness conformance/recipes  |
| **0.4.0 slice B**       | Knowledge Box + Quick learning ([plan](2026-12-17-knowledge-box.md)) — no GPU; no Songe dependency |
| **0.5.0**               | Eval-gated adapters + deeper Knowledge Box learning; more Certified harness rows as demand proves  |

## Guardrails

- Do not fork/vendor a harness; no harness names in `core/router.py`; only
  protocol adapters for genuine wire formats.
- Do not claim “works with X” until X is Certified (wire fixture + recipe +
  recorded live run); Recipe rows say “compatible on paper/recipe only”.
- Do not silently accept an unsupported field; keep the 400 naming the field and
  keep `/v1/capabilities` authoritative.
- Do not make Pi a requirement for any path; `connect pi` is a convenience.
- Auth/private/local-only/tool-turn invariants stay unchanged; no secrets in
  snippets/logs/evidence.
- No Knowledge Box or Songe work blocks this slice; no feature code in this
  architecture decision.
