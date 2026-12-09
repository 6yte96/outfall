# Logits as a competitor — the owned agent vs the model factory

**Date:** 2026-12-07. **For:** the lead. **Owner:** Product Designer.
**Scope:** market position, overlap, threat, wedge, message. Not a runner or
provider decision; see `2026-12-07-logits-evaluation.md` for that.

## The competitor in one line

**Logits sells a model trained on your work and runs it for you. Outfall sells
an agent that owns the work and decides what may leave.** Same demand for
personalized open models; different buyer and different boundary.

## What Logits is selling

- **The promise:** “Replace your expensive AI API with an open model trained on
  your work. Proven before it ships.”
- **The mechanism:** write the quality bar as a benchmark; train a Qwen3.8 27B
  with RL/LoRA on the workflow; prove parity on held-out evals; shadow traffic;
  A/B ramp; one-step rollback; one endpoint; keep the model, adapters,
  benchmark, data record and shadow ledger; right to leave.
- **The proof:** Bithumb case — 96.5 % cost reduction (estimated), 402/402 QA
  checks, tuned 27B at 72.5 % vs GPT-5.6 Sol 71.8 % (200 rows/arm; base 46.0 %).
- **The stack:** hosted inference (Kimi K3.1 Pro 1M, DeepSeek V4.1 Flash 1M,
  tools, vision, batch), zero-retention inference on dedicated GPUs, a router
  (Argmax) that learns from workflows, and a sales-led model factory.
- **The buyer:** a company with a high-volume frontier workflow, a measurable
  quality bar, and a willingness to send training data to a US-hosted vendor in
  exchange for cost and ownership.

## Where Logits is strong

| Dimension | Why it matters |
|---|---|
| **The thesis** | It proves a 27B domain-tuned model can match frontier on a narrow workflow; that validates Outfall’s personalized-intelligence bet. |
| **The full stack** | Training + evals + shadow + serving + router in one place; Outfall has none of the training stack yet. |
| **Ownership story** | Model, adapters, benchmark, data record, shadow ledger, right to leave; stronger than a frontier API. |
| **Inference privacy** | Zero retention for prompts/outputs; dedicated GPUs; no forwarding; strong for the inference path. |
| **Serving** | High-throughput managed GPUs; Dyno/SGLang 4.01× stock is real expertise. |
| **Context** | 1M-token Kimi/DeepSeek; Outfall’s local target is 256k–512k. |
| **Cost** | Custom 27B at $0.40/$3 per 1M; a clear economic story. |
| **Sales asset** | A named customer case, public benchmarks, a paper-like note; Outfall has one demo and 1,014 tests. |

## Where Logits is weak — and Outfall wins

| Dimension | Logits | Outfall |
|---|---|---|
| **Where the agent runs** | hosted | local, on a machine the user controls |
| **The unit** | a model endpoint | an owned agent: worker + memory + tools + constitution |
| **The boundary** | zero-retention inference; training data leaves under contract | deterministic gate + pre-flight approval + provenance receipt; the conversation never crosses |
| **Personalization** | weights trained on exported data | local memory first; training opt-in and gated |
| **Data residency** | US data centers | on-prem / local; no US transfer for inference |
| **Tool loop** | the model endpoint; no local harness | Outfall harness owns tools, memory, capability calls |
| **Control** | retention policy | per-crossing approve/deny; the user sees the exact artifact |
| **Lock-in** | proprietary serving stack; right to leave is contractual | open runner/model/harness; base URL is portable |
| **Self-serve** | inference yes; custom training sales-led | install and run; no sales call |
| **1M context** | strong | local 256k–512k; frontier via provider (including Logits) |
| **Training** | strong, proven case | not built; phase 2/3 |

**The asymmetry:** Logits is better at **making a model**; Outfall is better at
**owning the agent and the boundary**. If Outfall competes on model factory,
cost or 1M context, it loses. If it competes on local control, data residency
and the receipt, Logits does not have an answer.

## The buyer split

