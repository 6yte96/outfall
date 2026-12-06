# Outfall landing page handoff

**2026-12-02. From the Product Designer to the `outfall-site` team.**
This file is the whole public argument: the story, the review of the live page,
and the copy to ship. Visual design is yours and does not need to change.

There is **no timeline in this document**. Ship when the copy is right, and not
before the blocking fixes in §4.

---

## 0. How to use this

- §1 to §3 is the argument. Read it once, then write.
- §4 is the five lines on the live page that cannot stay.
- §5 is the page, section by section, with final copy.
- §6 is the rules that keep it honest. §7 is what we still need from you.
- §8 is the definition of done.

Source of truth for claims: `docs/STATUS.md` and `docs/DEMO.md` in the Outfall
repo. If a number is not there, it does not go on the page.

---

## 1. The story

Every company using AI is producing a second asset it does not book: the context.
The code, the customers, the corrections, the internal shorthand, the taste of the
people who do the work. That context is what makes an AI useful, and it is the
only thing that compounds.

Today it accumulates on someone else's servers. You get an answer. They get a
better model. The relationship compounds in their favor, and you cannot audit it.

This is not a privacy problem. Privacy is the symptom. The problem is ownership:
the intelligence built on your work is being built on the wrong side of the line.

**Why now.** Three curves are crossing. Small models are good enough for a large
share of work. A 16 GB machine can run one and fine tune it. And the world is
short on the hardware that centralized AI depends on: GPUs, memory, power,
datacenters. Sending every thought to a cluster is becoming the expensive path.
Intelligence is moving to the edge, and the agent should move with it.

**The inversion.** Five layers, rebuilt.

| The AI stack today | Outfall |
|---|---|
| the agent lives in the vendor's cloud | the agent lives with you |
| the memory accumulates on their side | the memory stays on your machine |
| one model learns from everyone | a model that learns from you |
| your data is the vendor's moat | your data is your asset |
| the model's memory is a black box | what it knows about you is readable and deletable |
| the frontier is where the work lives | the frontier is borrowed compute |

---

## 2. The two rules

These are the architecture. The page must make them legible, because they are the
only claims in this category a competitor cannot copy without rebuilding their
storage model.

**First rule. The model that holds your context is never the model that receives
it.**

The worker answers first. When the work needs more, it writes the brief. That
brief, and only that brief, goes to the frontier. Fixed rules clean it. The
record is written before it leaves.

**Second rule. No model knows more about you than you do.**

Everything the worker learns lives on your machine, in a form you can read,
export, and delete. If it cannot be shown to you, it does not get kept.

The line that makes it ownable:

> **Personalization and surveillance differ by one thing: who can read the memory.**

---

## 3. What is built, and what is promised

The prototype is roughly 5 percent of the product, and it is the right 5 percent.
The invariant, the gate, the record, the local tool relay and the harness seam
are built and tested. The training pipeline exists end to end.

What is not built is the compounding: the lessons store, the tuned worker, the
model that sounds like the team.

So the page uses two tenses, and never mixes them:

- **Present tense** for the boundary, the record, the local answer, the harness
  seam, and the test numbers.
- **Future tense, with the mechanism** for learning, personalization, and frontier
  performance. Never a date. Never a score.

This is not modesty. A promise in the present tense is a claim a reviewer can
check, and the check will fail. A promise in the future tense with a mechanism is
a direction, and nobody can falsify a direction.

---

## 4. The live page: five blocking fixes

These are on the page today. Each one is either false or not built.

| # | Live line | Why it fails | Replace with |
|---|---|---|---|
| 1 | "Your documents, code and customer records never leave your machine. Nothing becomes raw material for someone else's model." | False. The router attaches a thin slice of material under the brief when the brief points at it, capped at a quarter of the task and 4,000 characters. A document can leave | "Your conversation never leaves. The frontier gets a brief your own model wrote, and a capped slice of a document only when the task needs it. Everything is cleaned and recorded before it goes." |
| 2 | "A small worker runs on your machine, learns your work, and borrows frontier power only when needed." | "Learns your work" is present tense. No lessons store, no tuned worker | "A small worker runs on your machine, answers first, and writes what reaches the frontier: a brief, never your conversation. It is built to learn your work." |
| 3 | "The worker runs where you run and learns your domain, your shorthand and your corrections." | Same tense problem, in the most prominent card | "The worker is yours to train. The lessons, the notes and the tuned model live on your machine, and you can read, export, or delete them." |
| 4 | "In one measured hard task, more than 90% of the work ran on the machine." | The measurement is characters in one task, not work share. The demo doc says character ratio, not savings | "In one measured hard task, 432 of 4,574 characters crossed. The rest stayed on the machine." |
| 5 | "one brief · 180 tokens · $0.004", "$0.02 cap", "90 units local / 9 units" | Invented precision. The block says illustrative once, but the figures read as measured, on a page whose whole value is real numbers | Remove the figures. Keep real ones only: 432 of 4,574 characters, and 0 bytes from private work. If a cap is shown, say "a cap you set", with no number |

