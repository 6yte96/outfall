# Outfall — roadmap

**Draft for lead review, 2026-11-28; direction recorded 2026-12-06.** Owner:
Product Designer. Every product claim cites `docs/STATUS.md` (2026-11-28) or
`docs/DEMO.md`; market statements are labelled **hypothesis** because there is no
customer evidence yet.

**Lead direction, 2026-12-06:** the wheel and the boundary engine are the
release. The worker fine-tune is a separate bet and does not gate 0.3.0.

**Target worker, 2026-12-06.** The product target is a **256k–512k context
worker on a host the user controls**, not the 4B/4K demo. The 37.5 % score and
the 4K window are baseline measurements. The fine-tune is one experiment; a
target-class stock model may clear the bar without it. The architecture is
exploratory, but the hard invariants are fixed: the worker authors what crosses,
the gate is deterministic and before the call, the ledger is prepared before the
call, the harness executes tools, the worker and frontier are swappable, and no
public claim exceeds the mechanism.

**The lifecycle bet, 2026-12-06.** The bet is data protection, user control, and
personalized intelligence. The 0.3.0 gate covers inference; training usually
happens in a GPU sandbox (Colab, Kaggle, a rented box). The next architecture bet
is a **training-export gate, consent, and ledger**, plus a local lessons loop
before sandbox weights. This sits before the enterprise surface, not after it.
Cost and budget are operational hygiene, not the bet.

**Phase 2, 2026-12-06.** The first product phase after 0.3.0 is the **hybrid
harness**: the local worker owns the task and the tools; the frontier is used as
a **guide** (procedure, implemented locally) or a **plan-only subagent** (brief
in, result out). The harness distribution is a proven open-source base plus an
Outfall package: **Pi** is recommended (MIT, minimal core, custom providers,
extension hooks, RPC/SDK); **Aider** is the Python-only fork fallback;
**OpenHands SDK** is the fallback if a tool-using subagent must ship first. The
gateway remains for bring-your-own-harness. Detail:
`briefs/2026-12-06-hybrid-harness.md`.

## The bet in one line

Outfall sells **control over what an AI agent may take out of your machine**, the
record that proves it, and a worker that becomes yours. The worker is yours; the
frontier is borrowed capability; the personalized model is trained where you
authorize it, not on your device by default.

## Who it is for

| Who | Job to be done | Why they would care | What exists today |
|---|---|---|---|
| **The harness developer** — one machine, 16 GB, at least one provider key, drives pi / Codex-style / Claude-Code-style clients | "Let the agent work on my private repo without shipping the repo to a vendor" | The conversation never crosses; tool turns stay local; the answer still comes back | A delegated run kept 90.56 % of a 4,574-char task local (DEMO, 2026-10-28); three wire surfaces relay tools; 1014 tests |
| **The security / platform owner** — must approve AI traffic leaving the company | "One control point, with evidence" | The crossing record is written before every call; the gate is deterministic and audited | The prepared-crossing path is pinned; the privacy corpus is 0/23 leaks, 0/25 over-redactions |
| **The privacy-first professional** — wants a local model to grow into their work | "Own the model, control what it learns from, and rent it out only when I choose" | Worker is swappable; notes are local; training happens in a sandbox the user authorizes | Dataset, trainer, export and Kaggle kernel exist as a maintainer prototype; **no productized sandbox flow, no scored tuned worker** |

Not the user yet: teams that need multi-user auth, approval flows, vision or file
input, or a hosted offering. Those are out of this roadmap, not deferred inside it.

## The market shape (hypotheses, not evidence)

There is no customer research in the repo, so everything in this section is a
hypothesis to be tested, not a finding.

| Alternative | What it does well | Where it leaves the gap |
|---|---|---|
| **Direct frontier subscription / API** | Best capability, least setup | The vendor sees the conversation, the repo, the customer data. There is no local default and no record of what crossed |
| **Local-only runtime** (Ollama, LM Studio) | Private by construction | No frontier when the task needs it; no boundary, no ledger, no failover |
| **AI gateway / proxy** (LiteLLM-style) | Routing, retries, budgets, one key | It decides *where* traffic goes. The payload is still the assembled prompt; it does not author or bound what leaves |
| **DLP / prompt scrubber** | Catches known patterns | It cleans a conversation that was already chosen as the payload. The failure mode is the thing Outfall removes |
| **Enterprise AI gateway** | Policy and audit at the edge | Usually assumes the prompt is the unit and the vendor is the destination. Tool turns still carry the harness conversation |

**Differentiation.** The unit of egress is not the conversation; it is a brief the
local worker wrote, and the record is written before the call. Tool turns stay
local because the harness owns the loop. That is an architectural difference, not
a feature toggle — and it is the only claim the product should lead with.

**The objections we will hear, and the honest answer:**

