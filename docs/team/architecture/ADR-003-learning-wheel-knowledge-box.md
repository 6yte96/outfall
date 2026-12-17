---
type: decision
status: accepted
created: 2026-12-17
description: Outfall owns its learning wheel and a general-purpose Knowledge Box — no Songe dependency; learn from Hermes' layered memory/skills/session search, but keep provenance, review, eval gates, rollback and the privacy boundary.
tags:
- learning
- knowledge-box
- memory
- skills
- learning-wheel
- hermes
- songe
- 0.4.0
- 0.5.0
generated:
  by: agent:architect
  at: 2026-12-17T00:00:00Z
---

# ADR-003 — Outfall-owned learning wheel + general Knowledge Box

## Context

Songe's roadmap points at the same thesis as Outfall — local models working
alongside a frontier agent and learning from that collaboration. It is an
adjacent competitor with high overlap: Apache-2.0, Python, local-first, the same
`pi`/`opencode` harnesses and local model servers. Its product is a **learning
proxy** (lessons, Quick/Deep Dream, LoRA adapters, held-out check, rollback) for
coding-agent traffic. It is strong on the learning loop, but it is **limited to
developers and coding**: its lesson signals are coding conversations/tool errors
and its output is a model adapter. It has no general knowledge-work model, no
deterministic frontier boundary, no prepared crossing receipt, and it wants the
same front-door position Outfall occupies.

