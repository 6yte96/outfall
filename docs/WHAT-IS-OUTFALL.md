# Outfall

## Own your intelligence.

Every person and every company is about to have an AI agent. The real question
is who owns it.

Today, using AI means renting intelligence. You send your work — your documents,
your code, your customer data, your questions — to a model that lives in someone
else's cloud. The answer comes back. The understanding stays there.

Outfall is built on a different idea: **the agent should live with you.** Your
data should stay yours. Your model should learn from your work and grow with you.
And when a task genuinely needs more power, you should be able to borrow the best
frontier model in the world without handing it the keys to your business.

> **Outfall is a local-first AI agent layer. A small AI model that runs with you —
> the worker — handles your requests first. It answers what it can, takes a
> teacher's procedure when you ask for one, and writes a brief when the work
> needs a frontier model. You decide what may leave. Everything that does leave
> is recorded. The direction is that the worker learns your work — locally, as an
> asset you own — and needs the frontier less.**

### The words in this page

| word | what it means here |
|---|---|
| **Agent** | An AI system that can do work on your behalf: answer, use tools, remember context, and complete a task. |
| **Worker** | The small AI model that runs with you and gets the first attempt. |
| **Frontier model** | The most capable remote AI models available — powerful, expensive, and operated by someone else. |
| **Brief** | The worker's description of a problem, written for a model that cannot see your machine. |
| **Private** | A request that is handled locally or not at all. |

---

## Why this matters now

Three things are becoming true at the same time.

**Local models are good enough for most work.** The everyday questions, the
first drafts, the summaries, the routine analysis, the small decisions — a model
that runs on your own machine can now handle a large share of them. It does not
need to be the smartest model in the world to be useful. It needs to be yours.

**Frontier models are extraordinary, expensive, and see too much.** They are the
best reasoning available, and they should be used for the work that truly needs
them. But sending every request to one is like hiring a specialist to answer
every email. It costs too much, and it teaches the specialist more about your
business than it teaches you.

**Agents are becoming the interface to work.** Soon, most software will be
driven by an agent that knows your context, remembers your preferences, and acts
on your behalf. If that agent lives in someone else's cloud, then someone else
owns the relationship with your work. They accumulate the memory. They see the
patterns. They keep the intelligence.

Outfall is a bet that the future should go the other way: **millions of owned
agents, borrowing frontier capability when it helps, instead of a few clouds
owning everyone's working memory.**

---

## What Outfall is

Outfall sits between you and the AI models you use. It is not another chatbot. It
is the layer that decides who handles each request, what that request is allowed
to contain, and what record is kept.

A small model — the **worker** — runs with you and gets the first attempt. If it
can answer, it answers. Nothing leaves your machine.

When you ask for a procedure, the worker asks a frontier model for guidance,
receives one, and keeps it as a local note so the same request is answered on
your machine next time. The frontier provided instruction, not labour. Your
actual task stayed with you.

If the work genuinely needs frontier capability, the worker writes a **brief**: a
clear description of the problem, written for a model that cannot see your
machine. That brief — not your files, not your conversation, not your
repository — is what leaves the machine. The frontier model returns the work; you
and your own tools apply it. The frontier never gets a way to act on your machine.

And if you mark something **private**, it does not leave the machine at all. Not
for a hard question, not for a tool call, not even if the worker fails.

This is the whole shape of the product:

| what you need | who does the work | what leaves |
|---|---|---|
| an ordinary answer | the worker, locally | nothing |
| help with *how*, when you ask for it | a frontier teacher gives a procedure; the worker answers with it | the goal, not the task |
| hard reasoning or a difficult piece of work | the worker writes the brief; a frontier specialist executes it | the brief, and only the brief |
| private work | the worker, locally | nothing |
| work with tools | the worker picks the tool; your own software runs it | nothing from the conversation — at most a worker-written plan brief, if you allow it |

---

## What it does

**Answers locally first.** The worker is the default, not the fallback. An
ordinary request never leaves the machine, so it costs nothing and exposes
nothing; only work that genuinely needs the frontier is paid for.

**Asks for guidance when you ask it to.** Not every problem needs a stronger
model to do the work. Sometimes it needs a better idea. You can ask the worker to
get a procedure from a frontier model; it keeps that procedure locally and
answers with it. (Today this is a request you make, not something the worker
decides on its own.)

**Writes a brief when the work needs more.** A frontier model is at its best
when it gets a clear, self-contained task. Outfall makes the worker write that
task — what to produce, what is going wrong, what a good result looks like —
without the names, paths, and details that describe your machine.

