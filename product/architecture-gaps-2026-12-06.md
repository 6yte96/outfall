# Architecture gaps — the product read

**For:** the lead, the Solution Architect. **From:** Product Designer.
**Date:** 2026-12-06. **Status:** diagnosis, not a decision record.

This is the product-level read of the structural gaps behind today's troubles. It
does not prescribe implementation; each gap ends with the question the Architect
owns and the product decision the lead owns. Every claim below traces to code, a
measured number, or a doc that already records the gap.

---

## The one sentence

**Outfall's boundary is deterministic and strong for inference. The bet is data
protection, control, and personalized intelligence — and the path that creates
the personalized model, training in a GPU sandbox, sits outside that boundary.**
The inference gate is real; the lifecycle gate is not. That is the gap under the
other gaps.

The product's differentiator — the gate, the worker-authored brief, the prepared
crossing record — is real and testable. The part that is not yet real is the
worker's competence, and the architecture has no fallback for it. The fine-tune is
one lever. It is not the architecture.

---

## The bet, restated

The product is not selling cheap inference or a budget cap. It is selling three
things, in this order:

1. **Protect the user's data** — the corpus, the conversation, the work.
2. **Let the user control what leaves the machine** — not just a policy, a
   pre-flight choice.
3. **Personalized intelligence** — the worker becomes theirs; it learns their work.

The model is usually **not trained on the user's device**. It is trained in a GPU
sandbox — Colab, Kaggle, a rented box, a codespace — and then deployed back to the
user's machine. That is the normal case, not the exception.

Therefore the boundary must cover the **whole lifecycle**: inference, attached
material, training-data export, and the model coming back. A boundary that only
covers inference protects the smaller half. Cost and budget are operational
hygiene; they are not the bet.

## The three gaps that follow from the bet

### B1 — The training path is outside the boundary

**What it is.** The gate and ledger protect inference. The personalized model is
trained somewhere else. The moment that training uses the user's work, the data
leaves the machine — and there is no gate, no ledger, no consent, and no
minimization on that path today.

**What exists.** `outfall train` is a maintainer path, not a shipped feature
(`docs/TRAINING-SETUP.md`); the dataset is a 464-row synthetic corpus; the Kaggle
kernel gets the repo source via `git ls-files` and the model from a mount
(`kaggle/publish_dataset.sh`, `kaggle/worker_kernel/`). It does not carry the
user's documents. That is good for today's run and irrelevant to the bet: the
product path for "train on my work in a sandbox" does not exist.

**Why it is the central gap.** The stated bet is protecting user data and letting
the user control what leaves. A sandbox training export is the largest crossing
the product will ever make: it is the user's corpus, not a brief. If the boundary
does not cover it, the strongest claim has a hole the size of the training set.

**What the architecture needs.**
- A **training-export gate**: what leaves, minimized, generalized where possible,
  encrypted, and recorded **before** it leaves.
- A **consent step**: the user sees the rows/corpus and says yes, per run.
- **Ephemeral sandbox retention** and a deletion proof.
- A **model-return path**: digest/signature, eval against held-out local tasks,
  and rollback to the previous adapter.
- A **provider-trust statement**: Colab/Kaggle see the data while the job runs.
  The claim must say so, or the job must run on a host the user controls.

**The product question.** Is sandbox training the default, or the exception? A
256k/512k worker can hold local lessons and context; personalization may be mostly
memory, not weights. The least-data path is local lessons first, opt-in sandbox
training second.

### B2 — Control is retrospective, not prospective

**What it is.** The gate decides automatically and the ledger records after the
fact. The user can read what crossed, but cannot approve or deny a crossing before
it happens. For training exports there is no approval step at all. If the bet is
"control what leaves," the control surface is a receipt, not a choice.

**Evidence.** `privacy/crossing.py` writes `prepared` before the call — the
record is excellent — but the prepared record is not a pending approval. The
dashboard's Crossings view is a history. `docs/ARCHITECTURE-LENS.md` D2 leaves
"who says yes" for the material tier open.

