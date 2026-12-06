# Startup program application — the idea answers

**2026-11-29. Answer bank for the idea section. Owner: Product Designer.**
Every answer carries a tag: **[proven]** = a run in this repo, **[judgment]** = a
defensible position, **[hypothesis]** = not yet tested. Nothing here invents a
user, a customer, revenue, a TAM, or an affiliation.

**Two things this file cannot fill, because I will not invent them:** the team
section (names, roles, history) and any market figure. Placeholders are marked
`«FILL»` and there is a method — not a number — for market size in §9.

---

## 0. Read this before pasting

1. **Applications are read by people who Google.** Every sentence must survive
   the landing page's *do not say* list (§12).
2. **The honest traction answer is stronger than an inflated one here.** A
   program's job is to find the gap; naming it makes you coachable instead of
   vague.
3. **Do not average the two runs, do not call the ratio a saving, do not say the
   worker is tuned.** Those three errors are the ones that turn a technical
   reviewer against you in one line.
4. **Word limits:** each answer below is ~40–90 words, with a shorter variant
   where the cut matters. Trim from the end, never by deleting the mechanism.

---

## 1. One sentence — pick a length

**10 words**
> Your local model writes what leaves. Every crossing is recorded.

**25 words — recommended**
> Outfall is a local-first control point for AI agents: a small model on your
> machine answers first, writes the only thing that reaches a frontier model, and
> records it before it leaves.

**60 words**
> Outfall is a local-first control point for AI agents. A small model on your
> machine answers every request first. When work genuinely needs a frontier
> model, your worker writes the brief — a task, not your conversation — a
> deterministic gate cleans it, and the exact payload is recorded before the call.
> Tool turns never leave the machine at all.

**[proven]** — the mechanism is pinned by the test suite; the 10-word version is
a slogan and may be used as one.

---

## 2. What problem are you solving?

> Every company adopting an AI agent is shipping its work to a model vendor. The
> repository, the customer data, the internal documents — the agent's context goes
> out with the request, and nobody can show what left. The only options today are
> "send everything and trust a policy" or "stay local and lose the capability."
> There is no control point where the outbound artifact is authored by your own
> model and recorded *before* the provider is called.

**[judgment]** (the market claim) + **[proven]** (the third sentence: the
crossing record is written before the call and an unwritable ledger blocks it —
`crossing_test.py`).

**Shorter:** "AI agents send your work to a vendor's model, and no one can show
what left. There is no control point where your own model authors what leaves and
the crossing is recorded first. Outfall is that layer."

---

## 3. How does it work? (mechanism, no jargon)

> Three moves. The local worker answers what it can; nothing leaves. When work
> needs more, the worker writes a **brief** — a task description, not a
> conversation. A deterministic gate replaces paths, hosts and repo names and
> redacts credentials; a record of the exact payload is written before the call.
> Tool turns never leave at all: the agent loop stays in your harness, so the
> router relays tools to and from the local worker and executes nothing.

**[proven]** — `handover_test.py`, `brief_test.py`, `privacy_corpus_test.py`,
`crossing_test.py`, `tool_plan_test.py`.

If they ask "what is the actual innovation?", the answer is one line:
**the unit of egress is a brief, not a conversation, and the receiving model is
never the authoring model.**

---

## 3a. "Anything else we should know" — the long-form box

This is where the thesis goes when the 50-character line is only a label. Two
lengths; trim from the end, never by deleting the mechanism or the number.

### Short version (~1,000 characters)

