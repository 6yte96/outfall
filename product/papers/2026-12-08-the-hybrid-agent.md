# The Hybrid Agent: Own the Work, Borrow the Frontier

**Outfall mission paper · 2026-12-08**

## Abstract

The next platform for AI will not be a router, a gateway or a model factory. It
will be an **owned agent**: a local model with memory and tools that does the
work, keeps the context, and borrows frontier capability only through a boundary
the user can see, approve and audit. The frontier gets a brief, not the work. The
user gets the receipt. This paper states the mission, the architecture, the
evidence, the market and the order of work.

## 1. The problem: we are renting intelligence

Using AI today means sending the work to a model that lives in someone else's
cloud. The answer comes back; the understanding stays there. The vendor sees the
documents, the code, the customer data and the questions. It accumulates the
memory, the patterns and the relationship. The user gets an interface.

The agent era makes this worse. An agent is the interface to work: it knows the
context, remembers the preferences and acts on the user's behalf. If that agent
lives in a vendor's cloud, the vendor owns the working memory. The user rents
their own intelligence back.

The alternatives do not solve it:

- **A frontier API** gives the best answer and keeps the context.
- **A local-only runtime** keeps the context and loses the frontier.
- **A gateway/router** moves traffic; the payload is still the assembled prompt.
- **A DLP scrubber** cleans a conversation that was already chosen as the payload.
- **A model factory** trains a model on the user's work and runs it for them; the
  work still leaves, and the serving stack is still the vendor's.
- **A learning proxy** makes the local model better; it does not decide what may
  leave for the frontier.

The missing layer is the **boundary**: the agent owns the work, the frontier is a
capability, and every crossing is a choice with a receipt.

## 2. The insight

1. **The unit is the agent and the task, not the request.** A request is a
   symptom. The agent has a goal, tools, memory and a history; that is what must
   stay local.
2. **The frontier is a capability, not the destination.** The agent invokes
   `consult` (a procedure) or `delegate` (a plan/result). The frontier is a tool,
   not the place the work lives.
3. **The boundary is data provenance, consent and a receipt.** The artifact that
   crosses is derived from the agent's memory; the user sees it, approves it, and
   the ledger links it to the memory and the rule.
4. **The components are commoditizing.** Harnesses, runners, learners and models
   are becoming open, interchangeable parts. The assembly, the control and the
   receipt are not.

## 3. The architecture

```
harness (Pi reference; any OpenAI/Anthropic client)
  → Outfall: the universal base URL
      → local worker + tools + memory + constitution
      → capability broker: local | consult | delegate
      → deterministic gate + prepared crossing ledger + receipt
      → frontier provider (only the brief)
      → learning engine (Songe): lessons, Quick/Deep Dream, check, rollback
      → runners (mistral.rs portable; vLLM target; BYO)
```

- **The worker** runs with the user. It answers first, uses tools, and remembers
  the work.
- **The constitution** is the agent's operating contract: what may be
  remembered, shared, delegated, and to which class of provider.
- **The capabilities** are the only way to the frontier: `consult` and
  `delegate`. The worker authors the artifact; the gate is the floor; the user
  approves; the ledger records.
- **The universal base URL** is the product surface: any harness can point at
  Outfall with one URL. Pi is the reference client, not the only client.
- **The learner** is Songe, behind the boundary: local lessons, Quick Dream
  (notes), Deep Dream (LoRA on idle compute), the check, the rollback. Outfall
  does not rebuild it.
- **The runners** are mistral.rs (portable) and vLLM (target); the model is
  Qwen3-Coder-30B-A3B / Qwen3.8-27B. The frontier is interchangeable.

## 3a. Portable context

On 2026-12-07, OpenAI, Microsoft, Nvidia and Notion published the Interoperable
Context letter: customers' context should work across every model and every
agent. It covers skills, plugins, instructions and documents. It explicitly
leaves memories and personalization private.

That is the line Outfall draws differently. Skills and documents travel through
open standards: **AGENTS.md, Agent Skills, Agent Plugins, MCP**. Memory, rules
and receipts travel through an **Outfall context export**: local, user-owned,
model- and agent-agnostic. The user can leave with the context that makes the
agent theirs. The frontier still gets only a brief.

## 4. The evidence

The boundary is measured, not promised:

- **1,014 hermetically tested**; ruff and mypy strict clean.
- **0/23 leaks, 0/25 over-redactions** on the privacy corpus.
- **90.56 %** of a 4,574-character task stayed local in one measured delegated
  run; 432 characters crossed. Worker-only and private runs crossed nothing.