**The product question.** Which crossings require a user decision: attached
material, a training export, a new provider, a new sandbox? The default can remain
"policy says yes"; the product needs a place where the user can say no before the
bytes move.

### B3 — Personalization is not productized

**What it is.** The long-term bet is a worker that learns the user's work. The
architecture has lesson *candidates* in the decision log, a teacher-note cache,
and a synthetic fine-tune pipeline. It does not have a per-user lessons store, a
training-data path, sandbox orchestration, adapter return and verification, or a
per-user eval.

**What a 256k/512k worker changes.** A large context makes **local memory**
viable: the worker can hold the user's notes, conventions and prior work without
a weight update. That is the privacy-preserving personalization path. Sandbox
fine-tuning can be the opt-in tier for heavier customization, not the default.

**The product question.** Is personalization mostly **memory** (local, private,
cheap) or **weights** (sandbox, exported data, slower)? The answer determines
whether the training boundary is a core product surface or a rare, reviewed
exception.

---

## The worker we measured vs the worker we intend

The numbers in `docs/STATUS.md` are a **small-model baseline**, not the target
architecture: phi4-mini 4B, a 4K–8K window, a 16 GB card, 30 rows. The intended
product runs a much larger worker with a **256k–512k context window** on a host
the user controls. That changes which constraints are real.

| Constraint today | With a 256k/512k worker | Is it still architecture? |
|---|---|---|
| 4K window; compacted history and tool results | the harness loop fits; compaction becomes a latency optimization | **no** — context strategy becomes a performance choice |
| tool choice at 37.5 % on 30 rows | a larger model should choose better; the fixture is a baseline, not the target | **partly** — role assignment remains |
| brief authorship by a 4B model | a larger model can write a self-sufficient brief | **partly** — the one-line protocol still caps it |
| one-line `DELEGATE` | a strong worker could write a structured brief, but the parser discards everything after the first newline | **yes** — a protocol ceiling to revisit |
| 16 GB laptop/codespace | 256k/512k models need a workstation or controlled server | **yes** — “local” must be defined |
| no tuned adapter | a stronger base model may clear the bar without a fine-tune | **maybe** — the fine-tune is no longer the only path |

**What this changes in the diagnosis.** G1 and G2 are about **role assignment and
layer choice**, not about the current model being small. The fine-tune is one
experiment, not the architecture. The hard questions that survive a 256k/512k
worker are: the one-line protocol, the tool-turn role, semantic privacy, the
definition of “local,” prefill cost and latency, the flywheel, evidence, and the
model contract.

---

## What the product promises, and what must be true

| Promise | Mechanism | What must be true |
|---|---|---|
| The conversation never crosses | the worker writes the brief; the gate is the floor | the worker can author a usable brief |
| Frontier performance when needed | the brief carries enough for a frontier model to do the work | the brief is self-sufficient and specific |
| Your loop stays yours | the harness executes tools; the worker chooses them | the worker can choose the right tool from the offered surface |
| Every crossing has a receipt | prepared record before the call; append-only ledger | the record is trustworthy evidence, not just a local log |
| Private work stays private | private short-circuits before the gate | the claim holds even when the worker fails |
| Your data stays yours across training | a training-export gate, consent, and a sandbox the user authorizes | the user sees and approves the corpus before it leaves |
| The model learns your work | local lessons first; opt-in sandbox training | personalization works without exporting the corpus, or the export is explicit |
| It grows with you | decisions → lessons → a better worker | the lessons loop exists and is fed |

Three of these depend on the worker being good: the brief, the tool choice, and
the frontier result. Two depend on a training/lessons loop that is not built. One
depends on the ledger being evidence. Only private work is fully independent of
the worker.

---

## The current troubles, mapped