**Keeps private work private.** A private request is handled locally or not at
all. There is no "send it anyway" path.

**Keeps tool work local.** When you use a coding assistant or another agent tool,
the tool calls run on your machine. The frontier model never sees your
repository, your terminal, or your files.

**Works with more than one AI company.** You can use one AI company or several.
Outfall orders the available options by fit for the task, switches when one is
down, respects your spending limits, and caps what a task is allowed to cost.

**Shows you the receipt.** Before anything leaves, Outfall records exactly what
is about to go out, which model will receive it, and why. Afterward, it records
what came back. You do not have to trust a promise; you can read the record.

**Grows with you.** The worker is designed to be trained on the work you choose
to keep local: your domain, your language, your conventions, the kind of work you
repeatedly ask for. The training path exists; a scored, tuned worker is the next
milestone. The direction is that the more you use it, the less often it needs the
frontier.

---

## The outcomes

### 1. You own your data

Your documents, code, customer records, and questions stay on your machine by
default. They are not the raw material for someone else's model. When something
does leave, it is because you chose to let it leave, and there is a record of
what it was.

### 2. You choose what you share

The rule is explicit. A private task never leaves the machine. A hard task
leaves as a brief, not as your conversation. A task that needs a document can
carry a thin slice of that document, under a hard limit, and only after the
sensitive details have been removed. You are not choosing between "share
everything" and "get no help."

### 3. You build and own intelligence on your data

The worker is yours. It runs on your machine, or on a machine you control. Its
knowledge, its notes, and its training belong to you. When it gets better at your
work, that improvement is an asset you own — not a feature someone else can
switch off, reprice, or take away.

### 4. Your model grows with you

A generic model knows the world. It does not know your world: your naming
conventions, your customers, your internal shorthand, the way your team writes,
the mistakes you keep correcting. Outfall is designed for a worker that learns
those things over time, locally, and becomes a reflection of how you actually
work.

### 5. Frontier performance when required

Local-first does not mean local-only. When a task genuinely needs the strongest
reasoning available, Outfall borrows it. The frontier model gets a complete,
self-sufficient brief, so it can do its best work. You get the full answer, not a
watered-down local approximation. The difference is that the frontier is a tool
you use, not the place your work lives.

### 6. Cost optimization

The economics change when the default is local. Ordinary work has no usage bill.
You pay for the exceptions — the tasks that genuinely need frontier capability —
instead of paying for everything. The exact saving depends on how
much of your work the worker can handle, so Outfall measures that rather than
promising a number.

### 7. Proof, not promises

Privacy claims are easy to make. Outfall is built to show its work: what was
removed before a request left, what exactly went out, which company received
it, what it cost, and what came back. For an individual, that is peace of mind. For a
company, it is the difference between a policy and a hope.

---

## A new architecture for agents

The usual agent architecture puts the model, the memory, and the work in a
vendor's cloud. The user gets an interface. The vendor gets the context, the
history, and the learning.

Outfall inverts that:

| the usual agent | the Outfall agent |
|---|---|
| lives in a vendor's cloud | lives with you |
| remembers on the vendor's servers | remembers on your machine |
| sends the whole context | sends only what you choose |
| improves the vendor's model | improves your model |
| depends on one AI company | treats AI companies as interchangeable |
| asks you to trust its privacy | shows you the receipt |

The worker is the agent. The frontier is capability the agent borrows. The model
is swappable. The memory is portable. The intelligence is yours.

That is the architectural shift: **own the agent, borrow the frontier.**

---

## A day with Outfall

**Morning.** You ask for a summary of a confidential contract. The worker reads
it and answers on your machine. Nothing leaves. There is no usage bill for the
summary, and no vendor has a copy of the contract.

**Midday.** You ask for a review of a difficult system design. The worker cannot
produce the depth you need, so it writes a brief: the problem, the constraints,
the trade-offs, the kind of answer you want. It does not include the repository
name, the internal hostnames, or the customer names. A frontier model returns a
strong review. The worker can read it back to you; you apply it with your own
tools.

**Afternoon.** You use your coding assistant. It asks the worker to choose a
tool; the worker does; your coding assistant executes it on your machine. The
frontier model is not involved. Your repository never leaves.

**Over weeks.** The worker learns your conventions, your preferred frameworks,
the way you like explanations, the tasks you repeat. It handles more of them
itself. The frontier is called less often — not because you lowered your
standards, but because your worker got better.