- **The prepared crossing record** is written before the provider call; an
  unwritable ledger blocks the call.
- **The weak number is published:** stock phi4-mini picks the right tool 37.5 %
  of the time against an 80 % bar. The boundary is what ships; the worker is the
  next chapter.

The first beta, 0.3.0, is the Boundary Beta: the wheel, the gate, the ledger,
private mode, the three wire surfaces, the dashboard, the CLI. The hybrid is
0.4.0: the universal base URL, Pi, Songe, consult/delegate.

## 5. The market

**The buyer is the security/platform owner** with a private codebase and AI
traffic that cannot leave. **The champion is the harness developer** who wants
one base URL and a worker that does the work. The job is not "cheaper tokens";
it is "the agent can work on this repo without shipping the repo, and I can prove
it."

The alternatives and their gaps:

| Alternative | What it does well | Where it stops |
|---|---|---|
| Frontier API | best capability | sees the context; no local default; no receipt |
| Local-only runtime | private | no frontier; no boundary; no receipt |
| Gateway / router | routing, budgets, one key | the payload is still the prompt; no consent |
| DLP / scrubber | catches known patterns | cleans a conversation already chosen as payload |
| Model factory (Logits) | trains a model on your work; cost | hosted; training data leaves; no local agent |
| Learning proxy (Songe) | makes the local model better | no frontier boundary, gate or receipt |
| Outfall | owned agent + boundary + receipt + universal base URL | early; worker is 37.5 %; hybrid next |

The Interoperable Context group validates portability but leaves memory,
personalization and internal state out. That is exactly the layer Outfall owns:
memory, rules and receipts, local and portable.

The model factory and the learning proxy validate the demand. They do not own
the boundary. Outfall does not compete with them on model quality or cost; it
owns the layer that makes the hybrid safe, auditable and universal.

## 6. The principles

1. **Own the model.** The worker runs with the user; the model is swappable.
2. **Share by choice.** Nothing leaves by default. What leaves is chosen,
   bounded and recorded.
3. **Borrow capability, not context.** The frontier gets the task, not the
   machine.
4. **Show the receipt.** A privacy claim without a record is marketing.
5. **Grow with use.** The worker should get better at the user's work, locally,
   with consent.
6. **Keep the frontier interchangeable.** No AI company should own the
   architecture.
7. **Carry your context.** Skills, memory, rules and receipts are the user's;
   they move with the user, not locked in an agent.

## 7. What we will not do

- another generic router, gateway or policy layer;
- a model factory or a hosted model;
- a training engine, lessons store or check — Songe and partners have it;
- a harness from scratch — Pi has it;
- a runner from scratch — mistral.rs/vLLM have it;
- a cost-first story; the buyer is control;
- a waitlist or invite-only release when the demo is the entry.

## 8. The order of work

1. **0.3.0 Boundary Beta** — the wheel, the gate, the ledger, private mode, the
   three wire surfaces, the dashboard, the CLI. Locked now.
2. **0.4.0 Hybrid Beta** — the universal base URL, Pi reference, Songe Quick
   Dream, consult/delegate, context export/import, AGENTS.md/skills, the
   external-harness acceptance.
3. **0.5–1.0 Learning** — Deep Dream, the check as the worker release gate, the
   training-export boundary, the hosted-training partner.
4. **Later** — enterprise control (multi-user keys, approval, policy), domain
   workers behind the same base URL.

## 9. Open questions

- The Songe integration: Outfall front door, Songe learner; provider-entry
  conflict; Quick Dream first, Deep Dream when the check is proven.
- The 30B/256k bake-off: mistral.rs vs vLLM; the exact model; 512k as a server
  capability, not a laptop promise.
- The hosted-training partner: Logits or another; the B1 export gate.
- The GTM: the security buyer, the named case, the demo as the entry.
- The enterprise surface: after the hybrid, not before.

## 10. Closing

The world is commoditizing the parts. Harnesses, runners, learners and models
are becoming open, cheap and interchangeable. That is good news for the user and
for us: we do not have to build them. It is bad news only if we mistake the parts
for the product.

**The product is the assembly: the owned agent, the boundary, the consent, the
receipt, the portable context and the universal base URL. The frontier gets the
brief. The user keeps the work — and can carry it to the next model or agent.
That is the mission.**
