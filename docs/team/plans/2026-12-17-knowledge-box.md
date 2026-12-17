---
type: plan
stage: approved
created: 2026-12-17
description: Task graph for the Outfall-owned general Knowledge Box and learning wheel — 0.4.0 Quick learning without GPU, 0.5.0 eval-gated adapters; no Songe dependency.
tags:
- 0.4.0
- 0.5.0
- knowledge-box
- learning-wheel
- memory
- skills
- adapters
generated:
  by: agent:architect
  at: 2026-12-17T00:00:00Z
---

# Plan — Knowledge Box + own learning wheel (0.4.0 / 0.5.0)

**Decision:**
[ADR-003](../architecture/ADR-003-learning-wheel-knowledge-box.md).
**Direction:** founder, 2026-12-17: own learning wheel instead of Songe; build a
better, general Knowledge Box and learning methods; Songe is limited to
developers/coding. **No Songe dependency or code.** This plan is not part of the
0.3.1 release (tagged; PyPI publish pending trusted-publisher fix).

## Scope boundaries

- In: local Knowledge Box (Facts / Procedures / Episodes / Packs / derived
  Adapters), outcome-linked capture and curation, local retrieval,
  domain-general eval, optional eval-gated adapters.
- Out: integrating Songe, cloning Hermes’ agent runtime, LM Studio/MLX runner
  matrix, cloud memory/telemetry, self-editing protected policies, coding-only
  evaluation, MCP/multi-user/hosted.

## Backend half (`python/src/outfall/`, `python/tools/`)

| ID          | Task                                                                                                                                                                                                                                                                                                                                                                                 | Planned files / surfaces                                                                       | Depends         | Exit                                                                                                                                       |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------- | --------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| **BE-KB1**  | Knowledge Box schema + local store: Facts/Profile, Procedures/Skills, Episodes, Packs; provenance, version, scope, sensitivity, expiry, review status; Markdown/JSONL source + rebuildable SQLite/FTS5 index; export/import packs; local dir default (planned `~/.outfall/knowledge/`)                                                                                               | new `core/knowledge_box.py` (+ storage/index), `contracts/` models, `core/secure_io.py`; tests | —               | Hermetic CRUD/migration/export/import tests; corrupt/missing index rebuilds from source; no network                                        |
| **BE-KB2**  | Capture + deterministic filter: candidate lessons from decision records, outcomes, tool results, guide/consult results, handbacks and explicit corrections; outcome-linked/deduped/secret-scanned/signal floor; quarantine; never from private or `model: local` turns or raw crossing payloads by default; no raw transcript training                                               | `core/decisions.py`, `core/request_log.py`, router hooks, new filter; tests                    | BE-KB1          | Synthetic multi-domain corpus: private/local/secrets never captured; candidate rows carry provenance; bounded memory; tests pin predicates |
| **BE-KB3**  | Promotion + retrieval + context snapshot: progressive-disclosure manifest → bounded slice per turn; frozen snapshot semantics with explicit refresh at turn boundary; FTS + optional local embedding later; citations/provenance; contradiction/expiry flags; integrate with `outfall_consult`/guide knowledge recall (existing `KnowledgeStore`) without widening the prompt budget | context pack, router, new `core/knowledge_box.py`; tests                                       | BE-KB1/2        | Provenance in context; no raw transcripts; token budget/compaction tests; stale snapshot vs live write tests; no private leakage           |
| **BE-KB4a** | Quick learning (L1) + routing priors (L2): promote winning guide/delegate lessons into local knowledge notes/preferences/procedure diffs; inspectable versions; no GPU/weights; extract routing priors from outcomes only after offline evaluation                                                                                                                                   | core knowledge/box, evaluation helpers; tests                                                  | BE-KB2/3        | Quick Dream works on hermetic fixture; promoted notes serve locally; zero provider calls; rollback/forget                                  |
| **BE-KB4b** | Deep learning (L3): candidate practice scenes from promoted lessons; LoRA through `core/worker_train.py`/`outfall train`; held-out own moments + fixed `score_worker`/privacy suite; atomic adapter promote/rollback; adapter serving via vLLM and llama.cpp runner config                                                                                                           | `core/worker_train.py`, `core/runners/vllm.py`, `llamacpp.py`, eval tools; tests/mocks         | BE-KB4a, KB-6   | Fake-runtime tests: only if better + no regression; atomic pointer/rollback; no user tools executed; GPU training opt-in                   |
| **BE-KB5**  | Control plane + CLI: `outfall knowledge list/search/show/add/import/export/promote/reject/forget/diff/rollback` (final names in contract); `/api/knowledge/*` auth-gated, read-only 403, danger actions confirm; pack manifest/import of SKILL.md as untrusted reference                                                                                                             | `gateway/api.py`, new `gateway/knowledge_api.py`, `cli/knowledge.py`; tests                    | BE-KB1/3        | CLI/API agree on counts/entries; auth/read-only/danger tests; import/export round-trip                                                     |
| **BE-KB6**  | Domain-general evaluation lane: own-moment + synthetic knowledge-worker corpus across research/ops/support/finance/writing; fact recall/precision, procedure reuse, correction rate, escalation precision, brief quality, time/tokens saved; keep existing `six_tool_call%` + privacy corpus gates                                                                                   | new eval harness/tools, extended `score_worker`/eval docs; tests                               | BE-KB1, BE-KB4a | Hermetic fake-provider tests; baseline recorded; fixed metrics with n/denominators; no coding-only config                                  |
| **BE-KB7**  | Optional L4 frontier distillation (later): reference/judge calls only through Outfall gate + prepared crossing ledger; budget; off by default; no raw private; never runs tools                                                                                                                                                                                                      | provider/router/box hooks; security tests                                                      | BE-KB4b, gates  | Disabled by default; enabled call is gated+recorded; budget stops; private/local excluded; threat-model update approved                    |