| Objection | Answer |
|---|---|
| "The worker is too weak to be useful." | Below our bar for tool turns: 37.5 % against > 80 %. It is the next measured bet, not a hidden one. The boundary is useful with any worker; private and local-only runs are safe now |
| "Regex privacy is not real privacy." | Agreed as a standalone claim. The strong claim is private mode + the brief boundary + the ledger; the gate is the floor under them, and the corpus is 0/23 leaks |
| "This is another AI router." | A router moves traffic. Outfall authorises and records the artifact that crosses, and never sends the harness conversation |
| "One measured run is not evidence." | Correct — which is why the public claim is "one measured run", with the character ratio and its caveat, never a savings percentage |
| "Why not just use the frontier?" | Because the frontier then owns the context and the learning. That is the bet, and the product must earn it with the worker |

**Packaging hypothesis.** No pricing decision is made. The only principle worth
recording now: the privacy gate and the ledger are not a paid tier — they are the
product's reason to exist. If there is ever a paid edition, it is enterprise
control (multi-user keys, approval, policy), not safety.

## The order

| # | Bet | Why now | Confidence | Release criterion | Status |
|---|---|---|---|---|---|
| 1 | **An honest public story** | The front door described the gate as redacting "the outbound conversation" and guide mode as automatic; both contradict the invariant and the mechanism docs | High — it is a writing fix, and the drift was measurable | every public claim traces to STATUS / DEMO / a verdict; `docs_test.py` green | **draft in this pass** — `README.md` and `docs/WHAT-IS-OUTFALL.md` corrected; awaiting lead approval |
| 2 | **Publish the wheel-first boundary release (0.3.0)** | The gate, the ledger, the harness seam and the gateway are measured and pinned; the installable wheel is the product's front door | High for the boundary; **hypothesis** for demand | PR merged; version 0.3.0; clean-machine wheel verdict; PyPI publisher; release notes; site on the install CTA | **unblocked 2026-12-06** — PR #2 merged, version set; blocked on verdict + PyPI + site |
| 3 | **The worker earns the tool turn** | Stock phi4-mini scores **37.5 %** on `six_tool_call%` against an **> 80 %** bar. That gap is the difference between an architecture and an observable product | Medium — the fifth adapter was recovered, but conversion failed twice | > 80 % on the same 30 rows and host, with `tool_result%`, `no_tool_needed%`, `tool_absent%` unregressed, then the six-tool turn through the gateway | **not on the 0.3.0 path**; blocked on a scored adapter |
| 4 | **Delegation becomes the default path** | Tool-turn delegation is wired, but a stock worker often will not emit the `DELEGATE` line; the dataset needs the tool-turn rows STATUS names | Low until #3 | a delegated tool turn observed on a real harness run | not started |
| 5 | **Enterprise control surface** | Multi-user keys, approval before a crossing, per-team policy | Low — hypothesis, no design partner | a named design partner and a written requirement | out of scope |

**A note on the order.** This puts the 0.3.0 boundary release before the worker
measurement. `docs/STATUS.md` listed the fine-tune first; the lead chose the
wheel-first order on 2026-12-06. The reason: the boundary and the install are
complete and measured now, while the worker story is not, and the wheel does not
require a number we do not have. The site must still not imply a working tool
loop.

## Message hierarchy for the 0.3.0 story

Lead with what is measured. This order is a constraint on the site handoff, not a
suggestion:

1. **The conversation never crosses.** The worker writes the brief; the gate is the
   floor under that authorship. *(Permission-boundary and handover tests;
   90.56 % of one task kept local.)*
2. **Every crossing has a receipt.** The prepared record is written before the
   provider call; an unwritable record blocks the crossing. *(Crossing tests; the
   Crossings view.)*
3. **Your agent loop stays yours.** Three wire surfaces relay tools locally;
   unsupported fields 400 instead of being dropped. *(Harness tests.)*
4. **The worker is yours and the frontier is interchangeable.** *(Config and
   provider design; no lock-in by construction.)*
5. **The worker gets better over time.** *Not a 0.3.0 claim.* It becomes one when
   the tool bar is measured and the verification verdict exists.

If the site has one sentence, it is #1. If it has a second, it is #2. Do not lead
with #5.

## What would change the order

- **A scored adapter below 80 %** → bet 2 still ships (the boundary is still
  true); drop "grows with you" from the public story until it is measured, and
  re-scope bet 3 to dataset and prompt work. The roadmap does not get to assume
  the fine-tune works, and it does not hold the wheel.
- **A gate regression** → everything stops. The gate is the product.
- **A harness-seam break reported by a real user** → compatibility moves above
  bet 3.
- **The lead moves the boundary release after the worker measurement** (STATUS's
  order) → allowed, but the release brief must name tool accuracy as unmeasured,
  and the site must not demo a tool loop it cannot reproduce.
- **No design partner for bet 5** → it stays out indefinitely.

## Explicitly out

- M12 (subagent process, message bus, MCP), remote tool relay, vision and file
  input.
- Multi-user auth, approval workflows, SSO, per-team policy.
- A hosted or managed offering.
- Pricing, benchmarks, "saves X %", "learns your work" as a present-tense claim.
- Any number that is not in `docs/STATUS.md`, `docs/DEMO.md`, or a verification
  verdict.

## The release boundary

A release brief is written only after the Solution Architect names the technical
risk, verification names the proof, and the lead decides. Until then this roadmap
and the current product brief are the whole public commitment. A release brief
without a verification verdict is a draft, not a release.