**Also cut or relabel before any traffic**

- **"For teams"**: approval before a send and per-team caps are not built. Cut the
  block, or reduce it to one roadmap line with no feature list.
- **"Claude Code · Cursor"**: not tested integrations. We test three wire formats.
  Say "any tool that speaks OpenAI or Anthropic", and name the harness we tested.
- **"It learns. The bill shrinks."**: direction, not measurement. Keep it only
  with the illustrative label, and remove the implied figures from the chart.
- **"No telemetry"**: true of the product. Confirm it for the site before
  repeating it in the footer.

---

## 5. The page, section by section

### 5.1 Hero

> # Own the agent.
> Borrow the frontier.
>
> A model on your machine answers first and writes what reaches the frontier: a
> brief, never your conversation. Fixed rules clean it. The record is written
> before it leaves.

Two actions, keep both: **Join the private beta**, **See it work**.

### 5.2 The problem (new)

> **Every request is a gift.**
>
> Your code. Your customers. Your corrections. Your taste. It lands on someone
> else's servers, and the model that learns from it is not yours. You get an
> answer. They get a better model. The relationship compounds in their favor.
>
> This is not a privacy problem. It is an ownership problem.

### 5.3 The inversion (replace the three current cards)

| Card | Headline | Body |
|---|---|---|
| 1 | **Own the agent.** | The loop and the memory live with you, in the tools you already use, not in a vendor's cloud. |
| 2 | **Own what it knows.** | Everything the worker learns is readable, exportable, and deletable. A model that remembers you should be a model you can audit. |
| 3 | **Borrow the frontier.** | The biggest models are called like a specialist, for the task, never for the relationship. |

Under the cards:

> **Personalization and surveillance differ by one thing: who can read the memory.**

### 5.4 The two rules (new)

> **The model that holds your context is never the model that receives it.**
>
> Your worker answers first. When the work needs more, it writes the brief. That
> brief goes to the frontier. Fixed rules clean it. The record is written before
> it leaves.

> **No model knows more about you than you do.**
>
> Everything the worker learns lives on your machine, in a form you can read,
> export, and delete. If it cannot be shown to you, it does not get kept.

Then the table. This is the precise version:

| What | Leaves? |
|---|---|
| **Your conversation** | **Never.** Not on a chat turn, not while your tool works through steps. |
| **The brief your model writes** | **Yes**, after fixed rules remove names, paths, addresses and passwords. |
| **A thin slice of a document the task needs** | **Attached automatically** when the brief points at it, capped at a quarter of the task and 4,000 characters, and cleaned. |

> Mark something private and it is handled on your computer or not at all.

**Note for the team:** an earlier draft said a document travels only if the user
allows it. That is wrong. The router attaches the slice itself when the brief
points at material. The page must not say "never leaves".

### 5.5 One task, start to finish (keep the device)

The flaky test walkthrough is the best narrative on the page. Keep the format and
change three things:

1. Label it at the top, not in small print: **"A walkthrough. The turn is
   illustrative; the boundary it shows is the shipped one."**
2. Remove the token and dollar figures. They are the only invented numbers on the
   page and the easiest thing to fact check.
3. Keep the "stayed" column as facts: three files, two earlier fixes, the whole
   conversation. Keep "left" as: one brief.

### 5.6 What actually left (keep, fix the wording)

> **Most of it never leaves.**
>
> In one measured hard task, 432 of 4,574 characters crossed. The rest stayed on
> the machine. Private work sent nothing at all.

Three small facts, all true:

- **0 bytes** from private work.
- **No AI bill** for ordinary work.
- **One brief** on the wire for the task above.

### 5.7 What it knows (new, the screen that makes rule two real)