| Buyer | Wants | Likely choice |
|---|---|---|
| **Cost-first, hosted-ok** | cheaper frontier workflow; training data can leave | Logits |
| **Privacy/control-first** | the conversation and memory stay local; every crossing approved | Outfall |
| **On-prem/regulated** | no US data transfer; local model | Outfall |
| **Enterprise with a model team** | a model factory + evals + serving | Logits (or partner) |
| **Developer/harness user** | an agent that works with their tools, locally | Outfall |

The segments overlap at “personalized open model.” The buyer is not the same.
Outfall’s wedge is the buyer who cannot or will not send the corpus to a hosted
factory.

## The story risk

**If Outfall leads with “personalized model, cheaper than frontier,” Logits is
ahead.** It has the case, the factory, the benchmarks and the sales motion.
Outfall would be a smaller, less proven version of the same story.

**If Outfall leads with “the owned agent: your work, your memory, your
receipt,” Logits is a different product.** It is a model factory; it does not
give the user a local agent, a per-crossing boundary, or a local memory.

The public page and the release brief must not drift into:
- a cost/savings claim;
- a “we train a model on your work” present-tense claim;
- a “better model than frontier” claim;
- “zero retention” as our privacy line (that is Logits’s line; ours is “the
  conversation never crosses, and every crossing is recorded”).

## The one message

> **Logits trains a model on your work and runs it for you. Outfall gives you an
> agent that owns the work, keeps the conversation local, and lets you choose
> when the frontier sees anything.**

Supporting lines:
- “Your memory is local. Your model is swappable. Your receipts are yours.”
- “The frontier gets the brief, never the conversation.”
- “Use the frontier when you choose; train when you choose; keep the work.”

## Strategic options

1. **Compete on control (recommended).** Position Outfall as the owned agent;
   use Logits as an optional provider and phase-2/3 training partner. Do not
   build a model factory from scratch; do not lead with cost.
2. **Partner (recommended, parallel).** Logits trains the adapter; Outfall runs
   it locally with mistral.rs/vLLM; the user keeps the model and the boundary.
   The export gate/consent/receipt is the product’s contribution.
3. **Out-Logits.** Build a hosted model factory, evals, serving and sales. This
   is not the product’s bet; it requires hosted infra and a sales team, and it
   abandons the local-first differentiator.
4. **Ignore.** Focus on the local agent; Logits is a different segment. Risky
   only if the market conflates “personalized model” with “personalized agent”
   and Outfall’s story is unclear.

**Recommendation: 1 + 2.** Compete on the agent/control layer; partner on the
training/provider layer. Logits validates the demand and sets the ownership
bar; Outfall should not try to be a smaller Logits.

## What we can grab — prioritized

### Phase 1 (now, low cost, high leverage)

| Pattern | What Logits does | Outfall adaptation |
|---|---|---|
| **Provider trust labels** | zero-retention inference, dedicated GPUs, no forwarding | add a `privacy` block per provider in the catalog/dashboard: retention, training use, forwarding, residency; require zero-retention for the frontier chain or mark it |
| **“What you keep” export** | model, adapters, benchmark, data record, shadow ledger, right to leave | `outfall export` bundles config (redacted), memory, receipts, eval, model/adapters; a “What you keep” page that is true because it is local |
| **Evidence page** | public benchmark page with run history, methodology, peer median, self-run caveat | `outfall evidence`/docs page: tests, gate corpus, demo, worker eval, methodology, self-run labels; publish the 37.5 % |
| **Calls-per-task** | one call, fewer calls, no chain/retry | count frontier calls and local steps per completed task in usage/receipts; the hybrid’s value is fewer frontier calls |
| **Same endpoint/keys + rollback** | shadow/A-B, one-step rollback, no client release | the base URL already; add worker/config rollback and a one-command switch; no client change |
| **Quality bar as code** | benchmark from spec/best examples; held-out | start an `evals/` held-out file for the worker; the release gate uses it |
| **Case study format** | baseline vs trained, tokens, cost, QA, semantic review, shadow, caveats | format the demo as a case: baseline vs hybrid, tokens, crossings, QA, caveats; keep the “cost only / latency not compared” honesty |
| **Custom eval entry** | “book a custom eval” | offer “run the gate on your workflow” as a design-partner entry |
| **Provider catalog detail** | per-model context/tools/pricing/parameters | expand `/v1/models` and capabilities with context/tools/pricing; helps harness compatibility |
| **Batch/compressed bodies** | batch API, gzip/zstd | optional: gzip/zstd for large harness requests; batch for evals; not core |