Hermes is the other reference point, but it is an **agent runtime**, not a
boundary or knowledge box. Its memory stack is layered: small curated
`MEMORY.md` / `USER.md` durable facts (loaded as a frozen system-prompt snapshot
at session start), `~/.hermes/skills/<...>/SKILL.md` procedural skills with
progressive disclosure, and SQLite session storage with FTS5 search. Its
learning loop is observe → distill → reuse → refine: episodes are observed,
after repeated tasks a skill is distilled, reused, and refined from feedback.
Memory writes can require approval (`/memory pending`); skills can be proposed
or self-edited; external memory providers are optional and can receive turns; it
also has a research "LLM Wiki" markdown skill and an open RAG/knowledgebase
proposal (#844). Important: the docs checked do not ship one first-class feature
named "Knowledge Box" — the knowledge layer is that memory + skills + session
search + wiki/RAG stack. We use "Knowledge Box" as Outfall's product concept for
a better, first-class store.

Outfall already has assets for a different wheel: decision records
(`core/decisions.py`), request/usage log, prepared crossing ledger, handback,
guide knowledge notes (`core/knowledge.py`), an eval harness (`score_worker.py`,
`escalation_eval.py`, `rewrite_dataset/evaluate.py`) and a training pipeline
(`core/worker_train.py`). What is missing is the general knowledge store, lesson
promotion, own-moment evaluation and adapter promotion/rollback.

## Decision

1. **Own the learning wheel.** No Songe integration, code dependency or shared
   front door. Songe is treated as a competitor; monitor its roadmap, but
   Outfall's learning path must not depend on it.

2. **Build a first-class, general-purpose Knowledge Box** — not a coding-only
   loop and not merely a LoRA trainer. It stores four human-inspectable layers
   plus a derived adapter cache:

   | Layer                     | Contents                                                                                                                                         | Default use                                         |
   | ------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------------------------------- |
   | **Facts / Profile**       | Stable declarative facts, preferences, policies, entities, constraints; each with scope, provenance, confidence, sensitivity, expiry and version | Small, curated; bounded context slice               |
   | **Procedures / Skills**   | Reusable how-to workflows with trigger, steps, pitfalls and verification (SKILL.md-compatible shape; import/export optional)                     | Progressive disclosure; only when matched           |
   | **Episodes / Experience** | Local searchable history with outcomes, tool errors, corrections, escalation/handback results and crossing references                            | On-demand recall only; not dumped into every prompt |
   | **Packs / Documents**     | Approved source documents and git/filesystem-backed knowledge packs with manifests, provenance, hashes and re-index rules                        | Cited retrieval; source remains owner of truth      |
   | **Adapters (derived)**    | Optional LoRA weights/prompts distilled from promoted lessons                                                                                    | Rebuildable cache, never the only copy              |

   The box lives locally under an Outfall-owned directory (planned
   `~/.outfall/knowledge/`), with Markdown/JSONL source files plus a rebuildable
   SQLite index (FTS5 first, optional local embeddings later). It is portable:
   export/import packs, inspect, diff, forget and roll back.

3. **The learning loop is outcome-linked and gated, not a transcript dump:**
   `capture → deterministic filter → quarantine → review/promote → retrieve/use → evaluate → refine or retire/rollback`.

   - Capture from Outfall records: decisions, outcomes, tool results, guide/
     consult results, delegation handbacks and explicit user corrections.
   - Filter deterministically: outcome-linked, deduped, secret/PII-scrubbed,
     signal floor; private/`model: local` turns and raw crossing payloads do not
     become lessons by default; no raw conversation is trained by default.
   - Quarantine until promoted; every entry carries provenance (turn/task/
     crossing ids), author, version, scope, sensitivity, review state and
     expiry.
   - The agent may **propose** changes; it does not silently rewrite protected
     policies or skills. Promotions are reviewable (or explicitly policy-gated),
     with version history and one-step rollback.

4. **Learning methods are a ladder, fastest first:**

   | Level          | Method                                                                                                                                                                                             | Cost                  | Output                                                   |
   | -------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------- | -------------------------------------------------------- |
   | **L0**         | Retrieval: Facts, Procedures, Packs on demand with progressive disclosure                                                                                                                          | no GPU                | Grounded context slice with citations                    |
   | **L1 (Quick)** | Capture lessons; promote local knowledge notes, preferences and procedure diffs; reuse via guide/consult recall                                                                                    | no GPU                | Reusable notes and skills; no weights changed            |
   | **L2**         | Tune routing priors/decision policy from outcomes (when to answer/ask/delegate, brief quality, tool choice)                                                                                        | no GPU                | Evaluated policy priors; never overrides a user boundary |
   | **L3 (Deep)**  | Practice scenes from promoted lessons → LoRA via `outfall train`/`worker_train`; held-out own-moment check + fixed scorecard + no-regression; atomic promote or rollback; serve via vLLM/llama.cpp | GPU, opt-in           | Adapter version, only if it wins and is healthy          |
   | **L4**         | Optional frontier-assisted distillation (reference answers/judging) through Outfall's gate/ledger with a budget, off by default                                                                    | provider cost, opt-in | Training signal only; never raw private context          |

5. **Domain-general evaluation, not coding-only.** Add a knowledge-worker eval
   lane alongside `score_worker.py`: fact recall/precision, procedure reuse,
   correction rate, “when to answer vs ask vs delegate” precision, brief
   quality, time/tokens saved, and portability across research, operations,
   support, finance and writing — not only code/tool calls. A candidate only
   ships when it wins on held-out own moments **and** does not regress the
   existing worker/scorecard/privacy-gate suites.

6. **Keep the privacy boundary unchanged.** The deterministic gate stays on the
   path for every outbound call; the crossing ledger stays separate from the
   Knowledge Box. Private/`model: local` turns are excluded from learning by
   default. No accounts, telemetry or cloud sync; optional introduced
   cloud/teacher use must pass the gate and be explicit. Secrets never enter the
   box.

7. **Product surfaces (planned, not implemented in 0.3.1):**

   - CLI:
     `outfall knowledge list|search|show|add|import|export|promote|reject|forget|diff|rollback`
     (names finalised in the contract).
   - Dashboard: a Knowledge Box view with Inbox/Quarantine, Facts, Procedures,
     Episodes, Packs and Adapters; provenance, sensitivity, diffs, promotion and
     rollback; static SPA, no build step.
   - Control plane: `/api/knowledge/*` (auth-gated; read-only gateway 403 on
     writes) and local retrieval hooks inside the router’s context pack.
   - Interop: export/import knowledge packs; consider import of
     `agentskills.io`/Hermes `SKILL.md` procedures as untrusted reference
     material, never as executable instructions.

## Rejected options

| Option                                             | Why not                                                                                                                                                                                                                      |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Integrate Songe as the learner**                 | Front-door conflict, competitor roadmap, coding-only learning model, no privacy boundary/receipt; dependency on an alpha product for a core layer.                                                                           |
| **Clone Hermes memory wholesale**                  | Agent-runtime owned, prompt-snapshot memory, self-editable skills and no eval/rollback gate; would make Outfall an agent runtime rather than a boundary. Borrow the layered/curation/progressive-disclosure principles only. |
| **LoRA-only learning wheel**                       | Slow, GPU-bound, model-specific; misses instant portable knowledge, procedures, documents and non-coding work. Adapters are a derived layer.                                                                                 |
| **Transcript dump / full RAG-only**                | Costs tokens, leaks private context, confuses stale chat with durable knowledge; use curated Facts/Procedures and cited Packs with episode search on demand.                                                                 |
| **Auto self-modification of skills/policies**      | Unsafe and unauditable; agent proposes, review promotes, protected entries read-only, rollback always available.                                                                                                             |
| **Cloud memory or shared knowledge service first** | Contradicts local-first/private defaults; multi-user/pack sharing is later only with explicit policy.                                                                                                                        |
| **Coding-only eval**                               | Songe's blind spot; Outfall's product targets knowledge workers and enterprises across domains.                                                                                                                              |

## Consequences

- **0.4.0 (Knowledge Box + Quick learning, no GPU required):** schema/storage,
  capture/filter/quarantine/promotion, Markdown/JSONL + SQLite/FTS5, bounded
  context snapshots, CLI/dashboard review/export/import, domain-general eval
  scaffolding; no adapter training yet.
- **0.5.0 (Deep learning):** own-moment/practice scenes, LoRA training through
  existing `outfall train`/`worker_train`, held-out + fixed-scorecard gates,
  atomic adapter promote/rollback and vLLM/llama.cpp serving; optional L4
  frontier distillation stays off by default and passes the gate/ledger.
- **Later:** active practice/RL in isolated sandbox, shared knowledge packs/
  enterprise review, and optional frontier distillation. MCP and multi-user/
  hosted remain separate decisions.
- **0.3.1 unaffected:** the current release is already tagged; PyPI publish is
  blocked only by the trusted-publisher 403, not by this direction.
- Outfall’s moat becomes **boundary + hybrid + general Knowledge Box/learning
  wheel**; Songe owns only the coding-specialized flywheel if it stays focused,
  and must add frontier routing/gating to become a direct competitor.

## Status

Accepted 2026-12-17 on the founder's direction ("own learning wheel instead of
Songe completely"; better general Knowledge Box and learning methods; Songe is
limited to devs/coding). Implementation is a 0.4.0/0.5.0 plan
([`../plans/2026-12-17-knowledge-box.md`](../plans/2026-12-17-knowledge-box.md));
no product code in this decision.