| Trouble | Immediate cause | Structural cause |
|---|---|---|
| **37.5 % six-tool choice** | stock phi4-mini picks the wrong tool | the weakest model in the system is the tool chooser; the harness's strong model is bypassed on tool turns; the number is measured on a 30-row fixture, not the real harness path |
| **Brief refused / corrective turn** | the worker repeated the whole task | the protocol demands a one-line, self-sufficient brief; a stock model cannot reliably author one; there is no deterministic brief builder or template fallback |
| **No tuned adapter** | conversion died twice; no scored worker | the release depends on a research pipeline that lives outside the product; the product cannot ship its own core experience without it |
| **Tool-turn delegation rarely fires** | the model does not emit `DELEGATE` | the borrow path needs the same weak model to recognise it is stuck; the dataset has no tool-turn delegation rows |
| **Install/release blocked** | PyPI publisher, tag collision, stale version | release ops are manual; the version was never bumped after the 2026-10-08 tag; the acceptance gate is a doc, not CI |
| **Site vs release brief drift** | waitlist and "invite only" vs public wheel | no machine-checked claim registry; the site and the release package are two hand-maintained surfaces |
| **Enterprise path unbuilt** | single-process JSON/JSONL files | the state architecture is single-tenant; the ledger is append-only but not tamper-evident |
| **Context/tool failures** | 4 K worker window, compacted history | the router projects a large harness loop into a small prompt; critical middle-of-result content can be dropped |

---

## G1 — One model carries four roles, and the target class is not chosen

**What it is.** The worker is the first responder, the tool chooser, the brief
author, the escalation judge, and (with handback) the reader of the answer. With a
256k/512k worker, competence is less of a constraint than it is today; the gap is
that the architecture assigns all four roles to one model and has no fallback
when that model is unavailable, too slow, or too expensive. The current 4B/4K
numbers are a baseline, not the target.

**Evidence.**
- `core/router.py::_run_worker` answers or returns `None` to delegate. The only
  outbound text is `state.delegate_brief`.
- `core/handover.py::check_handover` refuses empty, whole-task and over-4,000-char
  briefs; `core/brief.py` repairs an incomplete brief by attaching material or by
  one corrective worker turn. Both are floors, not fallbacks.
- `docs/STATUS.md` known gaps: no tuned adapter; a stock model often will not emit
  `DELEGATE`; 0.8B/2B cannot write a usable brief; 4B-class is required for demos.
- `docs/ARCHITECTURE-LENS.md` P2 is "prose shipped"; P5 (lessons) is "not started."

**Current cost.** The scripted demo is built to show the guard: its worker
repeats the task, the handover guard refuses it, and the frontier receives a
corrective line instead of the work. That is the guard working. A real stock
worker fails the same way for the reason STATUS records — it cannot reliably
write the brief — and then the product has no path to the frontier.

**Future limit.** The release has no named target worker class, so the gate is
pinned to a 4B baseline that is not the product. If a 256k/512k stock model clears
the bar, the fine-tune becomes optional; if it does not, the fine-tune is one lever
among several. Either way the architecture must name the target and measure it.
The bigger risk moves to availability and cost: a 256k/512k worker may be too slow
or too expensive for the intended host, and the product needs a graceful fallback
when it is.

**The product question.** Which of the worker's jobs can be made deterministic or
user-assisted — a brief template, a tool shortlist/ranker, a draft the user
approves — so the product works *before* the target worker is available and
degrades gracefully when it is too slow or too expensive? The fine-tune should
improve authorship, not be the only path to it.

**Falsifier.** A 256k/512k worker, with the current prompt and grammar, produces a
usable brief and the right tool on a real harness turn more than 80 % of the time.
If that happens, this gap is about fallback and cost, not competence.

---

## G2 — The tool turn puts the router in the wrong layer

**What it is.** The harness owns the loop and usually has a strong model. Outfall
replaces that model with a local worker for every tool turn, compacts the
harness's conversation into a small prompt, and forbids a remote tools target
(400). The value is that nothing crosses; the cost is that the harness loses the
model it chose.

