# Landing page brief — the product, completely

> **For the 0.2.0 release, read `product/releases/0.2.0.md` first.** That file is
> the release-scoped handoff: scope, release mechanics, hero, section order, the
> 13 publishable claims, and the verbatim beta block. This file stays as the
> fuller evidence catalog and asset runbook it references.

**Status: draft v0.1, pre-verdict. Build from it; do not publish from it.**
There is no Verification & Demo verdict on a release package yet, and this repo's
rule is that a handoff without a verdict is a draft, not a release. The lead
approves; the release owner publishes.

| | |
|---|---|
| **Owner** | Product Designer |
| **Audience of this file** | `outfall-site` — the landing page team |
| **Product** | Outfall, `architecture` branch, 2026-11-28 |
| **Evidence base** | `docs/STATUS.md`, `docs/DEMO.md`, and commands re-run on 2026-11-28 (named inline) |
| **Approved by** | — (pending lead) |

This is the **single** product file for the site. It contains the product
definition, the audience, the message order, the feature set, every claim with
its evidence, the assets and the commands to reproduce them, the binding
*do not say* list, and the open decisions. If something you need is not here, ask
me rather than filling the gap from the README's history.

---

## 0. The rules this page has to obey

1. **The claims table (§6) is the only source of sentences you may publish.**
   If a sentence is not derivable from it, it is out of scope until I add it.
2. **§10 is binding, not advisory.** Every item there is a claim we cannot prove
   today, and each one is a lawsuit-shaped sentence on a landing page.
3. **Do not lead with the worker's intelligence.** Lead with the boundary. The
   worker's competence is the open measurement (§11), and the site must not
   imply a working tool loop.
4. **No site code, Node tooling, or build step enters this repo.** The handoff is
   Markdown; the site is your Next.js repo.
5. **The live redaction demo, if you build one, is re-derived from this repo's
   `privacy/generalise.py`** by your own `tools/verify_simulator.py`. That
   tripwire is yours to run; if a pattern changes here, I tell you in the
   handoff and you re-run it there.

---

## 1. What the product is, completely

**One sentence.** Outfall is a local-first control point for AI traffic: a small
model on your machine answers every request first, and the only thing that ever
reaches a frontier model is a task the local model wrote, cleaned by a
deterministic gate, recorded before it is sent.

**The one invariant.**

> The worker authors every byte that leaves the machine.

Everything on the page is downstream of that sentence. It is also the only claim
we make that is architectural rather than a feature.

**The unit of egress is a brief, not a conversation.** Three tiers exist, and the
middle one is off by default:

| tier | content | default |
|---|---|---|
| `brief` | the worker's description of the problem, written for a model that cannot see the machine | **on** |
| `material` | the document / diff / log the task needs, after the gate clears it, capped at a quarter of the task and 4,000 chars | off; enabled by policy |
| `conversation` | the harness transcript | **never** — not a tier that can be switched on |

**Two ways work gets done.**

| | **Guide** | **Delegated** |
|---|---|---|
| who works | the worker, using a procedure it fetched | a frontier model |
| what leaves | a goal-shaped envelope | the worker's brief |
| triggered by | **you** (`?ask`, or `target: {mode: "ask"}`) | the worker emits `DELEGATE`, the gate lets the brief through |
| repeat cost | $0 while the local knowledge note is fresh (30 days) | normal provider cost |

Guide mode is **user-invoked today**. It is not automatic, and the page must not
say it is. Delegation is automatic when a remote is configured; with
`providers: []` it does not exist at all — the worker is told to handle
everything, and a dead end returns a normal answer plus a `fallback` event, never
an error.

**The complete product is five parts.** This is the answer to "what are we
actually shipping", and it is a useful map for the page's structure:

