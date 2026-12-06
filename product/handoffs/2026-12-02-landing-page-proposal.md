# Landing page proposal — outfall.operivora.com

**2026-12-02. Owner: Product Designer. For the site team and the lead.**
Reviewed: the live page as served today. Text only. Visual design is not in scope
here and does not need to change.

---

## 1. Verdict

**Keep the craft, keep the hero, replace the argument.**

The page reads well. The hero line is right. The "one task, start to finish"
device is the best thing on the site. The measured block is honest about its
sample. The waitlist is correctly invite only.

What is missing is the reason to care beyond features. The page currently sells
three benefits: your data, your model, your bill. Those are outcomes of the
architecture, not the architecture. It never says what is actually being
inverted, and it never mentions the second rule, which is the most ownable idea
we have.

And five lines state things that are not true, or not built. Those come first.

---

## 2. The five lines that have to change

| # | Live line | Why it fails | Replace with |
|---|---|---|---|
| 1 | "Your documents, code and customer records never leave your machine. Nothing becomes raw material for someone else's model." | False as written. A brief leaves. A document can be attached under the material tier. This is the exact claim a reviewer checks | "Your conversation never leaves. The frontier gets a brief your own model wrote, cleaned by fixed rules, and recorded before it goes. A document travels only if you attach it, under a cap." |
| 2 | "A small worker runs on your machine, learns your work, and borrows frontier power only when needed." | "Learns your work" present tense. No lessons store, no tuned worker | "A small worker runs on your machine, answers first, and writes the brief the frontier receives. It is built to learn your work. Today it holds the boundary." |
| 3 | "The worker runs where you run and learns your domain, your shorthand and your corrections." | Same tense problem, in the most prominent card | "The worker is yours to train. The lessons, the notes and the tuned model live on your machine, and you can read, export, or delete them." |
| 4 | "In one measured hard task, more than 90% of the work ran on the machine." | The measurement is characters in one task, not "work". DEMO says character ratio, not a savings or workload share | "In one measured hard task, 432 of 4,574 characters crossed. The rest stayed on the machine." |
| 5 | "one brief · 180 tokens · $0.004", "$0.02 cap", "90 units local / 9 units" | Invented precision. The page says illustrative once, but the numbers read as measured, on a page whose entire value is that numbers are real | Either remove the figures, or label the whole block: "scenario, not a measurement". Keep only real figures: 432 of 4,574 characters, and 0 bytes from private work |

**Also cut or relabel before launch**

- "Anything outbound can require approval", "Caps per team": not built. Move the
  whole "For teams" block to a single roadmap line, or remove it.
- "Claude Code · Cursor": not tested integrations. We test three wire formats.
  Say "any tool that speaks OpenAI or Anthropic", and name the harness we tested.
- "It learns. The bill shrinks.": direction, not measurement. Keep only with the
  "illustrative direction" label already present, and drop the chart's implied
  numbers.
- "No telemetry": true of the product. Verify the site too before repeating it in
  the footer.

---

## 3. The argument the page is missing

Three sections, in this order, before any feature card.

### 3.1 The problem

> **Every request is a gift.**
>
> Your code. Your customers. Your corrections. Your taste. It lands on someone
> else's server, and the model that learns from it is not yours. You get an
> answer. They get a better model. The relationship compounds in their favor.
>
> This is not a privacy problem. It is an ownership problem.

### 3.2 The inversion

Keep the three card layout. Replace the content.

| Card | Headline | Body |
|---|---|---|
| 1 | **Own the agent.** | The loop and the memory live with you, in the tools you already use, not in a vendor's cloud. |
| 2 | **Own what it knows.** | Everything the worker learns is readable, exportable, and deletable. A model that remembers you should be a model you can audit. |
| 3 | **Borrow the frontier.** | The biggest models are called like a specialist, for the task, never for the relationship. |

Under the cards, the line that carries the whole page:

> **Personalization and surveillance differ by one thing: who can read the memory.**

### 3.3 The two rules

> **The model that holds your context is never the model that receives it.**
>
> Your worker answers first. When the work needs more, it writes the brief. That
> brief, and only that brief, goes to the frontier. Fixed rules clean it. The
> record is written before it leaves.

> **No model knows more about you than you do.**
>
> Everything the worker learns lives on your machine, in a form you can read,
> export, and delete. If it cannot be shown to you, it does not get kept.

If you add one thing to the page this week, add the second rule. It is the only
claim in this category that a competitor cannot copy without rebuilding their
storage model.

---

## 4. Proposed section order