**Evidence.**
- `core/router.py::_relay_agentic`: a request with tools or tool history always
  runs on the local worker; an explicit remote target returns 400.
- `core/context_pack.py`: caller instructions get 18 % of the worker budget;
  tool results are head/tailed at 1,600 + 400 chars (400 + 80 under pressure);
  old turns are dropped in groups. The live request is never truncated — but the
  harness's rules and the middle of a tool result can be.
- `docs/STATUS.md`: 37.5 % on the six-tool fixture; tool-turn delegation needs the
  worker to emit `DELEGATE`; the six-tool turn through the gateway is still on the
  next-steps list.
- `docs/HARNESS-ARCHITECTURE.md` §5: a borrowed plan is "advice, not execution";
  the plan is untrusted guidance, and a conflict with the caller's rules is
  resolved in the caller's favour.

**Current cost.** The most common agent workflow — a coding harness doing a tool
loop — is the workflow where Outfall is weakest. Users who try it see a worse
model, more latency, and occasional 400s. That is not a fine-tune problem; it is
a layer problem.

**What a 256k/512k worker changes.** The context-compaction cost weakens: the
full harness loop can fit, and compaction becomes a latency optimization. The
layer question remains: a strong local worker makes model-in-loop viable, but the
harness's frontier model may still be stronger, and the boundary does not require
replacing it. The 400 on a remote tools target is a compatibility choice, not a
privacy necessity.

**Future limit.** Harnesses are getting better at their own routing, local models,
and MCP. If Outfall's tool turn is "replace the harness's chosen model with a
different one," it will be turned off unless the replacement is at least as good
for that turn. A 256k/512k worker makes that plausible; it does not make it
automatic. The boundary story does not need the replacement: the conversation
already does not cross on a tool turn.

**The product question.** Is Outfall the **model in the loop**, or the **policy and
egress layer around the harness's model**? The first needs a target-class worker
and owns the tool choice. The second needs a different feature set: inspect and
authorise tool calls, redact arguments, record what would have crossed, and let the
harness keep its model. The target-class tool number is the right gate for the
first. It is the wrong gate for the second. This is the decision that changes the
roadmap.

**Falsifier.** A real harness user confirms the local tool turn is worth the
competence, latency and cost trade — or the beta succeeds with prose turns only,
and tool turns are not the product.

---

## G3 — The privacy claim is deeper than the gate

**What it is.** The gate is deterministic and pattern-based: a 23-rule
detector for credential/PII shapes, plus a generalisation stage for paths, hosts,
repo and org names, internal addresses and ticket ids. It does not classify
meaning. A brief can be short, carry no credential, and still contain a customer
name, a contract clause, or a business fact a stranger should not see.

**Evidence.**
- `privacy/detector.py` is a rule corpus; `privacy/generalise.py` replaces machine
  context; `privacy/sanitizer.py` is generalise → redact → rescan → block.
- `core/handover.py` caps volume and catches whole-task echoes. It does not judge
  whether the remaining text is sensitive.
- `docs/STATUS.md`: 0/23 leaks, 0/25 over-redactions — a floor. The public story
  already says the filter removes recognised detail, not every fact a person
  would call sensitive (`docs/WHAT-IS-OUTFALL.md`).
- `docs/WORKER-MODES.md` §0: the worker authors the payload; the gate is the floor
  under it. A weak worker produces a blunter brief, never a leak — *of the
  patterns the gate knows*.

**Current cost.** The release page can truthfully say "the conversation never
crosses." It cannot say "nothing sensitive crosses." The moment the site or a
sales conversation blurs that line, the product is making a claim the mechanism
does not support.

**Future limit.** Enterprise and security buyers will test with semantic secrets:
a customer list, an unpublished price, a clause, a codename. A regex corpus will
not satisfy a DLP review, and a 23-case corpus is thin evidence at that level.