| # | Part | What it is | State |
|---|---|---|---|
| 1 | **The boundary** | generalise → redact → rescan → block; private mode; the crossing ledger written *before* the provider call; append-only audit | **measured and pinned** |
| 2 | **The seam** | OpenAI Chat, OpenAI Responses and Anthropic wire surfaces; the harness's tool loop relayed to the **local** worker; a published capability contract | **measured and pinned** |
| 3 | **The worker** | model-agnostic local host, one-turn protocol, delegation chain ordered by task fit, optional handback | **shipped; competence unmeasured** |
| 4 | **The control plane** | the dashboard (12 views) and the CLI; usage, crossings, decisions, config | **shipped and tested** |
| 5 | **The lifecycle** | `outfall init`, runtime acquisition with an accelerator gate, model management, the training path (dataset → LoRA → GGUF → eval) | **shipped; the score is the open bet** |

Parts 1, 2 and 4 are what the 0.2.0 story sells. Part 3 is what makes it compound,
and it is not yet proven. Part 5 is the reason to believe part 3 is reachable, and
must be written in the future tense.

---

## 2. Who it is for, and who it is not

**Primary — the harness developer.** One machine, ~16 GB, at least one provider
key, already driving an agent harness (pi, Codex-style, Claude-Code-style
clients). They judge the product on their first tool turn and on whether their
repo left the machine.

**Secondary — the security / platform owner.** They approve outbound AI traffic.
They do not read features; they read the record. The crossing ledger is aimed at
them.

**Tertiary — the tinkerer.** Wants a local model to grow into their work and to
own the weights. Reached by the training path, which is future tense today.

**Not the user yet — and say so if asked:** teams that need multi-user auth,
approval-before-crossing, SSO, per-team budgets, a hosted or managed offering,
vision or file input, or an MCP/message-bus subagent layer. None of these are
built. They are out of the roadmap, not behind a flag.

---

## 3. Positioning

**The positioning line.** Outfall is the control point that decides what an AI
agent may take out of your machine — and keeps the receipt.

**What we are not:**

- not a chatbot, not a model, not a wrapper around one vendor's API;
- not a "send everything and clean it up" scrubber (that is the failure mode we
  exist to replace);
- not a coding-agent toolkit — no tool executor, no text protocol, no loop;
- not local-only — borrowing the frontier is the point;
- not an enterprise platform yet — single-operator install today.

**The alternatives, and where each leaves the gap.** Useful if you want a
comparison section; keep it factual, no vendor is named as inferior:

| Alternative | What it does well | Where it leaves the gap |
|---|---|---|
| Direct frontier subscription / API | best capability, least setup | the vendor sees the conversation; no local default; no record of what crossed |
| Local-only runtime (Ollama, LM Studio) | private by construction | no frontier when the task needs it; no boundary, no ledger, no failover |
| AI gateway / proxy | routing, retries, budgets, one key | it decides *where* traffic goes; the payload is still the assembled prompt |
| DLP / prompt scrubber | catches known patterns | it cleans a conversation that was already chosen as the payload |
| Enterprise AI gateway | policy and audit at the edge | usually assumes the prompt is the unit and the vendor is the destination; tool turns still carry the harness conversation |

**The difference, in one line:** a router moves traffic. Outfall authorises and
records the artifact that crosses, and never sends the harness conversation.

---

## 4. Message hierarchy — the order is a constraint, not a suggestion

1. **The conversation never crosses.** The worker writes the brief; the gate is
   the floor under that authorship, not the mechanism.
2. **Every crossing has a receipt.** The record is written *before* the provider
   call; an unwritable ledger blocks the crossing. A person can read it.
3. **Your agent loop stays yours.** Your harness executes the tool calls; three
   wire surfaces are supported; a field we cannot honour is a 400 that names it,
   never a silent drop.
4. **The worker is yours and the frontier is interchangeable.** Swappable worker,
   multi-provider chains, quotas, cost caps, no architectural lock-in.
5. **The worker gets better over time.** *Not a claim you may make today.* It
   becomes one when the tool bar is measured and a verdict exists.

If the page has one sentence, it is #1. If it has a second, it is #2.

---

## 5. Features as outcomes (what the visitor gets, not how it works)

### The boundary
- **Ordinary requests never leave the machine.** In one measured run, 432 of
  4,574 characters crossed (§6).
