# Architecture lens — ownership, awareness, ceiling

**Status:** living document. Read this **before** any change that touches routing,
escalation, prompts, the wire format, the ledger, the harness surface, or the
training data path. It records the angle behind the product; the mechanism docs
(`WORKER-MODES.md`, `ASK-SPEC.md`, `HARNESS-INTEGRATION.md`) record the mechanism.

The *how* is deliberately not final. The *why* is.

---

## 0. The thesis

**Own your intelligence, your data, and your model.**

The worker is a **reflection of the user**. It starts generic and becomes *theirs*
through use. The frontier model is **borrowed capability** — never the owner of the
user's context, and never the thing that accumulates the user's edge.

Everything else in this repository is downstream of that sentence.

---

## 1. Four commitments, in priority order

| # | Commitment | What it means in practice |
|---|---|---|
| **C1 Ownership** | The user's model, data, and lessons stay with them. The worker model is **swappable** — a local GGUF, an enterprise-hosted model, or something else — without changing the product's shape. |
| **C2 Awareness** | The worker **knows it is a worker**, knows its job, and **consciously** decides when to borrow capability. That decision is driven by *complexity and reasoning*, not only by failure. |
| **C3 Ceiling** | When the user does spend frontier capacity, they get the **best result the frontier can give** — the architecture must not cap the answer. |
| **C4 Boundary** | The frontier receives **only what is neither sensitive nor personal**. Everything else stays local, always. |

When two commitments collide, C1 wins, then C4, then C3, then C2. A product that
leaks to be smart has failed; a product that is private and useless has also failed,
so C3 and C2 are not decoration — they are the reasons anyone runs this.

---

## 2. The data flywheel (the actual moat)

```
 use → decisions → lessons (curated) → worker gets better → fewer escalations
   ↑                                                              │
   └──────────── escalated only when it genuinely helps ───────────┘
```

The flywheel only turns if three things are true:

1. **Every escalation decision is recorded as a candidate lesson** — what the worker
   thought it could not do, what it asked, what came back, whether it worked.
2. **The lessons store is curated, not a transcript dump.** "Important, not
   everything": the worker's failures, the winning approaches, user corrections,
   and durable preferences. A transcript is not a lesson.
3. **The frontier never receives the material that becomes the worker's edge.** If
   the sensitive detail crosses, the user's advantage leaves with it.

Corollary: the escalation path is also the **data collection path**. An escalation
mechanism that does not emit training signal is, for this product, half-built.

---

## 3. What the commitments forbid

| Shortcut | Why it is forbidden |
|---|---|
| Pinning the product to one harness, SDK, or protocol | C1/C3: the frontier and the client must both be interchangeable; a harness lock-in caps the ceiling later |
| A schema that cannot carry provenance/confidence later | C1: the training signal and the audit story both need it, retrofitting it is a breaking change |
| Making the worker model non-replaceable (template baked in, prompt bound to one family) | C1: enterprises swap models |
| "Send the transcript, the gate will clean it" | C4: the gate is a floor, not permission |
| Escalating only on error | C2: complexity and reasoning are the real trigger; failure-only makes the worker a retry machine |
| Capping frontier output to keep the pipeline simple | C3: if the user paid for frontier capability, they get the whole answer |
| Treating the worker as stateless | C1: it is supposed to become a reflection of the user |
| Deciding the *how* permanently while the architecture is still being rewritten | §5: small problems, cracked one at a time |

---

## 4. Decision rules (use these in review)

**R1 — Ownership test.** Does this change keep the model, data, and lessons portable
and user-owned? If it creates a dependency that cannot be swapped, it needs an
explicit, recorded exception.

**R2 — Awareness test.** Does this change give the worker *more* ability to know
its own limits and say so — or does it hide the decision inside the router? Prefer
mechanisms that make the decision **visible and attributable**.

**R3 — Ceiling test.** Does this change reduce what the frontier can produce for a
given task (tokens, context, attachments, tools)? If yes, name what is gained.

**R4 — Boundary test.** Does this change send anything to the frontier that is
sensitive or personal? The gate must remain deterministic, on the path, and
recorded before the call.