**The product question.** Do we (a) narrow the public claim to "recognised
sensitive detail is removed; private means local," (b) add a per-crossing review
or approval step — show the exact brief before it leaves — or (c) invest in
semantic classification, which breaks the "no model in the gate" property? The
choice is product, not just security: it defines who the buyer is.

**Falsifier.** A red-team corpus of semantic secrets (names, prices, clauses) run
against the current gate is clean enough for a security reviewer to accept.

---

## G4 — The flywheel is a story, not a subsystem

**What it is.** The long-term moat is "the worker learns your work." The
architecture has a decision log with lesson *candidates*, but no lessons store, no
promotion pipeline, no per-user training data, and no evaluation loop. The
fine-tune is built from a static 464-row dataset.

**Evidence.**
- `docs/ARCHITECTURE-LENS.md` §2 and §6: P5 lessons store is **not started**; P6
  frontier ceiling inside a loop is **not started**.
- `core/decisions.py` is a shadow log; `contracts/decision_record.py` carries
  signals and counts only, never task text. That is correct for privacy; it also
  means the log cannot become training data by itself.
- `core/knowledge.py` is a cache of teacher notes keyed by goal signature, not a
  per-user lessons store.
- `docs/STATUS.md` current work: a static dataset, trainer, export, Kaggle kernel;
  no adapter yet.

**Current cost.** The worker is generic; the "grows with you" story is future
tense, which the public page correctly says. The beta's learning claim has no
mechanism behind it yet.

**Future limit.** If "owned intelligence" is the differentiator, this is the
subsystem that makes it true. Without it, Outfall is a privacy gateway with a
local first responder; the compounding promise is marketing.

**The product question.** Is the lessons loop in the product this year, or is it a
later chapter? If later, keep it out of the release story entirely (the current
page already does). If this year, it needs a product spec for what a lesson is,
who reviews it, and what evidence proves the worker improved.

**Falsifier.** The decision log, as designed, is enough to produce a per-user
lesson set that improves held-out tasks with a measured verdict. It is not, today.

---

## G5 — The distribution is heavier than the product

**What it is.** The wheel is 400 KB and 95 files. The real install is a runtime
acquisition layer: `core/runners/` is **4,305 lines** — llama.cpp release
resolution, digests, safe unpack, the smoke and accelerator gates, CUDA companion
handling, codespace hosting, GGUF download/convert, setup, task ledger. The
first-run experience fetches `llama-server` and weights; the acceptance gate
(`docs/USER-JOURNEY.md` §6) is a document, not a CI job.

**Evidence.**
- `wc -l python/src/outfall/core/runners/*.py` → 4,305; total package → 26,391.
- `python/pyproject.toml` has four runtime deps; `release.yml` builds and
  smoke-tests the wheel outside the checkout, but only `--help`, not the install
  journey.
- `docs/STATUS.md`: the wheel is built and verified; PyPI is still blocked; the
  demo on that path is pending.
- The `architecture` PR sat open from 2026-11-14 to 2026-12-06; `v0.2.0` was
  tagged on 2026-10-08 and the version was never bumped; the PyPI publisher was
  missing until today.

**Current cost.** The release is blocked on release plumbing, not on the boundary.
The product's "one command" promise depends on the most platform-specific,
network-dependent part of the codebase.

**What a 256k/512k worker changes.** The runtime target gets heavier, not lighter:
a 256k/512k model needs a workstation or controlled server, more memory, and a
larger download. The runner layer's 16 GB/codespace assumptions are demo-scale.
The install contract must name the target hardware, not imply a laptop.

**Future limit.** Every OS, accelerator, CUDA/ROCm/Metal, Ollama/llama.cpp,
codespace combination is a bug surface. A hosted or enterprise install multiplies
it. The runner layer is already bigger than the privacy layer (2,018 lines) and
the gateway is the only bigger module.

**The product question.** Is runtime acquisition core to the product, or should it
be a separate installer/container with a small, explicit support matrix? The
answer changes what "install" means and what the release gate must prove.