- **A private request is local or nothing.** Header, body marker, or
  `privacy.defaultPrivate`: no sanitizer, no teacher, no provider — even when the
  worker fails.
- **The gate is deterministic.** No model is in the loop, so untrusted content
  cannot talk its way past it.
- **The receipt is written first.** The exact sanitized payload, the model, and
  why — before the call. If the ledger cannot be written, the call does not
  happen.
- **You can narrow the gate, and it costs you a confirmation.** Disabling the
  gate, stopping the critical block, or removing patterns requires explicit
  confirmation in the UI.

### The seam
- **Works with the harness you already have.** OpenAI Chat, OpenAI Responses
  (stateless, Codex-shaped), Anthropic Messages — configuration only, no adapter
  code.
- **Tool turns stay local.** Definitions are compacted for the worker's context;
  calls come back verbatim; the harness executes them. Nothing in a tool turn
  crosses.
- **One published contract.** `/v1/capabilities` states exactly which request
  fields are honoured; the rest are rejected with a 400 naming the field.

### The control plane
- **A dashboard that follows a real request.** Status, Chat, Models, Runtimes,
  Worker, Provider keys, Events, Usage, Privacy audit, Crossings, Decisions,
  Config.
- **The receipt, visible.** The Crossings view shows the prepared record, the
  result, and the kept fraction. Events streams the live trace.
- **One parser for usage.** `outfall usage` and `/api/usage` return the same
  numbers, from the same JSONL.
- **Read-only mode.** `serve --read-only` locks every form.

### The worker and the lifecycle
- **A worker you can replace.** Any OpenAI-compatible local endpoint (Ollama by
  default), or a llama.cpp completion host for a protocol-trained model.
- **Failover and budgets.** Per-provider quotas (5h / daily / monthly), multiple
  accounts per provider, ordered fallback chains, and `maxCost` turned into a
  hard output-token cap when pricing is known.
- **It sets itself up.** `outfall init` acquires a runtime, proves the worker
  actually runs, and writes the config; on an accelerated build it refuses to
  proceed unless the build can show its device.
- **A training path exists** — dataset, trainer, GGUF export, held-out eval, a
  hermetic Kaggle kernel. Future tense on the page (§11).

---

## 6. Claims table — the only sentences you may publish

`STATUS` = `docs/STATUS.md` (2026-11-28). `DEMO` = `docs/DEMO.md`. "PD re-ran"
means I ran the command on 2026-11-28 and the output is quoted.

