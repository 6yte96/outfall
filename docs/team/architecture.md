---
type: hub
description: Architecture decisions with context, rejected alternatives, and consequences.
generated:
  by: human:founder
  at: 2026-11-30T00:00:00Z
---

# Architecture

One decision per document under `architecture/`. Never delete a superseded
decision; mark it `status: superseded` and link the replacement.

## Accepted

- [ADR-004 — Base URL first; harness support is protocol
  conformance](architecture/ADR-004-base-url-first-harness-conformance.md) —
  base URL is the product surface; Pi optional; Certified/Recipe/Gap matrix
- [ADR-003 — Outfall-owned learning wheel + general Knowledge
  Box](architecture/ADR-003-learning-wheel-knowledge-box.md) — no Songe
  dependency; general facts/procedures/episodes/packs + eval-gated adapters
- [ADR-002 — the 0.3.1 measured worker: Qwen4-35B-A3B on
  vLLM](architecture/ADR-002-qwen4-worker.md)

## Proposed

- [ADR-005 — Prompt composition: one contract, configurable role, caller
  context](architecture/ADR-005-prompt-authority.md) — prevent harness/Outfall
  system-prompt collisions; configurable `systemPrompt` role + harness
  instructions `excerpt`/`ignore`; pending founder choices and QA

## Superseded

- [ADR-001 — the 0.3.0 worker: Qwen3-Coder-30B-A3B on
  vLLM](architecture/ADR-001-hybrid-worker.md) — model/parser pin superseded by
  ADR-002; trust-boundary rationale retained.
