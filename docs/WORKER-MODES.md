# Worker Modes — the two ways a task gets done

**Status:** Mode 1 shipped and verified · Mode 2 shipped, including worker-authored
delegation (§5) · Subagents not started

This is the product picture. Everything else in `docs/` is detail under it.

---

## 0. The one idea

**The local worker is the agent. Frontier models are capability it borrows.**

Both modes obey the same rule, and it is the only invariant that matters:

> **The worker authors every byte that leaves the machine.**

Consequences that follow from that rule, and which we should refuse to trade away:

- The external model receives a **description of the problem**, not the machine.
- A weak or untrained worker produces a *blunter brief* — never a leak. Quality is
  bought by better workers; safety is not bought by better workers.
- The deterministic gate (`privacy/generalise.py` → `detector.py`) is the **floor
  under** that authorship, not the authorship itself. It is a guarantee, not the
  feature.

The last point is the one most easily lost. A product whose story is "we regex your
prompt" is a scrubber. The scrubber is worth having and worth keeping, but it is the
part we could have bought off-the-shelf. The worker writing the brief is the part
that is ours.

---

## 1. Mode 1 — Guide *(the worker does the work)*

> **Only the worker touches the machine. It borrows *instruction*, not labour.**

The worker is stuck on *how* to do something with its own tools. It asks a teacher
for a **guide**, receives the whole answer as a `.md` document, and then applies
that guide locally to completion.

Worked example:

```
user  → "how do I fine-tune the kernel on Fedora?"
worker → needs the procedure, not the answer
guide  ← teacher returns: AID / # guide / 1. install kernel-devel …
worker → executes each step against the local machine, locally
result → kernel configured. Nothing about this machine was ever transmitted.
```

Properties:

- **Nothing task-specific leaves.** The only outbound payload is a goal-shaped
  envelope: `{goal, tools, attempt, errorClass}`. No conversation, no file
  contents, no paths that survived the floor.
- **Repeat cost → \$0, while the note is fresh.** A knowledge note keyed on a
  normalised goal signature is served locally next time, so the same task never
  leaves twice. After `stalenessDays` (default 30) a note is deliberately
  **re-asked** rather than trusted — the guide may have gone stale. So the saving is
  real but not permanent, which is the honest version of "it gets cheaper over time".
- **The frontier model never sees the machine, even transiently.**
- Latency is the price: a round trip before any work starts.

Shipped as `ASK`/`AID` — see `docs/ASK-SPEC.md` for envelope format, knowledge
directory and audit schema. 19 tests in `tests/ask_test.py`.