**R5 — Signal test.** Does the change emit something the future fine-tune can use
(a decision, a lesson, an outcome)? If not, say why that is acceptable.

**R6 — Bottleneck test.** Will this decision still be right when the worker is
fine-tuned, when there are subagents, when Outfall is multi-user with API keys, and
when the worker model is an enterprise-hosted one? If not, do not bake it in.

---

## 5. How we work on this

Small problems, cracked one at a time. A change is acceptable when it:

- closes **one** question,
- leaves the next question open rather than pre-empting it,
- is measured where a number is claimable (see [`DEMO.md`](DEMO.md) for the standard).

Nothing here is a hard rule; this is a researched product and the architecture is
being rewritten to give the user more control. When a commitment is traded away, the
trade is **written down here**, with the reason.

---

## 6. Decomposition (independent problems, in dependency order)

| # | Problem | Why it is separable | State |
|---|---|---|---|
| **P1** | Worker identity: the worker knows it is a worker, its job, and its boundary | prompt-level today; learned later | **partially shipped** (`systemPrompt`, delegation-aware prompt) |
| **P2** | Awareness of complexity: the worker can *consciously* judge "this is beyond me" before failing | needs a signal, not a loop | **prose shipped** (declared move); relay turns use the observed failure; a relay declaration is next |
| **P3** | Escalation policy: help vs delegate vs answer, chosen from that judgement | depends on P2 | **v1 shipped** in `core/escalation.py`, evidence-backed by `history/MEASURING-DECISIONS.md` |
| **P4** | Decision record: every escalation/answer decision is logged with provenance and confidence | depends on P2/P3; feeds the flywheel | **shipped** — shadow, per turn, with declared/inferred/outcome/provenance |
| **P5** | Lessons store: curated, per-user, feeds fine-tune; not everything | depends on P4 | **not started** |
| **P6** | Frontier ceiling inside a loop: best frontier output without leaking the machine | depends on P3; the invariant decision | **not started** |
| **P7** | Worker portability: swap the model (local / enterprise / remote) with no product change | independent | **partially shipped** (`provider` + `modelPath`) |
| **P8** | Product surface: Outfall exposes an API key (self-hosted now, possibly hosted later, multi-tenant) | independent, but constrains P5's storage model | **exists as a gateway token** |

P2 is the next one that changes behaviour. P4 is the next one that compounds.

---

## 7. Decisions (2026-11-01)

Recorded choices. Each is reversible by the named lever, which is why it is safe to
make it now.

### D1 — Awareness is **both**, layered: inferred is always computed, declared may override

- The router **always** computes a complexity/confidence estimate. It is
  model-agnostic, works with an untrained worker, and cannot be faked by a model that
  has not learned to self-assess.
- The worker **may** declare a structured self-assessment. A declaration is recorded
  as an *opinion with provenance*, never as a command.
- Policy reads both; the record stores both. Once there is data, the weighting can
  move toward whichever predicts outcomes, with no schema change.
- **Reversible by:** policy weights. **Keeps open:** shipping before the fine-tune,
  and making the worker's self-model the dominant signal later.

### D2 — Outbound payload is **three-tier**, default `brief`

| Tier | Content | Default |
|---|---|---|
| `brief` | the worker's description of the problem (today's behaviour) | **on** |
| `material` | the actual document / diff / log the task needs, after the gate clears it | **off**, enabled by policy |
| `conversation` | the harness transcript | **never** |

The ceiling (C3) is reachable through `material`; the guarantee (C4) is unchanged
because the default is `brief` and `conversation` is not a tier that can be enabled.
Every crossing records its tier, so "brief only" remains a policy setting rather than
a migration.

- **Reversible by:** a policy switch per task/tenant. **Keeps open:** enterprise
  brief-only mandates, and frontier-quality work that needs the material.

### D3 — Identity is **tenant-shaped from day one**, single-tenant by default

Decision records, lessons and crossings carry a `tenant` field that defaults to
`local`. API keys already carry scopes; a tenant binding can be added to the key
later without touching the wire format.