### Phase 2/3 (training and personalization)

| Pattern | What Logits does | Outfall adaptation |
|---|---|---|
| **Shadow/A-B/rollback** | shadow traffic, 5→25→100 %, one-step rollback | shadow ledger for a new worker/adapter; compare on held-out tasks; rollback |
| **Benchmark-as-code + CI** | held-out eval, base vs tuned vs frontier, 200 rows/arm, CI | worker eval gate in CI; no public claim without a run |
| **Data record/right to leave** | data record, benchmark, adapters, shadow ledger | training-export record + export package; local serve with mistral.rs/vLLM |
| **Training partner** | Qwen3.8 27B RL/LoRA, evals, serving | optional `train` capability with Logits/partner; export gate/consent/receipt; local adapter |
| **Workflow-aware routing** | Argmax learns from workflows | local routing policy from the decision log/memory; deterministic and constitutional; not a hosted router |
| **Serving metrics** | TTFT, decode, KV hit, throughput | dashboard/benchmark: TTFT p50, decode tok/s, KV hit; runner bake-off |
| **One-call workflow** | trained model handles the workflow in one call | measure calls/task; the tuned worker + memory reduces frontier calls |

## What not to copy

- The hosted model-factory business model; it contradicts local-first.
- The cost/savings headline; Outfall’s bet is control, not price.
- The “we train on your work” claim before the training path exists.
- The “zero retention” line; it is true for Logits’s inference, not the
  product’s whole lifecycle.

## Threat assessment

| Front | Threat | Why |
|---|---|---|
| Personalized-model narrative | **High** | Logits has the case, factory and benchmarks; Outfall has no trained worker. |
| Training/evals | **High** | Logits is ahead; Outfall should partner or stay memory-first. |
| Local agent/control | **Low** | Logits has no local harness, no per-crossing approval, no on-prem. |
| Hosted inference | **Medium** | Logits can be a provider; zero retention is strong; not a competitor to the local runner. |
| Cost | **High for the cost-first buyer** | $0.40/$3 custom 27B is a clear story; Outfall should not fight on price. |
| Enterprise | **Medium** | Logits has sales/managed; Outfall is single-operator/self-hosted. |

## Product implications

1. **Phase 1 unchanged:** the hybrid, the base URL, Pi reference, two runners.
   Logits does not change the runner decision.
2. **Story:** add the owned-agent vs model-factory positioning to the public
   page and the release brief; do not lead with cost or training.
3. **Phase 2/3:** memory-first personalization; opt-in training; if training is
   built, partner with Logits or match its benchmark/shadow/ownership standard.
4. **Provider:** add Logits as an optional remote; zero-retention inference;
   test Kimi 1M/DeepSeek; the gate/ledger applies.
5. **Sales/positioning:** the buyer who cannot send the corpus to a US factory
   is Outfall’s wedge; the buyer who wants a cheaper hosted model is Logits’s.

## Open questions

- Is Logits a partner or a competitor in the lead’s plan? The answer changes the
  training roadmap.
- Does Outfall’s first release need a public “vs Logits” comparison, or just the
  owned-agent story? Recommendation: the story, not a comparison page.
- Can Logits’s adapters be exported and served locally with mistral.rs/vLLM?
  If yes, the partnership is strong; if no, the lock-in is higher.
- Is the 27B case independently reproducible? The claim is self-reported.
- Does the target buyer care about US data residency? If yes, Outfall’s wedge is
  larger than the model-quality gap.

## Sources

- <https://logits.com>, `/inference`, `/privacy`, `/docs`, `/benchmarks`,
  `/notes/dyno-meta-harness`
- Logits case study and benchmark pages (self-reported).
- Outfall: `docs/STATUS.md`, `docs/WHAT-IS-OUTFALL.md`, phase-1 blueprint,
  architecture gaps (B1 training-export boundary).