**Falsifier.** A stranger installs from the wheel on a clean machine, runs the
demo, and gets a URL and an answer in under 10 minutes with no flags, on three
hosts, in CI. Until that runs, the distribution is a hypothesis.

---

## G6 — Evidence is fragmented, single-tenant, and not tamper-evident

**What it is.** Config, quota, audit, crossings, decisions, requests and runner
tasks are separate files with separate writers and parsers. The crossing ledger is
append-only and fsynced before the call — good — but it is a local JSONL file with
no hash chain, no signature, and no rotation. It is owner-only; a local admin can
edit it. For "show me the receipt," that is a record, not yet evidence.

**Evidence.**
- `privacy/crossing.py`: append-only JSONL, `0600`, fsync, prepared before the
  call; no hash chain, no signature, no rotation; reads load a bounded tail.
- `privacy/audit.py`: rotates at 8 MB by archiving; fingerprints secrets. Good.
- `core/request_log.py`, `core/decisions.py`, `core/quota.py`: separate JSONL/JSON
  stores; `docs/STATUS.md`: "State is single-process files… Fine for one gateway."
- `docs/ARCHITECTURE-LENS.md` D3: records carry a `tenant` field defaulting to
  `local`; the storage layer is still single-tenant.

**Current cost.** Debugging a run means reading several files; the dashboard and
CLI can disagree if one parser drifts. The site/release drift is the same disease
on the docs side.

**Future limit.** Multi-user, approval-before-crossing, per-team policy and a
hosted offering all need a real event store, access control per tenant, retention,
and tamper-evidence. The current design is a sound single-operator prototype, not
an enterprise substrate.

**The product question.** Is the ledger a local audit convenience or a compliance
artifact? If the latter, it needs a chain/signature and a verify command before an
enterprise conversation, not after.

**Falsifier.** A security reviewer accepts the current ledger as evidence of what
left, with a local admin able to edit it. Unlikely.

---

## G7 — The model contract is surprising

**What it is.** `/v1/models` advertises remote model ids, and `resolve_model()`
maps them to a remote target. But a prose request with `model: "provider/model"`
still runs the local worker first; the remote is used only if the worker delegates.
A tool turn with a remote target is a 400. A client that selects a remote model
does not get what the native API means by that selection.

**Evidence.**
- `gateway/resolve.py`: provider name or `provider/model` → `kind="remote"`.
- `core/router.py::_chat_messages`: the worker runs before `_delegate`; the
  target only selects the chain.
- `core/router.py::_relay_agentic`: remote target → 400 with the "remote tool
  relay is retired" message.
- `tests/harness_surface_test.py::test_model_catalog_advertises_the_worker_and_remotes`
  asserts every advertised id returns 200; it does not assert the remote was
  actually used.

**Current cost.** Harness compatibility friction. A caller asking for a frontier
model may get a local answer, or a 400 on a tool turn. The catalog invites the
selection it cannot honour.

**Future limit.** OpenAI/Anthropic SDK users expect `model` to select. Every
surprise is a support ticket and a reason to point the harness elsewhere.

**The product question.** Either restrict the supported ids to `router` and
`local` and reject remote names with a clear 400, or implement a real "remote"
mode that skips the worker but still gates a worker-authored brief. The current
in-between is the worst of both.

**Falsifier.** A harness vendor reads the catalog and the docs and correctly
predicts which model answers. Today, they would not.

## G8 — The one-line protocol caps a strong worker

**What it is.** `DELEGATE` is one line by construction. `decision.extract_delegate_reason`
matches `(.+)$` under `re.MULTILINE`, so everything after the first newline is
discarded (`core/brief.py` says this explicitly). A 256k/512k worker can write a
structured, self-sufficient brief — sections, acceptance criteria, a diff — and
the protocol cannot carry it. The router can attach material the brief points at,
but that is a repair, not authorship.