| # | Claim (allowed wording) | Evidence | Measured on | Verified by | Status |
|---|---|---|---|---|---|
| 1 | A small local model answers every request first; only a worker-written brief reaches a frontier model | `STATUS` §What it is; `handover_test.py`, `brief_test.py` | test suite, 2026-11-28 | PD re-ran suite | proven |
| 2 | In one measured hard task, **90.56 %** of a 4,574-character task stayed local; **432 characters** crossed | `DEMO` §7 | one delegated run, 2026-10-28 | recorded run | measured once — never as a savings % |
| 3 | A second run on a Colab T4 with `qwen3.5:4b`: **79.16 %** of 3,085 chars stayed local; 643 crossed; a native tool call relayed in **1.1 s** | `DEMO` §7 | one run, 2026-11-10 | recorded run | measured once |
| 4 | The privacy gate is **generalise → redact → rescan → block**, deterministic, no model in the loop | `STATUS`; `privacy_corpus_test.py` | 2026-11-28 | PD re-ran corpus test: 3 passed | proven |
| 5 | Corpus result: **0/23 leaks, 0/25 over-redactions**, 0/4 tool-schema leaks, schema byte-identical | `STATUS` §Verified | privacy corpus | PD re-ran `privacy_corpus_test.py` | proven (the counts are STATUS's; the zero is the assertion) |
| 6 | A prepared crossing record is written **before** every provider call; an unwritable ledger blocks the crossing | `STATUS`; `crossing_test.py` | test suite | PD re-ran suite | proven |
| 7 | A private request never reaches the sanitizer, a teacher, or a provider — even when the worker fails | `STATUS`; `handover_test.py` | test suite | PD re-ran suite | proven |
| 8 | **1,014 tests pass**, hermetic: no network, no daemon, no GitHub | `python/` | 2026-11-28, 59.49 s | PD re-ran `uv run pytest -q` → `1014 passed` | proven |
| 9 | `ruff` clean; `mypy --strict` clean; **87 source files** | `python/` | 2026-11-28 | PD re-ran both | proven |
| 10 | Three wire surfaces relay tools locally: OpenAI Chat, OpenAI Responses (stateless), Anthropic `tool_use` / `tool_result` | `STATUS`; `harness_surface_test.py`, `responses_test.py` | test suite | PD re-ran suite | proven |
| 11 | Unsupported request fields are **rejected with a 400 naming the field**, never silently dropped | `STATUS`; `harness_surface_test.py` | test suite | PD re-ran suite | proven |
| 12 | On a tool turn the harness conversation does not cross; a stuck worker may borrow a **plan** with its own brief; `model: "local"` disables even that | `STATUS`; `tool_plan_test.py` | test suite | PD re-ran suite | proven |
| 13 | The accelerator gate accepts a build only when it can show its device (observed: `CUDA0: Tesla T4 (14912 MiB)`) | `DEMO` §7; `llama_acquire_test.py` | Colab T4 run | recorded run | measured once |
| 14 | Usage numbers from `outfall usage` and the dashboard come from one parser, so they cannot disagree | `STATUS`; `request_events_test.py` | test suite | PD re-ran suite | proven |
| 15 | Dangerous deletes and narrowing edits require explicit confirmation (`x-confirm-danger`); API keys are masked after saving | `STATUS`; `dashboard_test.py` | test suite | PD re-ran suite | proven |
| 16 | The product is **MIT-licensed** and installs from source with `uv sync` | `LICENSE`; `README.md` §Install | repo | read | proven |
| 17 | It is a **beta**, and minor breaking changes are expected before 1.0 | `README.md` badge; `STATUS` §Repo state | repo | read | proven — keep the badge |
| 18 | A local worker is refused if it is really a cloud tag (`:cloud`, `-cloud`, a reported remote host) unless explicitly configured, with a warning | `STATUS`; `up_test.py` | test suite | PD re-ran suite | proven |

> Numbers 2 and 3 are **character ratios for one task each** (`DEMO` §7
> caveats). They may be quoted as "in one measured run, X of Y characters
> crossed". They may not be quoted as "saves 90 %", "90 % cheaper", or as a
> general privacy percentage. The sample is one run.

---

## 7. Page skeleton (recommended; you own the craft, not the claims)

| Section | Intent | Allowed substance |
|---|---|---|
| Hero | one sentence + one line of mechanism | "Own your intelligence" as the stance; subline from claim #1 |
| The problem | renting intelligence | vendor sees the work; the record does not exist; cost is per-request and unbounded by design |
| How it works | three beats: answer locally / take a procedure when asked / delegate a brief | §1 table; one diagram; **no tool-loop demo** |
| The boundary | what may leave, and what may not | three tiers; private mode; the gate is deterministic |
| The receipt | the differentiator a buyer can check | ledger written first; the Crossings view; claim #6 |
| Your harness | no rewrite | three wire surfaces; tool turns local; 400-not-drop |
| Control and cost | visible, capped, reversible | quotas, chains, `maxCost`; no percentage |
| Honest status | what works today, what is next | §11, verbatim in tone; this section buys more trust than any badge |
| FAQ | the objections in §9 | §9 answers |
| Install | one command chain | §8 commands; keep them copy-pasteable |

**Hero copy candidates** (all three are publishable; pick one):

1. *Own your intelligence.* — A small model runs with you and answers first.
   When work genuinely needs a frontier model, it gets a brief your worker wrote
   — not your conversation, your repository, or your customer data.
2. *The frontier gets the task. Not your machine.* — Local-first routing for the
   agent harness you already use, with a receipt for everything that leaves.
3. *One control point for what your AI may take out.* — Answer locally. Delegate
   a brief. Keep the record.

Do not use a fourth sentence of your own in the hero. Three is a decision; a
fourth is drift.

---

## 8. Assets, and how to reproduce them

There are **no screenshots in this repo** (checked 2026-11-28) — capture them
yourself from a running instance. Two paths, and they prove different things.

### A. Fast, deterministic, no key — for screenshots and the demo GIF

The worker and frontier replies are **scripted**; the gateway, router, privacy
gate, vault, audit log and dashboard are the real implementation. It writes its
config under a fresh `/tmp` directory and touches nothing of yours.

```bash
cd python
uv run python tools/demo_offline.py
```

It prints a dashboard URL, a local URL, the API key, the config and audit paths,
and the line to try:

```text
Refactor /home/you/project/auth.py and email alice@corp.com
```

The terminal prints **exactly what the frontier model received** (`[file]`,
`[email]`), while the dashboard answer has the original values restored locally.
That terminal block is the strongest still image the site can have. Capture:

| Shot | View | What must be visible |
|---|---|---|
| 1 | Status | the live request diagram with the route named |
| 2 | Chat | the answer, with the route it took |
| 3 | Crossings | prepared record, result, kept fraction |
| 4 | Privacy audit | generalised / redacted / blocked outcome |
| 5 | Events | `privacy_sanitized` and `delegation_sent` in the trace |
| 6 | terminal | the frontier-received line with placeholders |

`demo_offline.py --host 0.0.0.0` binds beyond loopback and prints a LAN URL — do
not do that for public capture; it exposes the demo control plane to the network.

**Caption rule:** any visual from this path must be labelled "scripted worker and
frontier; the gateway, gate and ledger are real". It is a demo harness, not the
product's inference.

### B. Real inference — for the one recorded claim

Needs 16 GB RAM for `qwen3.5:4b` (8 GB runs `:2b`), Ollama, and an OpenRouter key
(free tier is enough). Full runbook: `docs/DEMO.md`. The two beats:

```bash
cd python
ollama pull qwen3.5:4b
uv run outfall serve --config outfall.config.json --port 8787 --api-key demo-token
# dashboard: http://127.0.0.1:8787/dashboard?token=demo-token
# Chat: paste python/tools/demo_dossier.txt
```

Optional harness beat (worker plans, harness executes, Outfall executes nothing):

```bash
./tools/pi_demo.sh tools/agent_loop_task.txt /tmp/pi-demo
```

**Do not publish a green-field recording of beat B until a verdict exists.** Use
it internally to check the page's claims survive contact with reality.

### C. The simulator, if you build one

If the site shows a live redaction example, its displayed strings must be
re-derived from this repo's `privacy/generalise.py` by your
`tools/verify_simulator.py`, and that tripwire must exit non-zero on drift. Tell
me which strings the page needs; I will confirm they are derivable, and I will
tell you when a pattern changes so you re-run it.

---

## 9. The objections, with the honest answer

| Objection | Answer (publishable) |
|---|---|
| "The worker is too weak to be useful." | For tool choice, yes — it is below the bar we set for ourselves, and that is the next measured bet, not a hidden one. The boundary is useful with any worker; private and local-only runs are safe today. |
| "Regex privacy isn't real privacy." | Agreed as a standalone claim. The strong claim is private mode + the brief boundary + the ledger. The gate is the floor under them, and it is deterministic — no model can be argued past it. |
| "This is another AI router." | A router moves traffic. Outfall authorises and records the artifact that crosses, and never sends the harness conversation. |
| "One measured run isn't evidence." | Correct. That is why the page says "one measured run" and quotes characters, never a savings percentage. |
| "Why not just use the frontier?" | Then the frontier owns the context and the learning. That is the bet, and the product has to earn it with the worker. |
| "What if I have no provider key?" | Delegation does not exist; the worker handles everything, and dead ends return a normal answer instead of an error. |
| "Does my repo leave?" | Not on a tool turn. Tool definitions and calls stay between your harness and the local worker; a stuck worker may send a plan it wrote itself. |

---

## 10. Do not say (binding)

**Numbers and status**
- No savings, no "% cheaper", no "costs X less". The kept fraction is a character
  ratio for one task.
- No percentage as a privacy guarantee. "0/23 leaks" is a corpus result, not a
  promise about a customer's data.
- No benchmark, no leaderboard, no comparison score.
- No user counts, revenue, logos, or "trusted by". There are none.
- No "production-ready", "stable", or "1.0". It is a beta.
- No date for anything unbuilt.

**The worker**
- No "tuned worker", "fine-tuned", "trained on your work", "knows your
  codebase", "learns your work" (present tense), or "80 %" until a verdict names
  them. Say "the training path exists; a scored tuned worker is the next
  milestone".
- Do not demo or describe a working tool loop as reproducible.
- Do not say a small model (0.8B/2B class) writes a usable brief; 4B class does.

**The boundary**
- Not "your data never leaves" and not "the frontier never sees your data". A
  worker-written brief crosses; the gate removes recognised sensitive detail.
- Not "private by default". Private is per request or per config; the default is
  the brief path.
- Not "guaranteed leak-proof". Say the gate is deterministic, on the path, and
  the crossing is recorded before the call.

**Scope**
- Not "works with every harness" — three wire surfaces are pinned and tested.
- Not "enterprise-ready". No multi-user keys, approval flow, SSO, per-team
  budgets, hosted offering, vision/file input, MCP, or subagents.
- Not "replaces the frontier" — it borrows it.

**Mechanism**
- Guide mode is not automatic; do not draw it firing on its own.
- Do not describe the router as executing tools, or as an agent loop.
- Do not describe the gate as an LLM, a classifier, or "AI-powered".

---

## 11. What ships next (future tense, no dates)

The order is argued in `product/roadmap.md`; this is the public-safe summary.

| Order | Bet | Public-safe phrasing |
|---|---|---|
| 1 | an honest public story | (this page) |
| 2 | **0.2.0 — the boundary release** | "the gate, the ledger and the harness seam are measured today" |
| 3 | **the worker earns the tool turn** | "we measure the worker's tool choice and publish the number; today it is below our bar" — number only with a verdict |
| 4 | delegation becomes the default path | "next, after the worker clears its bar" |
| 5 | enterprise control surface | "a direction, not a plan; no design partner yet" |

**Never shipping on this page:** M12 (subagent process, message bus, MCP), remote
tool relay, vision and file input, multi-user auth, approval workflows, SSO,
per-team policy, a hosted or managed offering, pricing.

---

## 12. Open decisions for the lead

1. **Order:** does 0.2.0 (boundary) publish before the worker measurement, or
   after it? My recommendation is before — the boundary story needs no number we
   do not have — and §11 is written for that order. If the lead reverses it, §4
   item 5 and §11 change, nothing else does.
2. **Approval of the public pages:** `README.md` and `docs/WHAT-IS-OUTFALL.md`
   were corrected on 2026-11-28, including the one-line quote under the title,
   which still described guide mode as automatic and the worker as already
   learning. Both await the lead's approval.
3. **Publish gate:** nothing from §6 leaves draft status for the site until a
   Verification & Demo verdict exists on the release package.

---

## 13. Vocabulary — keep the page and the docs identical

| word | what it means | do not use |
|---|---|---|
| **Agent** | the AI system doing work on your behalf | "bot", "copilot" |
| **Worker** | the small model that runs with you and gets the first attempt | "local LLM", "small model" as a synonym in body copy |
| **Frontier model** | the strongest remote models, borrowed for a task | "the cloud", "GPT" (vendor-specific) |
| **Brief** | the worker's description of a problem, written for a model that cannot see your machine | "prompt", "summary" |
| **Crossing** | one prepared, recorded outbound request | "call", "send" in body copy |
| **Gate** | the deterministic filter: generalise → redact → rescan → block | "filter" alone, "AI safety layer" |
| **Private** | handled locally or not at all | "secure", "encrypted" |

---

*Everything above that has no evidence is labelled as direction. Everything with
a number names its run. That is the whole discipline of this file; please keep it
when you publish.*