> Outfall is a layer, not a framework. A local worker answers first; when work
> needs more, it writes a brief — a task, not a conversation — a deterministic gate
> generalises machine context and redacts credentials, and the exact payload is
> recorded before the provider is called. Tool turns never leave the machine at
> all: the agent loop stays in the user's harness, so the router relays tools
> locally and executes nothing. Built and measured: 1,014 hermetic tests, a 0/23
> leak corpus, and two real delegated runs where 432 of 4,574 and 643 of 3,085
> characters crossed. The honest gap is tool choice — 37.5 % against our own 80 %
> bar, published, not hidden. The second act is personalised intelligence: the
> decision record already records each escalation decision as a candidate lesson (signals and
> counts, never the text); the lessons store, and a worker trained on the user's
> own work, are designed and not yet built. The frontier never sees the material
> that becomes the user's edge. That is the flywheel: use → decisions → lessons → a
> better worker → fewer escalations.

### Long version (~2,000 characters)

> Outfall is a new architecture for agents that gives the control back to the
> user. The usual agent lives in a vendor's cloud, remembers there, and sends the
> whole context with every request. Outfall inverts the stack: a small model runs
> on your machine, answers first, and writes the only thing that ever reaches a
> frontier model — a brief, a task description rather than a transcript. A
> deterministic gate generalises paths, hosts and repo names and redacts
> credentials; the exact payload is written to a crossing record before the
> provider is called. Tool turns stay local: the agent loop belongs to your
> harness, so the router relays tools and executes nothing.
>
> It is measured, not asserted. 1,014 hermetic tests; a privacy corpus at 0/23
> leaks and 0/25 over-redactions; two real delegated runs where 432 of 4,574 and
> 643 of 3,085 characters crossed. And the number we are not proud of: the stock
> worker picks the right tool 37.5 % of the time against our own 80 % bar. We
> publish it, because the boundary is the claim and buyers should know exactly how
> far it goes.
>
> The second act is personalised intelligence, and it is why the boundary matters
> commercially. Every escalation is a candidate lesson — what the worker thought it
> could not do, what it asked, what came back, whether it worked. The decision
> record already records those candidates (signals and counts, never the text); the
> lessons store that turns them into training rows, and a worker tuned on the
> user's own conventions and codebase, are designed and not yet built. The
> flywheel is use → decisions → lessons → a better worker → fewer escalations. The
> unlock is falsifiable: a measured improvement on held-out tasks drawn from the
> user's own work, with the frontier never having seen the material that produced
> it.
>
> Business model: open source as distribution; a future paid edition is enterprise
> control — multi-user keys, approval before a crossing, policy, audit export —
> never the safety features. Pre-revenue, no external users yet. The next twelve
> weeks are three measurable outcomes: ten external installs that pass our
> clean-machine acceptance test, one design partner with a written requirement, and
> the worker measurement.

**[proven]** for the mechanism, the test counts, the corpus, the two runs and
37.5. **[hypothesis]** for the flywheel and the paid edition. The personalised
intelligence paragraph is publishable **only in this form** — see §12.

---

## 4. Why now?

> Three things are becoming true together. Small local models are good enough for
> routine work, so the default can be local instead of remote. Agents are becoming
> the interface to work — which means whoever holds the agent holds the context,
> the memory and the learning. And frontier spend plus data-residency pressure
> make "route everything to the vendor" a cost and compliance problem, not just a
> privacy one. The window is to own the layer before agent platforms lock in
> their own.

**[judgment]** — deliberately no market statistic. If the form demands a source,
say "our judgment from building and shipping the beta; we have not commissioned
research."

---

## 5. What is different? Why isn't this another AI router?

> The unit of egress. A router decides *where* traffic goes and forwards the
> assembled prompt. A DLP scrubs a prompt someone already chose. An agent lives in
> the vendor's cloud and accumulates the context there. Outfall moves authorship
> to the model that runs with you and makes the crossing a recorded event.
> Privacy here is topology, not a policy toggle: the model receiving the work is
> never the model that wrote it.

**[proven]** for the mechanism; **[judgment]** for the positioning.