**Why it matters.** The one-line rule was a sensible constraint for a small model
and a simple parser. With a strong worker it becomes the bottleneck: the worker is
capable of a better handover than the router can accept. The privacy floor and the
4,000-character cap do not require one line; they require a bounded, worker-authored
artifact.

**The product question.** Does the handover become a structured brief (still
worker-authored, still gated, still capped) when the target worker can write one?
If yes, this is a protocol change with a migration and a new parser, not a prompt
tweak. If no, the product is deliberately capping the worker at the one-line era.

**Falsifier.** A strong worker writes a better brief in one line than a structured
format would allow. Unlikely, but the experiment is cheap.

---

## Second tier — real, but not the first fight

- **Operational, not the bet: `maxCost` is inert without pricing.** `core/policy.py::budget_for`
  returns a plain token ceiling with `price_enforced=False` when a provider has no
  pricing; the router does not warn. A user who sets a dollar cap gets 4,096
  tokens, not a dollar cap. The ledger's cost is a 4-chars/token estimate,
  reconciled only after the call. Fix it for hygiene; do not build the product
  story on it.
- **`nCtx` changes the worker.** Above 4,096 llama.cpp swaps Phi's long-rope
  factors and calls come back as prose (15/15 at 4,096; 0/20 at 8,192). The small
  window is a product decision, not just a config.
- **The borrowed plan is untrusted advice.** A compromised or prompt-injected
  remote can steer local tool calls. The docs say the caller's rules win; the
  caller's rules are an 18 % excerpt and there is no deterministic tool-call
  policy. This is a future security review item, not a current observed exploit.
- **The harness's system prompt is bounded.** Critical rules at the edges survive;
  the middle may not. The harness still owns execution, but the worker chooses the
  call. This is another reason tool turns can fail for reasons that look like model
  quality.
- **No telemetry, by principle.** Good for privacy; bad for knowing why installs
  fail or which harnesses work. The beta's "10 external installs" metric has no
  instrument. An opt-in, local-first feedback channel is a product gap, not a
  contradiction of the principle.
- **The two-line protocol is a ceiling for M12.** `DELEGATE` / `ASK` worked for
  one worker and one remote. A subagent layer, a message bus and MCP need a
  richer contract; the docs already say M12 waits for a known-good worker.

---

## The second decision that matters most

B1–B3 come first: the lifecycle boundary and control are the bet. Once those are
settled, the next strategic choice is the tool turn.

**What role does Outfall play in a tool turn?**

| If Outfall is the model in the loop | If Outfall is the policy layer |
|---|---|
| the worker must choose tools; the target-class number is the release gate, not the 4B baseline | the harness keeps its model; Outfall inspects/authorises calls and records what would cross |
| the fine-tune is on the critical path | the fine-tune is a separate worker capability |
| the local tool relay is the product | the local tool relay is one mode, not the architecture |
| the 4 K window and compaction are core | the boundary, not the context, is core |

This is a lead decision, informed by the Architect. It changes the release gate,
the roadmap, and the public story. The current architecture is an unstable
compromise between the two: it replaces the harness's model but calls the harness
the owner of the loop.

---

## Hard rules vs open experiments

This is a research product; the architecture should not pretend to be settled.
But "no hard rules" is not the same as "no invariants." The promise needs a small
set of rules that cannot be traded away while the rest is explored; everything
else should be labelled as an experiment, with the target worker class and the
measurement that would settle it.

**Hard rules — the promise breaks if these change:**

1. **The worker authors what crosses.** The frontier never receives the harness
   conversation.
2. **The gate is deterministic, on the path, before the call.** Private never
   crosses.
3. **The boundary covers the whole lifecycle:** inference, attached material,
   training-data export, and the model coming back. A crossing is recorded before
   it happens.
4. **The user can see and decide a crossing before it happens** — or explicitly
   hand that decision to a policy. A receipt after the fact is not control.
5. **The ledger is prepared before the call.** An unwritable ledger blocks.
6. **The harness executes tools; the router never does.**
7. **The worker model and the frontier are swappable.**
8. **A public claim never exceeds the mechanism.**

