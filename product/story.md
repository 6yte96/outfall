# The inversion

**Outfall, in one page. 2026-12-02. Owner: Product Designer.**
The canonical story. The website, the application, and the pitch cut from this
file. Present tense for what exists, future tense for what it becomes. No dashes.

---

## 1. The most valuable thing you are building is not your product

Every company using AI is producing a second asset it does not book: the context.
The code, the customers, the corrections, the internal shorthand, the taste of the
people who do the work. That context is what makes an AI useful. It is also the
only thing that compounds.

Today it accumulates on someone else's servers. You get an answer. They get a
better model. The relationship compounds in their favor, and you cannot audit it.

This is not a privacy problem. Privacy is the symptom. The problem is ownership:
the intelligence built on your work is being built on the wrong side of the line.

---

## 2. Why now

Three curves are crossing.

**Small models are good enough for a large share of work.** Not all of it. The
everyday question, the first draft, the summary, the routine analysis. That is a
large share of requests, and it does not need a datacenter.

**The hardware is already in your hands.** A 16 GB machine can run a capable model
and fine tune it. Two years ago that was a research demo. Today it is a laptop.

**The world is short on the hardware that centralized AI depends on.** GPUs,
memory, power, datacenter capacity. Sending every thought to a cluster is becoming
the expensive path, not the cheap one. Centralized inference won the last decade
because compute was centralized. That is changing.

Put together: the architecture that was impossible in 2023 is the economically
correct one now. Millions of small models that know one person's work, borrowing
the giant only when they must.

---

## 3. The inversion

| The AI stack today | Outfall |
|---|---|
| the agent lives in the vendor's cloud | the agent lives with you |
| the memory accumulates on their side | the memory stays on your machine |
| one model learns from everyone | a model that learns from you |
| your data is the vendor's moat | your data is your asset |
| the model's memory is a black box | what it knows about you is readable and deletable |
| the frontier is where the work lives | the frontier is borrowed compute |

Five layers, inverted. That is the wheel we are rebuilding.

---

## 4. The two rules that make it safe

**First rule. The model that holds your context is never the model that receives
it.**

A small worker runs on your machine, holds your work, and answers first. When a
task needs more, the worker writes the brief. That brief, and only that brief,
goes to the frontier. Fixed rules clean it. The record is written before it
leaves.

**Second rule. No model knows more about you than you do.**

Everything the worker learns lives on your machine, in a form you can read,
export, and delete. If it cannot be shown to you, it does not get kept. A model
that remembers you should be a model you can audit. Otherwise the intelligence is
not yours, it is a profile of you being held somewhere you cannot see.

These are the load bearing walls. Without the first, keeping your work on your
own machine is a risk. Without the second, keeping it there is pointless. With
both, the local model can hold everything, learn from it, and still borrow power
without ever becoming a black box.

---

## 5. Personalized intelligence, without the lie of averages

Personalization today is an average. A vendor's model learns from everyone, and
you get the mean. Your conventions, your customers, your corrections are not in
the weights. They sit in a prompt you retype every day.

The flywheel we are building is different:

**use, decide, keep a lesson, train, need the frontier less.**

Every escalation is a candidate lesson: what the worker could not do, what it
asked, what came back, whether it worked. Kept locally. Curated, never a
transcript dump. Trained on your hardware. The model you end up with is a
reflection of how you work, and it belongs to you.

The economics invert with it. Today the data advantage accrues to the platform
that sees the most users. In this architecture it accrues to the person who
produced the data.

And the test is simple. Read it. Export it. Delete it. The difference between
personalization and surveillance is one thing: who can read the memory.

---

## 6. We are not chasing a benchmark

A benchmark measures one model against a public test. It cannot measure whether
the model knows your codebase, your customers, your shorthand. The moment the
model is yours, the only benchmark that matters is your work.

So we do not compete on the leaderboard. We compete on the boundary and on the
compounding. The frontier can keep winning public tests. It should. That is what
it is for. Our job is to make sure it never owns the thing that makes you good.

---

## 7. Where we are

We are 5 percent in, and it is the right 5 percent.

The invariant is built and tested: the worker authors what leaves, the rules are
deterministic, the record is written first, tool turns stay local, the harness
seam works across three wire formats. The training pipeline exists end to end:
dataset, trainer, export, evaluation.

What is not built is the compounding: the lessons store, the tuned worker, the
model that sounds like your team. That is the 95 percent in front of us, and it is
why the 5 percent mattered.

A cathedral starts with the arch. Everything else hangs off it.

---

## 8. What this becomes

A worker on every machine, trained on the work that never leaves it. A frontier
called like a specialist, not lived in like a landlord. A record for every send,
so the person who has to approve it can say yes.

That is not a feature set. It is where the intelligence lives.

**Own the agent. Borrow the frontier.**

---

## 9. The three lines that carry the story

| Where | Line |
|---|---|
| Hero | **Own the agent. Borrow the frontier.** |
| The problem | **You get the answer. They keep the compounding.** |
| The position | **The model can be replaced. The boundary cannot.** |
| The flywheel | **The data advantage should accrue to the person who produced the data.** |
| The memory rule | **Personalization and surveillance differ by one thing: who can read the memory.** |
| The close | **Not a feature set. Where the intelligence lives.** |

---

## 10. What this story may not say

The ambition is allowed. The numbers are not.

- Not "matches the frontier". Only "building toward frontier performance", with
  the mechanism, and no date.
- Not "learns your work" in the present tense. "Is trained to" or "will learn".
- Not "never leaves your machine". A brief does leave.
- No benchmark, score, leaderboard, or comparison.
- No customer, logo, user count, funding, or advisor.
- No date for the tuned worker, the lessons store, or any of the 95 percent.

Everything in this file is a stance, a mechanism, or a plan. None of it is a
measured claim, and none of it needs to be. The measured claims live in
`docs/STATUS.md`, the release brief, and the trust page.