**If pressed: "What stops a competitor copying this?"**
> The gate is copyable — it is deterministic code. What is not copyable in a
> quarter is the invariant held across the whole request path, with a suite that
> fails if it drifts, and the harness seam that lets the layer run *under* agents
> people already use instead of asking them to switch. The compounding part is the
> flywheel: every escalation is a candidate lesson kept locally, feeding a worker
> trained on the user's own work that the frontier never sees. That part is
> designed, not built — and it is the reason to start now.

**[hypothesis]** for the flywheel (lessons store not started); **[proven]** for
the invariant and the seam.

---

## 6. Traction — the honest version

> A working MIT-licensed beta, built and tested end to end: 1,014 hermetic tests,
> three wire surfaces (OpenAI Chat, OpenAI Responses, Anthropic), a dashboard and
> CLI, and a deterministic privacy gate with a 0/23 leak corpus. In real delegated
> runs, 432 of 4,574 characters crossed, and in a second run 643 of 3,085. We are
> pre-revenue with no external users yet — that is exactly the gap this program
> closes: ten external installs that pass our acceptance test, and one design
> partner with a written requirement.

**[proven]** — `uv run pytest -q` → 1014 passed; `docs/DEMO.md` §7; STATUS
§Verified. **Do not** convert the character counts into percentages, averages, or
savings.

**If they ask "any users?"** — "No external users yet. The beta is public in
source and the install path is being proven on clean machines now; our target is
ten installs that complete the demo. I would rather say zero than inflate it."

---

## 7. Business model

> Open source (MIT) as the distribution: developers adopt free, verify the claim
> themselves, and bring it into work. A future paid edition would be **enterprise
> control** — multi-user keys, approval before a crossing, policy administration,
> audit export for compliance. Safety is never the paid tier; it is why the
> product exists. No price is set, and we are pre-revenue.

**[judgment]** / **[hypothesis]** — explicitly labelled as a model, not a plan
with numbers. If they push for pricing: "We won't price before a design partner
tells us what the control is worth. The safety features will not be gated."

---

## 8. What is the biggest risk, and what would kill it?

> The worker. If a small local model cannot pick tools reliably, the boundary is
> still valuable but invisible in daily work, and we become a compliance purchase
> instead of a default. Our tool-choice number is 37.5 % against a bar we set at
> 80 %, and we publish both. The mitigation is a measured fine-tune on our own
> protocol plus the missing dataset rows for tool turns. The thing that kills it
> is a gate regression — so the gate is pinned at zero leaks and the suite is the
> release gate.

**[proven]** for both numbers and the corpus; **[judgment]** for the consequence.
Naming the weak number is the strongest move in the application — it is what
separates this from a deck.

---

## 9. Market — a method, not an invented number

**Do not write a TAM you cannot source.** If the form requires one, use this and
label it an estimate:

> We have not commissioned market research, so we are not quoting a TAM. Our
> sizing method is bottom-up: the number of developer teams that run an AI agent
> over regulated, client, or proprietary data — the segment that cannot simply
> route everything to a vendor — multiplied by a per-seat control price. Our
> wedge is narrower and measurable first: developers already running a local model
> and an agent harness. They self-identify, install in an afternoon, and can
> verify the claim without trusting us.

**[hypothesis]**. `«FILL»` if the form demands a figure: insert the source you
verified, and keep the sentence "we sized this top-down from «source»; our own
bottom-up check is «method»."

**Never:** "the AI market is $X billion, so we only need 1 %."

---

## 10. Why you / why this team?

`«FILL»` — I will not write this. What I can give you is the evidence to put in
it: one person shipped a working product to this depth — 87 source files, 1,014
tests, three wire protocols, a deterministic gate with a measured corpus, a
dashboard, a CLI, a training path, and a release pipeline — and wrote down what
failed along the way (`docs/FAILURES.md`). If the team is one person, say so and
say what the first hire is. Do not imply a team that does not exist.

**The honest frame if solo:** "Solo founder, technical, shipping since «date».
The risk is bandwidth, not capability; the first hire is «role»."

---

## 11. What will you do with the program?