**Open experiments — the architecture is allowed to change:**

- **Context strategy:** full 256k/512k context vs compacted prompts; prefill
  latency and compute cost, not just accuracy.
- **Tool-turn role:** model in the loop vs policy/egress layer around the
  harness's model.
- **Brief format:** one-line `DELEGATE` vs a structured, bounded, worker-authored
  handover.
- **Gate semantics:** pattern-only vs semantic classification vs a per-crossing
  user review.
- **Worker host:** on-device vs on-prem vs a machine the user controls; the
  definition of "local."
- **Lessons and fine-tune:** static dataset vs per-user lessons loop; whether a
  target-class stock model makes the fine-tune optional.
- **Storage and tenancy:** single-operator files vs an event store; whether the
  ledger is a local record or a compliance artifact.
- **Model selection contract:** `router`/`local` only vs a real remote mode that
  skips the worker but still gates.

The current docs mostly agree with this split. What is missing is one place that
says which is which, so a research experiment cannot silently become a product
promise. This memo is that place for the architecture conversation.

---

## Recommended sequence (product)

1. **Prove the wheel and the install** — clean-container `USER-JOURNEY` §6 in CI,
   then PyPI, tag, site. This is the current release and the user's focus.
2. **Close the lifecycle boundary** — a training-export gate, ledger and consent
   before any user-data sandbox run, plus a pre-flight approve/deny for material
   and training exports. This is B1 + B2, and it is the bet's missing half.
3. **Choose the personalization path** — local lessons/memory first, opt-in
   sandbox weights second. B3 decides whether training is the default or the
   exception.
4. **Name the target worker class** — model size, 256k/512k context, host, memory.
   The 4B/4K baseline is not the product.
5. **Decide the tool-turn role** — model-in-the-loop or policy layer. Do this
   before another fine-tune run, because it determines whether the target-class
   tool number is the release bar or a worker-side metric.
6. **Narrow or deepen the privacy claim** — the claim must cover inference and
   training. Either say "recognised sensitive detail" everywhere and add a
   review, or invest in semantic classification. Open the one-line protocol
   question at the same time: a structured brief for a strong worker, still gated
   and capped.
7. **Make the ledger evidence** — hash-chain/sign it, rotate it, add a verify
   command, and include training exports in the same record.
8. **Fix the model contract and measure the real path** — restrict ids or
   implement a real remote mode; add an install E2E and a harness E2E with the
   target worker.

---

## What would prove this wrong

- A 256k/512k worker clears the bar on a real harness tool turn, not just the
  fixture, with the current prompt, grammar and context pack. G1 weakens and
  G2's competence cost weakens; the protocol, hardware and privacy gaps remain.
- A stranger installs from the wheel on three hosts, under 10 minutes, no flags,
  in CI. G5 weakens.
- A security reviewer accepts the current ledger and the 23-case corpus as
  evidence. G3 and G6 weaken.
- Beta users use prose turns only and never ask for the tool loop. G2 is not the
  product; the tool-turn roadmap can wait.

---

## Left open

- The fine-tune's real ceiling: does authorship improve with training, or is the
  one-line protocol itself the limit?
- Whether a deterministic brief builder can be good enough to make the worker's
  authorship a refinement rather than a requirement.
- Whether "local" must mean on-device for the buyer, or a machine they control is
  enough (the codespace host already stretches the word).
- The enterprise storage decision: stay file-based with a tenant field, or move to
  a real event store before the first multi-user design partner.
- Whether a third-party sandbox (Colab, Kaggle) may ever see the user's corpus, or
  only a synthetic/generalized dataset, with the real training on a host the user
  controls.
- Whether personalization is mostly local memory (notes, context, retrieval) or
  weight updates. The first is private by construction; the second needs B1.
- The provider-trust model for sandbox training: what the sandbox sees, for how
  long, and how deletion is proven.