| # | Section | Action |
|---|---|---|
| 1 | Hero | keep the line, replace the sub line (§2 row 2) |
| 2 | **The problem** | **new** (§3.1) |
| 3 | **The inversion, three cards** | replace the current three benefit cards (§3.2) |
| 4 | **The two rules** | **new** (§3.3) |
| 5 | One task, start to finish | keep the device, relabel the numbers (§2 row 5) |
| 6 | What actually left (measured) | keep, fix the wording (§2 row 4) |
| 7 | **What it knows (memory ledger)** | **new**, the screen that makes rule two real |
| 8 | It learns, the bill shrinks | keep as labelled direction, place after the memory ledger |
| 9 | Why now: intelligence is moving to the edge | **new**, four lines, no chart |
| 10 | Integrations | replace logos with three wire formats (§2) |
| 11 | For teams | cut, or one roadmap line |
| 12 | FAQ | keep, fix four answers |
| 13 | Waitlist | keep |

**Why the memory ledger sits before the cost section:** the cost story is a
consequence, the memory story is the product. A reader who does not believe the
second rule will not believe the bill shrinks.

---

## 5. The one screen the page needs: "What it knows"

A simple list, not a dashboard. Every row is one thing the worker learned, in
plain language, with three actions.

```text
What your worker knows
3 notes · 1 preference · 0 lessons promoted

  your test suite runs with pnpm, not npm          [read] [export] [delete]
  the checkout retry closes over the cart id       [read] [export] [delete]
  you prefer patches over rewrites                 [read] [export] [delete]

Nothing leaves this page. Delete removes it from the model's training set.
```

Copy around it:

> **Everything it learns is something you can read.**
>
> Your notes, your corrections, your preferences. One screen, in plain words,
> with export and delete. If the model cannot show you what it learned, it does
> not get to keep it.

This is the answer to every personalization objection, and it is the screen that
makes "own your intelligence" literal instead of rhetorical. It does not exist
yet. That is the point of showing it: it is the next 95 percent, stated as a
product promise.

---

## 6. Keeping the case study honest

The "flaky test" walkthrough is the strongest narrative on the page. Keep the
format. Change three things:

1. Label it at the top, not in small print: **"A walkthrough. The turn is
   illustrative; the boundary it shows is the shipped one."**
2. Remove the token and dollar figures. They are the only invented numbers on the
   page, and they are the easiest thing to fact check.
3. Let the "stayed" column carry real facts: "three files, two earlier fixes, the
   whole conversation" is good. Keep it.

If you want one real number in that block, use the measured one: 432 of 4,574
characters crossed. It is less cinematic and more persuasive.

---

## 7. FAQ fixes

| Question | Fix |
|---|---|
| "What actually leaves my machine?" | three tiers, plain: conversation never; the brief yes, after rules; a document only if you attach it, capped |
| "Does it save money?" | "It can, because ordinary work runs locally and costs nothing. We have not published a savings figure. The measured run kept 432 of 4,574 characters local, which is not a bill." |
| "Does it work offline?" | "Yes. With no provider configured it answers locally and says so. Delegation stops existing in that mode." |
| "Is Outfall available yet?" | keep. It is accurate and it sets expectations |

---

## 8. Why now, four lines

Add between the cost section and integrations:

> **Intelligence is moving to the edge.**
>
> Small models are good enough for a large share of work. A 16 GB machine can
> run one and fine tune it. And the world is short on the hardware centralized AI
> depends on: GPUs, memory, power, datacenters.
>
> The agent should live where the compute is going.

No chart. No projection. Four sentences.

---

## 9. Small things

- **Nav:** "Outcomes" and "In practice" are vague. `Why` · `How it works` ·
  `What it knows` · `FAQ` · Join beta.
- **Title and description:** `Outfall. Own your agent. Borrow the frontier.` and a
  150 character description carrying the two rules, not the features.
- **"DARK" toggle** in the nav reads like a label, not a control. If it is a
  theme switch, label it as such.
- **Footer:** "No telemetry" is a good line. Verify it for the site, then keep it.
- **The hero has two CTAs.** Keep both: "Join the private beta" and "See it work".
  They serve different readers.

---

## 10. What I need from you before this is final

1. **Is the 6:04 walkthrough real?** The page says uncut, recorded on a MacBook,
   no cuts. If it is real it is the best asset on the site and the page should
   lead with it. If it is not, the caption has to change today.
2. **Does the site use analytics?** "No telemetry" is a claim about the product
   and the page. Confirm both before repeating it.
3. **The email form:** where do the addresses go, and is there a privacy line?
4. **The memory ledger:** is it acceptable to show a screen that does not exist
   yet, clearly labelled as what comes next? My recommendation is yes, because it
   is the product promise, but it is your call.

---

## 11. The order of work

1. **Today:** fix the five lines in §2. That is a copy pass, not a redesign.
2. **This week:** add the problem, the inversion cards, and the two rules.
3. **Then:** the memory ledger section, the why now band, the FAQ fixes.
4. **Before any paid traffic:** cut or relabel the team controls, the integration
   logos, and every invented figure.

The visual design can stay exactly as it is. This is a thesis and claims pass.