---

## For enterprises and companies

The same architecture points at a larger organization and a stricter policy. That
is the direction, not a shipped enterprise edition: today Outfall is a
single-operator install. Multi-user keys, approval before a crossing, and
per-team budgets are not built. What exists today:

- **Data stays inside systems you control.** The worker can run on a laptop, in a
  private data center, or in an environment the company controls.
- **You decide what may leave.** `privacy.defaultPrivate` makes every request
  private; one request can be marked private instead. Custom patterns and the
  deny list name the credentials, hosts and machine names that must not be
  spelled out on the way out.
- **Every outbound request is auditable.** A record is written before the request
  leaves, with the exact content that will go out. Security and compliance teams
  get evidence, not assurances.
- **Costs are visible and capped.** Spend is tracked per AI company, quotas are
  set per provider, and a task can carry a cost cap. Ordinary work stays local;
  frontier spend goes to the work that deserves it.
- **The worker can learn the organization.** It is designed to be trained on the
  company's own knowledge — the things that make it different — without shipping
  that knowledge to a vendor. That path is built; a scored tuned worker is the
  next milestone.
- **The model is an asset, not a rental.** The company can swap the worker model,
  host it itself, or change AI companies without changing the architecture.
- **No lock-in.** The frontier is interchangeable. The worker is replaceable. The
  data and the records stay with the company.

For an enterprise, the outcome is not just lower cost or better privacy. It is
that the intelligence built on the company's own work becomes an asset on the
company's side of the balance sheet.

---

## What Outfall is not

- **Not a chatbot.** It is the layer underneath the tools you already use.
- **Not a model.** It chooses and runs models, and carries the path to train the
  worker; it does not try to out-think the biggest AI models. It decides when to
  use them.
- **Not a cloud you have to trust.** The default is local. A hosted option can
  exist, but it is an option, not the architecture.
- **Not a "send everything and clean it up" tool.** That is the failure mode
  Outfall exists to replace. The worker writes what leaves, and the private
  conversation is never what gets sent.
- **Not a replacement for your tools.** Your editor, your terminal, your coding
  assistant, and your workflow stay yours. Outfall supplies the worker, the
  privacy rule, and the record.
- **Not magic.** The privacy filter removes recognized sensitive details; it does
  not understand every fact the way a person would. That is why the product also
  limits what can leave, keeps private work local, and shows you the receipt.
  The guarantee is the whole system, not one filter.

---

## The principles

1. **Own the model.** The worker runs with you, and you can replace it.
2. **Share by choice.** Nothing leaves by default. What leaves is chosen,
   bounded, and recorded.
3. **Borrow capability, not context.** The frontier gets the task, not your
   machine.
4. **Show the receipt.** A privacy claim without a record is a marketing claim.
5. **Grow with use.** The worker should get better at your work over time.
6. **Keep the frontier interchangeable.** No AI company should own your architecture.

---

## Where it is today

The first generation is real. The local worker, the two ways it gets help, the
privacy filter, the receipt for everything that leaves, the connectors that let
existing AI tools use Outfall without being rewritten, the command line, and the
dashboard all exist and are tested. In one measured hard task, 90.56% of the
task text stayed on the machine (432 characters crossed); worker-only and private
runs crossed nothing. The teacher path is available explicitly (`model: guide`,
`?ask`), through a bounded worker-emitted `ASK` recovery turn, and through
`teacher.autoAsk` on a failed tool result (off by default); private tasks and
`model: "local"` turns never use it.

Two limits are worth stating plainly. The privacy filter removes recognised
sensitive detail, not every fact a person would recognise as sensitive — which is
why private work, the brief boundary, and the record exist around it. And the
worker's tool accuracy is measured: the cloud worker
(`Qwen4-35B-A3B-FP8`, one H100, vLLM) scores **87.5 %** `six_tool_call%`
(n=32; bar ≥80) while small laptop models remain below the bar we set for
release. That is the next chapter — specialized training that makes the worker
better at writing briefs and using tools, and a learning loop that turns the work
you keep local into a model that needs the frontier less. That is the part that
makes the promise compound.

---

## The future we are building

The next generation of AI will not be won by the company with the biggest model.
It will be won by the people and companies who own the intelligence built on
their own work.

Outfall is that architecture: **your data, your model, your rules — and frontier
power when you need it.**

---

*For the technical detail behind this story, see the
[documentation index](README.md).*
