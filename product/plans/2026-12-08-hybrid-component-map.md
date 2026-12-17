# Hybrid component map — own the assembly, rent the parts

**Date:** 2026-12-08. **For:** the lead and the Architect. **Status:** current
frame; G0/prototype stalled on the Songe integration decision.

> **Superseded for the learner 2026-12-17:** founder direction and
> [ADR-003](../../docs/team/architecture/ADR-003-learning-wheel-knowledge-box.md)
> — Outfall owns a **general Knowledge Box + learning wheel**; no Songe
> dependency. This map is retained as the 0.3.0 component record.

## The bet

**The hybrid mode is the product:** a local worker with memory and tools handles
the work; the frontier is a capability the agent invokes (`consult` / `delegate`);
the user controls what leaves; one base URL reaches every harness.

The components are the supply chain, not the product.

## The supply chain

| Layer | Component | License / maturity | Relationship |
|---|---|---|---|
| **Reference harness** | Pi | MIT, mature | integrate; the reference client |
| **External harnesses** | OpenCode, Cline, Freehand | MIT/Apache; Freehand alpha | G3 acceptance; not the reference |
| **Learner** | Songe | Apache-2.0, Python, alpha | integrate behind Outfall; do not build |
| **Portable runner** | mistral.rs | MIT, active | integrate |
| **Target runner** | vLLM | Apache-2.0 | integrate; SGLang watch |
| **Worker model** | Qwen3-Coder-30B-A3B / Qwen3.8-27B | Apache-2.0 | use; bake-off decides |
| **Context standards** | AGENTS.md, Agent Skills, Agent Plugins, MCP | open | adopt/extend; Outfall export for memory/rules/receipts |
| **Frontier provider** | one provider; Logits optional | hosted | integrate behind the gate; Logits zero-retention optional |
| **Hosted training** | Logits | hosted | optional phase 2/3; not phase 1 |
| **Base URL / hybrid** | **Outfall** | MIT | **own** |
| **Gate / ledger / receipt** | **Outfall** | MIT | **own** |
| **Agent runtime / constitution** | **Outfall** | MIT | **own** |

## Own / integrate / watch / do not build

**Own — the moat:**

- the universal base URL;
- the hybrid orchestration: when local, when consult, when delegate;
- the deterministic gate, the crossing ledger, the provenance receipt;
- the constitution / approval / private mode;
- the Pi reference package and the agent runtime;
- the memory/personalization **policy** (what is learned, what is shared);
- the **portable context export** (memory, rules, receipts, skills), 0.4.0;
- the security/platform-owner GTM.

**Integrate — the parts:**

- Pi (reference harness);
- Songe (learning engine);
- mistral.rs (portable runner);
- vLLM (target runner);
- Qwen (worker model);
- AGENTS.md / Agent Skills / Agent Plugins / MCP (context standards);
- one frontier provider; Logits optionally.

**Watch:**

- Freehand (external harness, no control layer);
- OpenCode/Cline (external harnesses);
- SGLang (vLLM alternative);
- mini-swe-agent (benchmark baseline);
- Logits (provider / training partner / competitor);
- the Interoperable Context working group (OpenAI/Microsoft/Nvidia/Notion);
  it leaves memories and personalization out.

**Do not build:**

- a training engine, lessons store, check or adapter manager — Songe has it;
- a model factory — Logits has it;
- a foundation model — Qwen has it;
- a harness from scratch — Pi has it;
- a runner from scratch — vLLM/mistral.rs have it;
- another generic router/gateway/policy layer.

## Roadmap order (lead, 2026-12-12)

1. **0.3.0 — hybrid:** worker + tools, consult/delegate, the boundary, one base URL.
2. **0.4–0.5 — hybrid + training + dataset + knowledge box:** Songe as the
   learner, the dataset builder, the knowledge/memory box and its export.
3. **Last — decision model:** only after the learning stack. Local to the worker
   side, never a remote call, and only as a prior/tie-breaker with the
   deterministic floor under it.

The decision model is **not** part of 0.3.0 and does not gate this release.

## Phase-1 component freeze

Until G0/G1 are signed, the phase-1 set is:

- **Pi** reference client;
- **Songe** behind Outfall for learning (Quick Dream first; Deep Dream when the
  check is proven);
- **mistral.rs** portable runner;
- **vLLM** target runner;
- **Qwen3-Coder-30B-A3B** target / **Qwen3.8-27B** laptop;
- one frontier provider;
- OpenCode/Cline/Freehand only for the G3 external-harness acceptance.

Everything else is BYO or watch. **No new components until the chain works.**

## The moat

The components are becoming commodities. The moat is:

1. **The boundary** — the conversation never crosses; the frontier gets a brief.
2. **The consent** — the user sees and approves the exact artifact.
3. **The receipt** — the ledger links the artifact to the memory and the rule.
4. **The hybrid orchestration** — local / consult / delegate, under a
   constitution.
5. **The universal base URL** — one port for every harness.
6. **The trust/GTM** — the security/platform owner, not the local-model tinkerer.

Anyone can assemble Pi + Songe + vLLM. Not everyone can make the assembly safe,
auditable, and universal. That is the product.

## The risks of “the world is helping”

- **Integration sprawl.** Every new component delays the boundary. Freeze the
  phase-1 set; add only when a proof demands it.
- **Dependency risk.** Songe is alpha (no releases, 18 issues); Logits is a
  competitor; Pi’s extension API moves; the runners have performance gaps.
  Pin, test, keep fallbacks.
- **Commodity risk.** If the parts are easy to assemble, others will. Speed on
  the control plane is the only defense.
- **Narrative risk.** “We integrate X + Y + Z” is a stack, not a product. The
  story is the owned agent/boundary for work that cannot leave.

## The next proof

`Pi → Outfall → Songe → vLLM/mistral.rs`

- the worker turns are recorded;
- a Quick Dream works;
- a Deep Dream passes the check;
- the frontier still crosses only a brief;
- the receipt links the capability call to the memory and the rule.

If that works, the component map is validated and G0 can resume with a revised
personalization phase.

## One line

**The world is commoditizing the parts. We own the assembly, the boundary, and
the receipt.**