## Frontend half (dashboard static SPA, no build step)

| ID         | Task                                                                                                                                                                                                                             | Planned files                                     | Depends    | Exit                                                                                                                 |
| ---------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- | ---------- | -------------------------------------------------------------------------------------------------------------------- |
| **FE-KB1** | Knowledge Box view: Inbox/Quarantine, Facts, Procedures, Episodes, Packs, Adapters; search/filter; provenance + sensitivity; review promote/reject; diff/rollback/forget with confirmation; empty/loading/error/read-only states | `gateway/site/index.html`, `app.js`, `styles.css` | BE-KB1/3/5 | No build step; every control hits an API that honours auth/read-only; keyboard/accessible states; matches API counts |
| **FE-KB2** | Configuration/onboarding surfaces for Knowledge Box paths/retention/embeddings opt-in and learning toggles; docs links                                                                                                           | same SPA; docs                                    | FE-KB1     | Defaults are local/off for cloud; changing path shows clear status; no secrets echoed                                |

## QA / docs / gates

| ID          | Task                                                                                                                                                                                                                  | Depends            | Exit                                                                                             |
| ----------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------ | ------------------------------------------------------------------------------------------------ |
| **QA-KB1**  | Hermetic corpus: privacy/secret tests (private/local/secrets never lessons), provenance, quarantine/promotion, export/import, rollback, retrieval budget, corrupt-index rebuild, CLI/API agreement, static SPA states | BE-KB1–5, FE-KB1/2 | Full suite + ruff + mypy clean; no P0/P1; test-plan/threat-model updated                         |
| **QA-KB2**  | Domain-general quality baseline + adapter promotion tests (fake runtime); verify held-out + scorecard gates and rollback; independently reproduce on hermetic fixtures                                                | BE-KB4b/6          | Verdict with n/denominators; no unsupported accuracy/savings claims; existing 1,131+ suite green |
| **DOC-KB1** | Product/docs: README, `docs/ARCHITECTURE-LENS.md` (P5 status), threat model, contracts, `docs/STATUS.md`, operator runbook; remove Songe from critical path; state gates                                              | BE-KB, QA-KB       | State/contracts checked; docs_test green; no Songe dependency claim                              |

## Milestones

| Release                           | Ships                                                                                                                      | Explicitly not yet                                                                           |
| --------------------------------- | -------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| **0.4.0 — Knowledge Box + Quick** | BE-KB1, BE-KB2, BE-KB3, BE-KB4a, BE-KB5, BE-KB6 (scaffold + baseline), FE-KB1/2, QA-KB1, DOC-KB1                           | GPU training, LoRA promotion, optional frontier distillation (L4), multi-user/shared packs   |
| **0.5.0 — Deep wheel**            | BE-KB4b adapter training/check/rollback/serving, completed BE-KB6 domain eval, QA-KB2                                      | active RL/practice, L4 frontier distillation if not separately approved, multi-tenant hosted |
| **Later**                         | L4 optional frontier distillation (gated/budgeted), isolated-sandbox practice/RL, shared knowledge packs/enterprise review | MCP, hosted multi-user, cloud memory                                                         |

## Kill criteria / guardrails

- No released knowledge-box claim before a fixed, hermetic domain-general eval
  with counts and a privacy/secret audit; no “better than Songe/Hermes” claim
  without independent side-by-side evidence.
- Any adapter is used only if it beats the base on held-out own moments **and**
  does not regress `six_tool_call%`, `tool_result%`, `no_tool_needed%`,
  `tool_absent%` and privacy tests; one-step rollback always available.
- No private/`model: local` data, raw crossing payloads or secrets in lessons by
  default; no user tool execution during training; no cloud training by default.
- If the lessons predicate cannot be made deterministic and reviewable, stop at
  manual curation; do not lower the privacy boundary to make the wheel look
  full.