A plain list. Not a dashboard.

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

It does not exist yet. Show it as what comes next, labelled. It is the product
promise, and it is the answer to every personalization objection.

### 5.8 Why now (new, four lines)

> **Intelligence is moving to the edge.**
>
> Small models are good enough for a large share of work. A 16 GB machine can run
> one and fine tune it. And the world is short on the hardware centralized AI
> depends on: GPUs, memory, power, datacenters.
>
> The agent should live where the compute is going.

No chart. No projection.

### 5.9 Integrations (replace the logos)

> **Any tool that speaks OpenAI or Anthropic can use it without a rewrite.**
>
> Three wire formats: OpenAI Chat, OpenAI Responses, Anthropic Messages. Tested
> with pi.

Do not show Claude Code or Cursor as tested integrations. Do not show a logo wall.

### 5.10 For teams

Cut it. Approval before a send, per-team policy and per-team caps are not built.
If the section must exist, one line: **"Team controls are the next thing to
build, not something the beta does."**

### 5.11 FAQ (keep, fix four answers)

| Question | Answer |
|---|---|
| Is Outfall available yet? | Keep the current answer. It is accurate. |
| What actually leaves my machine? | Use the three-row table from §5.4. |
| What is a task brief? | "A short description of the problem, written for a model that cannot see your machine. What to produce, what is going wrong, what a good answer looks like. Not your files. Not your chat." |
| Does it save money? | "It can, because ordinary work runs locally and costs nothing. We have not published a savings figure. The measured run kept 432 of 4,574 characters local, which is not a bill." |
| Does it work offline? | "Yes. With no provider configured it answers locally and says so. Delegation stops existing in that mode." |

### 5.12 Close and waitlist

> ## Be first to own your intelligence.
>
> Join the waitlist. Setup details arrive with the first invite.

> **Free and open source when it ships. No account to cancel. No cut of your AI bill.**

Keep the invite-only status line. Do not add a pricing page.

---

## 6. The rules

1. **No dashes in body copy.** Commas, colons, full stops. It changes the rhythm
   and it is the voice the story was written in.
2. **Three technical words, defined once:** worker (the small model on your
   machine), brief (the short task it writes), frontier (the biggest models,
   borrowed). Never use one before it is defined on the page.
3. **No invented numbers.** Only 432 of 4,574 characters, 643 of 3,085 characters,
   0 bytes from private work, 1,014 tests, 23 known leak cases at zero.
4. **Two tenses.** Present for what exists. Future plus mechanism for what does
   not. No dates.
5. **Illustrative means labelled at the block level,** not in small print.
6. **No customer, logo, count, funding, advisor, or benchmark.**
7. **Never "never leaves"**, never "matches the frontier" in the present, never
   "learns your work" in the present.

---

## 7. What we need from you

1. **The walkthrough is real.** `public/outfall-chat-web.mp4` exists with a
   poster. Confirm it is the uncut take the caption claims. If it is, keep the
   caption and consider leading with it.
2. **Analytics.** Does the site load any analytics? "No telemetry" is a claim
   about the product and the page. Confirm both before repeating it.
3. **The form.** Where do the addresses go, and is there a privacy line under the
   input?
4. **The memory ledger.** Is it acceptable to show a labelled screen that does
   not exist yet? Recommended: yes, because it is the promise. Your call.
5. **The OG image** (`public/og.png`) should carry the hero line, not an old
   brand mark.

---

## 8. Definition of done

- [ ] The five blocking lines in §4 are gone
- [ ] The problem section exists and is above the feature cards
- [ ] The three cards are the inversion, not the benefits
- [ ] The two rules are on the page, including the memory rule
- [ ] The what-leaves table includes the attached document slice
- [ ] Every figure on the page is in §6 rule 3
- [ ] The walkthrough is labelled and has no invented cost
- [ ] "What it knows" exists, labelled as what comes next
- [ ] Integrations are formats, not logos
- [ ] The team block is cut or reduced to one line
- [ ] No dashes in body copy
- [ ] No "never leaves", no present-tense learning, no benchmark
- [ ] The FAQ's money answer matches §5.11
- [ ] Title, description, canonical, OG and sitemap updated

---

*The page's whole argument is one sentence: your AI can be useful without the
work becoming someone else's. Every section either supports that sentence or is
marketing for something we do not have.*