> Three measurable outcomes, no new features. (1) Ten external installs that pass
> our five-step clean-machine acceptance test. (2) One design partner with a
> written requirement for approval-before-crossing. (3) The worker measurement —
> a scored adapter that either clears our 80 % tool-choice bar or tells us to
> reposition the product around the boundary.

**[judgment]**. This is a strong answer because every item is falsifiable in
twelve weeks.

---

## 12. Do not say — binding for this application

- No "your data never leaves your machine" — a brief crosses.
- No "personalized intelligence", "learns your work", "trained on your data" in
  the present tense. **The only permitted form** is §3a's: name it as the second
  act, say what exists ("the decision record logs candidates; signals and counts,
  never the text"), say what does not ("the lessons store and a tuned worker are
  designed, not built"), and give the falsifiable unlock ("a measured improvement
  on held-out tasks, with the frontier never having seen the material"). Any
  sentence that implies it ships today is out.
- No "80 %", "tuned", "fine-tuned", "benchmark", "state of the art".
- No "saves 90 %", "% cheaper", or any cost saving.
- No user counts, waitlists, logos, "trusted by", revenue, or design partners.
- No "enterprise-ready", "production-grade", "1.0".
- No TAM, market-growth figure, or "1 % of a $X market".
- No claim of being a model, a chatbot, or an agent framework.
- No invented team, advisor, or affiliation.

---

## 13. The six questions a reviewer will ask

| Question | Answer |
|---|---|
| "Why won't OpenAI/Anthropic just do this?" | They are the destination. A control point that treats them as interchangeable is against their interest, and it has to run on the customer's machine. |
| "Isn't this a feature, not a company?" | A feature of what? Every agent platform would have to rebuild its request path around authorship, a ledger and local tool relay. That is a layer, and layers get adopted under many products. |
| "Who pays?" | Not the individual developer. The eventual payer is the platform or security owner who must approve outbound AI traffic; today that buyer does not exist as a self-serve motion, which is why we are pre-revenue. |
| "Why is the worker so weak?" | Because it is a stock small model. The boundary does not depend on it; the tool loop does. That is the next measured bet, not a hidden one. |
| "What's the wedge?" | Developers already running a local model and a harness. They can install and verify in an afternoon, and they produce the reference stories for the security buyer. |
| "What's the 12-month picture if it works?" | A layer under several harnesses with a worker tuned on the customer's own work, so frontier calls fall for reasons the customer can see. If it does not work, a compliance product with a strong ledger. |

---

## 14. Numbers you may quote, and their source

| Number | Source | Caveat |
|---|---|---|
| 1,014 tests, hermetic | `uv run pytest -q` (2026-11-28: `1014 passed in 59.49s`) | suite is hermetic — no network, no daemon |
| 0/23 leaks, 0/25 over-redactions, 0/4 tool-schema leaks | STATUS §Verified; `privacy_corpus_test.py` | a corpus result, not a guarantee |
| 432 of 4,574 chars crossed | `docs/DEMO.md` §7, 2026-10-28 | one run; character ratio |
| 643 of 3,085 chars crossed | `docs/DEMO.md` §7, 2026-11-10 | one run; a different task |
| 37.5 % tool choice vs > 80 % bar | STATUS §The two numbers | stock model, no adapter |
| 87 source files, MIT, four dependencies | `python/`, `pyproject.toml` | — |

---

## 15. What I still need from you

1. The program's **exact prompts and word limits** — this bank covers the ten
   standard ones; a custom prompt may want a different cut.
2. **Team facts** for §10, and whether you are solo.
3. **Incorporation / location / stage** if the form asks.
4. Whether the form **requires a TAM figure** — if yes, §9 needs a source you
   verified, not a number I made up.
5. The **program name and cohort dates**, if the answer to §11 should reference
   them.

---

*The application's job is not to sound bigger than the product. It is to make a
reviewer believe the next twelve weeks are already planned. Everything above is
written for that.*