**Verified** (teacher payload captured with a planted marker in the user's message):

```
[system] You are the teacher inside Outfall… You do NOT execute anything — you
         return a concise instruction the worker follows locally.
[user]   ASK envelope: {"attempt":null,"errorClass":null,
                        "goal":"how do I tune the kernel? read [file] token ZEBRAFISH9",
                        "tools":[]}

  machine path leaked: False     ← generalised to [file] by the floor
```

### Known limitation

The worker **no longer emits `ASK` automatically.** Automatic asking needed the
hand-rolled tool loop that was deliberately deleted (§7b of `history/HANDOFF.md`), so today
Mode 1 is reachable only when the user asks for it: `?ask …` on the CLI, or
`target: {mode: "ask"}` from a harness.

This is a real gap against the vision. In the full picture the worker discovers it
is stuck and asks unprompted. Restoring that needs a turn boundary — which is M12
(§4), not a prompt change.

---

## 2. Mode 2 — Delegated *(the frontier model does the work)*

> **The worker writes the brief, then runs a frontier model against it.**

The task genuinely needs stronger reasoning. The worker writes a **brief** — a
complete, actionable description of the work, written for a model that cannot see
this machine — and then drives a frontier model with it.

Worked example:

```
user   → "refactor src/auth/login.ts in the acme-portal repo — it sends full
          card numbers to our payments API and leaks them on the error path"
worker → writes: "refactor an authentication module that logs full card numbers to
          a payments API and leaks them on the error path. Return a diff."
worker → spawns a subagent process, points it at the frontier model, streams back
result → diff applied locally. The frontier model saw a task, not a repository.
```

Properties:

- **The brief is the payload.** Not the conversation. The worker decides what the
  remote model is told, and the remote model is told only that.
- **Subagent.** The worker creates a child process/agent to run the frontier model,
  so the frontier's output streams back into a local execution rather than replacing
  it. The worker keeps ownership of the machine throughout.
- **The floor still runs** on the brief — a guarantee, not the mechanism.

Shipped: the worker prompt, the delegation chain, target matching, quotas,
provider failover, cost accounting, the floor, and the permission ceiling that
bounds the handover (`core/handover.py`, 2026-10-28). The authorship defect in
§5 is fixed and pinned by regression tests.

---

## 3. What makes the worker good

The worker's craft is **authorship** — writing a prompt that a stranger can act on
without learning anything about you. Concretely:

- **Complete.** The remote model cannot ask a follow-up question. The brief must
  carry the work itself: what to produce, technique, the failure to fix.
- **De-identified.** Machine specifics describe the *setup*, not the *problem*:
  not `src/auth/login.ts in acme-portal` but "an authentication module that sends
  full card numbers to a payments API".
- **Honest about difficulty.** Delegating is not failure; answering directly is
  preferred, so the worker's judgement of when to escalate is part of its skill.

**Any local model can be the worker.** Outfall's fine-tune is deliberately *light* —
it shapes identity and authorship, not new capability — so a 3B and a 7B are both
legitimate workers. That is not the current focus; it is the reason the worker
interface is two protocol lines rather than a tool schema.

Measured, and worth repeating because it is counter-intuitive: **a 3B and a 7B
worker both leak nothing.** Safety is a function of the floor, not the hardware.
Better hardware buys a better brief, not a safer one.

---

## 4. Roadmap mapping

| Piece | Mode | State |
|---|---|---|
| Worker prompt + DELEGATE contract | 2 | shipped |
| Delegation chain, quotas, failover, cost | 2 | shipped |
| Deterministic floor (generalise → redact → block) | both | shipped |
| `ASK`/`AID` teacher chain, knowledge directory | 1 | shipped; user-triggered, bounded prose auto-ask, and relay `teacher.autoAsk` |
| **Worker authors the payload** | 2 | **shipped — §5** |
| Worker auto-asks when stuck | 1 | shipped — prose (an `ASK` line) and relay (a failed tool result, `teacher.autoAsk`) |
| Subagent process per delegation | 2 | not started (M12) |
| Light fine-tune of the worker | both | spec + dataset + Kaggle runs; **no scored adapter yet** |

M12 (agent-to-agent layer, typed message bus, MCP) is where the subagent work
lands. See `docs/history/PYTHON-MIGRATION.md`.

---

## 5. Delegation authorship — was broken, now fixed

**Mode 2 did not do what this document described.** The worker's brief was
discarded before the request was made, so the worker was a routing decision and not
an author. Fixed on 2026-10-10; this section stays because the failure is
instructive and the regression tests it produced are the point.

### What was wrong — two defects, not one

`_run_worker` returned a bare `None` to mean "delegate", formatting the brief into
the event payload and then dropping it. So `_delegate` never received it.

`_delegate` then built the outbound from the conversation:

```python
context_messages = [m for m in state.messages if m.get("role") != "system"]
```

`state.messages` holds the original transcript. The brief was used for exactly one
thing — `_build_chain(message, …)`, choosing *which* provider to call.

Caught by planting a marker in the brief and capturing the provider call:

```
worker wrote a brief containing 'ZEBRAFISH9'
  brief marker present in outbound payload: False   ← the brief was dropped
  machine path 'src/auth/login.ts' present:  False  ← floor removed it
  placeholder '[file]' present:             True   ← floor did all the work
```

The remote received the **regex-reduced original user text**. This contradicted the
worker prompt's own words — *"That line is the only thing the external model sees"* —
and made the fine-tune worthless, since it would train output thrown away before the
request left.

### The fix

The brief is carried on `WorkerState.delegate_brief` across the `_run_worker` →
`_delegate` boundary, and becomes the payload. The floor stays underneath it.

**Verified** — weak worker that restates machine context in its brief:

```
brief: "refactor an authentication module in /home/dana/work/acme-portal that
        logs full card numbers …, email alice@corp.com"

provider received:
  refactor an authentication module in [file] that logs full card numbers to a
  payments API and leaks them on the error path, email [email]

  raw home path survived: False      raw email survived: False
  audit charsIn: 79 (the brief), messagesIn: 1
```

Before the fix the same worker produced a 618-character conversation payload.

### Regression tests that now exist

Three, in `tests/router_tools_test.py`:

- `test_the_workers_brief_is_what_reaches_the_remote` — a marker in the brief must
  appear in the provider call. **This is the assertion whose absence let the bug
  ship.** Confirmed to fail against the old code.
- `test_the_users_own_words_do_not_cross_on_delegation` — the user's message stays
  local by default.
- `test_no_local_worker_means_no_handover_and_no_crossing` — the old fallback
  ("nobody authored a brief, so forward the conversation") is **gone**. A
  remote-only install gets a normal completion and a `crossing_skipped` event;
  a missing author is not permission.

Four existing privacy tests were rewritten. They had put the secret in the *user
message* and relied on the transcript being forwarded — an artifact of the bug. The
secret now lives in the **brief**, which is the real threat: an untrained worker
restating context. That makes them test what actually matters, and it is why the
floor is still demonstrably on the harness path.

### The risk this left, and how it closed

Forwarding only the brief means **the brief must be self-sufficient**. If a task
needs the actual content — a document to summarise, a diff to review — and the
worker writes a brief that references it without including it, the remote model
cannot do the work. Nothing fails when that happens: the provider is called, billed,
and answers about a document it never saw.

The plan of record was to reinforce the prompt, which is why this stayed open for
months: a prompt change needs validating against a real model on *meaning*, not
shape (`history/HANDOFF.md` §7b — a single-token edit once made a model emit `NO` as every
answer), and that needs a GPU.

**`core/brief.py` closes it the way the privacy gate closed its own version of this
problem.** The prompt asks the worker to generalise and `privacy/generalise.py` is
the floor underneath, because a property that only holds when the model cooperates
is not a property. Self-sufficiency is the same shape of claim, so it gets the same
shape of answer: ask in the prompt, check deterministically, repair without the
model.

The check is pure (`inspect_brief`): does the brief point at material by position or
possession — "the document I gave you", "this traceback", "review the above" — and
if so, did it carry that material? Both halves are decidable from text.

**What splits the repair in two is the protocol, not a preference.** `DELEGATE` is
one line by construction (`decision.extract_delegate_reason` matches `(.+)$` under
`re.MULTILINE`), so **a worker cannot paste a multi-line document into its brief**,
and a nudge telling it to would be asking for something the protocol discards:

| situation | repair | why |
|---|---|---|
| the material is in the conversation | `_delegate` attaches it under the brief | the worker could not have carried it in one line, so no turn is spent asking |
| nothing is there to attach | one corrective turn (`brief_nudge`) | a short paste *does* fit on one line, and only the worker can supply it |

The brief stays first and stays the request, and only the material it pointed at
travels with it — the caller's other turns and the harness's system prompt still do
not (a relay turn replaces that prompt with the worker's own; it never forwards
it). That is the line between repairing a brief and reverting to forwarding the
conversation, which is the bug this whole section is about. The gate runs over the
result either way, so an attached document is redacted exactly like an authored
brief (`tests/brief_test.py::test_the_gate_runs_over_attached_material`).

Pinned by 46 tests in `tests/brief_test.py`; the six router-level ones all fail
against the pre-repair behaviour. `R34` in [`FINE-TUNE-RULES.md`](FINE-TUNE-RULES.md)
makes the same check a build-time gate on the dataset, because a label that needs the
repair would train the worker to rely on it.

**What is not claimed.** The detector is a heuristic over English phrasing, and the
prompt itself was left alone deliberately — per `R30`, shipping a mechanism buys the
right to say "this should help"; only a measurement buys "this helped by *n*". What
*is* claimed is narrower and verified: an unanswerable request is no longer sent
silently, and when one is repaired the dashboard says so (`brief_incomplete`).

### The permission boundary around the handover (2026-10)

Authorship says *who* writes the outbound text. It does not bound *how much* of
the private task that text may carry, and it does not record the decision. Four
pieces close that:

- **`core/handover.py` — a deterministic ceiling.** Empty, whole-task and
  over-4,000-character handovers are refused; attached material is capped at 25%
  of the private context and at 4,000 characters total. One corrective turn,
  then the task stays. `is_whole_task` catches an exact copy, a task embedded in
  a longer brief, and a light reword that keeps ≥90% of the task's words at ≥80%
  of its length. The worker never gets to decide that "send everything" is the
  safe fallback.
- **`privacy/crossing.py` — the record before the crossing.** Every remote
  attempt writes a `prepared` line containing the exact sanitized payload, the
  worker's reason, task/crossed/payload character counts, kept fraction, token
  comparison and cost arithmetic. Only after that write is durable is the
  provider called; a `result` line follows with latency, tokens and outcome. If
  the prepared line cannot be written, the provider is never called. The ledger
  is owner-only (`0600`), append-only, and has no off switch — `privacy.enabled`
  turns off redaction, not the record.
- **Private tasks never cross.** `x-outfall-private: true` or
  `{"outfall": {"private": true}}` (or `privacy.defaultPrivate`) short-circuits
  before the sanitizer and before any provider. The worker gets one nudge, then
  the caller is told nothing left. The same holds when the router cannot decide:
  an empty handover with a reason is a valid outcome, and a refused crossing is
  a normal completion, not an `error`/500.
- **Tool turns stay local.** An agentic turn carries the harness's conversation,
  not a worker-authored handover, so there is nothing thin to send. Remote tool
  relay was retired; an explicit remote tools target returns 400. The local
  worker relays calls and the harness owns the loop.

Pinned by `tests/handover_test.py` (private, default-private, unwritable ledger,
whole-task brief, gate block, record-before-send ordering, retry reuses only the
thin handover) and the wire-level tests in `tests/harness_surface_test.py`.

---

## 6. No remote model, no delegation — the worker handles everything

**Delegation is only offered where it can go.** With no external provider
configured the router is a local-first router, not a broken one, and it says so
in three places:

- **The prompt is remote-aware.** `default_worker_prompt` builds a different
  instruction set when `remotes` is empty: "No external model is configured on
  this machine — you are the only model, so you handle every request yourself,
  including the hard ones. Never reply DELEGATE." The escalation paragraph is not
  merely softened; it is absent, so a small model is never told it has a way out.
- **The router enforces it structurally.** A `DELEGATE` line with nothing to
  delegate to is not an escalation: the worker is told, in its own conversation,
  that no external model exists, and gets exactly one corrective turn
  (`WorkerState.solo`, bounded the same way the ask recovery is). It usually
  answers the question on that turn.
- **No provider is not an error.** Every remaining path — a worker that hands off
  twice, an empty reply, an `ASK` with no teacher — returns a normal completion
  plus a `fallback` event, not an `error` event. A harness sees text and a 200,
  where it used to see
  `{"error":{"message":"Task was delegated but no remote provider is configured."}}`
  and a 500 for questions as ordinary as "what model are you".

The same rule reaches `?ask`: the knowledge cache is local, so it is consulted
before the teacher check and serves even with no provider configured. Previously
that path returned an error before recall, which made "no remote" indistinguishable
from "no answer exists at all".

**Protocol syntax never reaches the client as prose.** `strip_control_tokens`
only strips `DELEGATE`, so an `ASK` line the router could not route was returned
as if the worker had answered it — a line of JSON to the user. An unanswerable
`ASK` now falls through to escalation (when remotes exist) or to the solo path
(when they do not). `test_auto_ask_is_bounded_to_one_recovery_turn` was green
against the leak: it asserted one provider call, which is also what you get when
the escalation quietly never happens.

---

## 7. Where the harness sits — the local tool relay

Modes 1 and 2 describe what the *router* decides. A coding harness (DeepSeek
Harness, or anything else that speaks OpenAI) is a third party with its own
claim, and the two have to be stated together or the picture is wrong.

**In an agentic turn the router is not the agent.** The harness owns the loop,
the session and the tool execution. A request that carries `tools` — or tool
history — is relayed: the tool definitions go to the local worker compacted for
its window, `tool` / `assistant.tool_calls` (or Anthropic `tool_use` /
`tool_result`) history is preserved, and `tool_calls` come back with
`finish_reason: "tool_calls"`. Nothing is executed server-side. The harness's
**system prompt is kept as a bounded caller-context excerpt** inside Outfall's
worker prompt: the worker is Outfall's own model and keeps that identity instead
of adopting whichever harness happens to be driving it, but it still sees the
project's rules. `core/context_pack.py` adds a deterministic current-state block
(goal, live request, progress, last result, working directory) and compacts old
turns and large results before refusing a turn. `test_tool_lines_in_worker_text_are_inert`
still holds: model text is inert here, always.

**Tool turns are local-only.** There is no worker-authored handover in an
agentic turn — the conversation is the harness's, and sending it would be the
whole-task fallback this product forbids. So the router does not call a remote
for a tools request: the local worker relays the call, and the harness owns the
loop. An explicit remote tools target returns 400 rather than silently rerouting.
The old remote-relay path (gate over the whole conversation, rehydrated tool
arguments) was retired with this change; local tool arguments reach the harness
byte-for-byte.

The worker's authorship matters on the Mode 2 `DELEGATE` path, where the worker
writes what leaves. One rule: if the worker did not author a thin handover,
nothing crosses. A stuck worker on a tool turn may author exactly that — a
one-line brief that borrows a plan — and `model: "local"` turns even that off.

**What this changes for the worker's job.** With a harness in front, an agentic
turn asks the worker to *act*: pick a tool, emit a call, read the result. That is
a different skill from "answer, or write `DELEGATE`", and it is the skill the
fine-tune has to teach — tool-call trajectories, not just escalation
classification. A worker that cannot emit a well-formed call leaves the harness
with prose where it expected a call.

**What it needs from the install, honestly.** A small worker has a small context,
and a harness's default tool surface is large — dsh's stock profile mounts 25
tools, whose schemas alone are ~26 KB. Asking a 4096-token worker to hold that
gets the prompt truncated by the runtime and an answer written from a
half-rendered tool set. The router refuses that turn with the numbers instead
(`HARNESS-INTEGRATION.md` §8), and the fix is one of two: a narrower tool set or a
larger `local.nCtx`. A remote is not an option for a tool turn — the turn never
leaves the machine.

---

## 8. What we are not claiming

Kept honest deliberately, because this document is the thing most likely to drift
into a sales pitch:

- The floor **removes recognised patterns, not meaning.** A person's name, a date of
  birth, or prose describing the business will pass through. The PII scenario on the
  marketing site shows exactly that, marked as kept.
- The floor does **not rephrase.** It produces the user's sentence with holes, not a
  brief written for a stranger. That gap is what the worker's authorship closes.
- No cost-savings percentage. It depends entirely on the workload.
- Mode 2's brief must be self-sufficient. A worker that writes "summarise the
  document I gave you" instead of including the document produces an unusable
  request. See §5.