- **Reversible by:** nothing to reverse — a single tenant is the degenerate case.
  **Keeps open:** the hosted, per-user API key without a storage migration.

### D4 — Lessons are **auto-captured, rule-filtered, review-promoted**

- Capture is automatic and cheap (P4).
- A deterministic filter decides candidacy: outcome-linked, deduplicated, free of
  sensitive content, above a signal floor. Everything else is dropped, not stored.
- Promotion into a training set is an explicit, reviewable step. Rows sit in
  `quarantined` until promoted, so a bad row is never destructive.
- **Reversible by:** the promotion gate (hosted/self-hosted can differ).
  **Keeps open:** enterprise review requirements, and full automation for users who
  do not want to review.

### D5 — The worker host is Ollama; llama.cpp is the legacy path

**Measured, not argued.** llama.cpp's completion host renders Outfall's own wire
format (`<|tool_call|>[…]`), which no stock model was trained on. Qwen2.5 produced
a malformed call and then fabricated a user turn; phi4-mini answered prose. Ollama
renders the model's own template and returns native OpenAI tool calls — the
arrangement that actually relays.

- Default `local.provider` is `openai` (Ollama); `outfall init` connects to a
  running Ollama and pulls a model; `outfall` detects it and writes the config.
- llama.cpp stays reachable through `outfall init --llama-cpp`, which is where a
  worker trained on the protocol will plug in.
- **Accepted cost:** Ollama is a system dependency. "pip install and go" becomes
  "pip install, run Ollama, `outfall`" — and the status line says which host you
  got rather than pretending they are equivalent.
- **Reversible by:** moving the default back once a protocol-trained worker
  exists. The scan in `worker_host_conformance_test` keeps both literals classified
  and rejects anything else.

### D6 — Managed worker engine order (2026-12-16)

- **Two managed engines, in order: vLLM (1), llama.cpp (2).** vLLM is the
  primary GPU worker host, spoken to as an OpenAI-compatible chat worker
  (`local.provider: "openai"`, native tool calls; `core/runners/vllm.py`,
  ADR-001). llama.cpp is the second worker host (`provider: "completions"`,
  bare completion, Outfall renders the protocol; `core/runners/llamacpp.py`).
- **Placement:** vLLM is the **server / cloud GPU box** engine; llama.cpp is
  the **laptop / local** engine. The engine registry carries the `target`
  (`server` / `laptop`), and the snapshot, wizard and docs surface it.
- The order lives in `core/runners/engines.py` and is reflected in the
  `/api/runners` snapshot ranks, the dashboard Runtimes tab, the setup wizard
  and `docs/MODEL-RUNNERS.md`.
- Ollama remains `outfall init`'s zero-install compatibility host (it is
  `provider: "openai"` but not a managed runner).
- The conformance scan still allows only `openai` and `completions`; no new
  provider literal was added.

---

## 8. Open questions (deliberately unresolved)

1. **What exactly makes a lesson?** D4 fixes the *pipeline*; the *predicate* is still
   open — which signals become rows (escalations, user corrections, accepted outputs,
   repeated asks) and at what signal floor.
2. **How is the worker's self-model kept honest?** A worker that over-claims is
   expensive; one that under-claims is useless. Which metric tunes D1's weighting —
   escalation precision, recovered-turn rate, or frontier spend per completed task?
3. **Does `material` require per-file consent, or a per-task policy?** The tier exists
   (D2); who says yes, and whether the answer is remembered, is open.

---

## 9. Relationship to the existing docs

- `WORKER-MODES.md` — the two modes. This lens says **when** each mode should fire
  (complexity/reasoning, not only failure).
- `ASK-SPEC.md` — Mode 1's envelope. This lens says Mode 1 is not a fallback; it is
  the mechanism by which a worker borrows instruction *consciously*.
- `FINE-TUNE-RULES.md` — what a training row may be. This lens says P4/P5 produce
  the candidates.
- `STATUS.md` — the current measured state. This lens does not override a number;
  it says which numbers are worth taking next.
