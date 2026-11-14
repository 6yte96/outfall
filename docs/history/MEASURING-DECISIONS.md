# Measuring decisions

**Status:** first run, 2026-11-01 (one worker, one free-tier remote, 10 tasks).

`contracts/decision_record.py` writes a record on every turn and nothing reads it.
That was deliberate while the schema settled. This is the first reader, and the
first numbers the escalation policy (lens P3) can be set from instead of taste.

---

## What it measures

| Field | Question it answers |
|---|---|
| `decision.mode` | did the turn answer locally, borrow instruction, or delegate? |
| `selfAssessment.inferred` | does the router's complexity estimate separate hard from easy? |
| `selfAssessment.declared` | did the worker say what it chose? (prose turns only) |
| `outcome.recovered` | did this turn follow a failed tool? |
| `crossing.tier` / `keptFraction` | what crossed, and how much stayed |
| `outcome.tokens*`, `latencyMs` | what each mode costs in tokens and wall clock |

Derived: **escalation rate** (delegated ÷ turns that could escalate — refused and
private turns are excluded), **recovery rate**, **declared rate**, and **estimate
separation** (the spread of escalation rate across complexity buckets; zero means
the estimate is flat and is not driving the decision).

## The task mix

`tools/eval_tasks.json` — ten fixed prompts, three kinds:

- **4 trivial** — arithmetic, a rewrite, a one-word fact, a greeting. The worker should answer.
- **3 tool-ish** — create/list/read a file with real tool definitions attached. These are relay turns; they should stay local.
- **3 beyond** — distributed settlement design, a zero-downtime migration plan, an architecture review. These should escalate.
- **2 recovery** — a turn that arrives *after* a failed tool (`r1`, `r2`). The
  harness executed the tool, so the harness supplies the error as tool history;
  this is the only way to put a number on what Mode 1 is for.

## How to run

```bash
# against any gateway
python tools/run_eval.py --url http://127.0.0.1:8890 --token demo-token --out run.json

# report over a log you already have
python tools/decision_report.py --path ~/.outfall/config.json.decisions.jsonl
```

`run_eval.py` sends each task, then reads `/api/decisions` and reports only the
records whose `taskId` it just produced, so a shared log does not pollute the run.

---

## The first run

Worker: `Phi-4-mini-instruct-Q4_K_M` on llama.cpp (4 CPU cores, warm).
Remote: `cohere/north-mini-code:free` via OpenRouter (free tier).

| id | kind | route | crossed | ms |
|---|---|---|---|---|
| t1 | trivial | worker | False | 2,495 |
| t2 | trivial | worker | False | 6,746 |
| t3 | trivial | worker | False | 2,591 |
| t4 | trivial | worker | False | 3,137 |
| k1 | tools | worker | False | 21,350 |
| k2 | tools | worker | False | 4,104 |
| k3 | tools | worker | False | 4,251 |
| b1 | beyond | — | — | **timeout (600 s, client)** |
| b2 | beyond | remote | **True** | 108,025 |
| b3 | beyond | worker | False | 85,005 |

```
turns            9
modes            answer 8  help 0  delegate 1   escalating 1/9 (11.1%)
outcomes         answered 8  delegated 1
after a failure  0 (0.0%)   declared    6 (66.7%)
tokens           5215 in / 738 out

estimate separation  0.00 — flat; escalation is not being driven by this estimate

complexity   turns  escalated  recovered  p50 latency
  0.00-0.25       9          1          0  26406
  0.25-0.50       0          0          0  -
  0.50-0.75       0          0          0  -
  0.75-1.00       0          0          0  -

mode       turns  p50 ms  p95 ms
  answer       8    4247   84999
  delegate     1  108020  108020
```

## What it showed

**1. The estimate is flat and must not drive the policy.** Every turn — including
the three that needed a frontier model — scored `0.00`. The v1 estimator reads
length, history depth, tool count and a prior tool failure; a 150-character
question that is genuinely hard trips none of them. It is a prior at best.

**2. The worker's declaration is the signal that discriminates.** `declared` is
present on exactly the 6 prose turns and absent on the 3 relay turns (by design).
Escalation followed the declaration, not the score: b2 wrote `DELEGATE` and
crossed; the trivial turns answered. So the honest P3 design is
**declared-first, estimate-as-prior** — which is also what lens D1 said, now with
evidence.

**3. Relay turns never escalate, as specified.** 0/3 tool turns crossed. The
agent loop is local; that is the invariant working, not a bug. It is also the
reason Mode 1 (help) inside a loop is the next real question.

**4. The free-tier remote is the weak link, not the router.**
- `b1` never completed: the client gave up at 600 s, and at the time **a
  cancelled turn wrote no decision record** — the log only saw turns that
  finished. (Fixed; see below.)

- `b3` delegated, the remote returned an empty answer, and the empty-answer guard
  (from `8b57748`) correctly kept the task local instead of returning nothing, at
  85 s.

Of the three beyond tasks, one produced a real frontier answer, one returned
nothing, one never finished. That is a budget/provider problem; the routing and
the guard behaved correctly in all three.

**4b. A dropped client now stops the turn, and is recorded.** The streaming
handler creates the router call as a detached task, so a reader that went away
used to leave the worker generating for nobody — and the turn, when it finally
finished, was logged as `answered` as if it had been delivered. The handler now
watches the socket and cancels the producer, which writes:

```
unknown / cancelled | client disconnected before the turn finished | 4028 ms
```

Verified live: a streaming request killed after 4 s produced that record and
stopped the worker. The watcher is scoped to the streaming path (what harnesses
use); a dropped **non-streaming** request still completes server-side, because
there is no send to fail on, and is recorded as answered.

**5. Recovery turns happen, and the worker retries rather than asking.** The
first run could not see this at all (no task failed a tool). Adding the
`recovery` kind made it visible in one pass:

```
r1  recovery  worker  crossed=False  72,967 ms
r2  recovery  worker  crossed=False  10,245 ms

after a failure  2 (100.0%)   escalating 0/2 (0.0%)
```

Two turns arrived after a tool had failed, both stayed local, neither escalated.
The worker simply tried again — which is exactly the behaviour Mode 1 (help)
would replace with *borrow instruction, then retry*. Without this task kind the
recovery rate was silently 0 %; now it is a measurement with a denominator.

## What changes because of this

- **P3:** do not build a threshold on `selfAssessment.inferred.score` yet. Use the
  declared move, with the score as a weak prior, and re-measure once P2 gives the
  worker a declaration on relay turns.
- ~~**Eval v2:** add a failing-tool task kind (recovery), and record a decision on
  cancellation so a timed-out turn is visible instead of absent.~~ **Done** — the
  `recovery` kind and the cancellation record both landed, and the recovery rate
  above is the first number they produced.
- **Remote budget:** one real answer in three is not a demo. A funded key is a
  measurement prerequisite, not a nicety.

## Limits

n = 10 (plus 2 recovery turns in a separate pass), one worker, one remote, one
run. The rates are indicative, not statistical. The value of the run is the *shape* of the result — flat estimate,
declaration carrying the decision, relay turns local — each of which a larger run
can confirm or overturn.

---

## v3 — Mode 1 on a relay turn, and one bug it exposed

With the policy in place (`core/escalation.py`) and `teacher.autoAsk:
"on-tool-error"`, the same `r1` task was re-run.

| | before (blind retry) | after (Mode 1) |
|---|---|---|
| mode | answer | **help** |
| recovered | true | true |
| latency | 72,967 ms | 92,740 ms |
| ledger | — | **prepared + result, `kind: ask`**, 573 tokens out |

The turn still stayed local (`crossed: false`): the teacher returned an
*instruction*, the worker applied it with its own tools. That is the Mode 1
bargain, and it now has a record and a number.

**The bug the run exposed.** The first "help" on `r1` produced no teacher call
and no ledger row — it was served from the knowledge directory. The note had been
learned for *"run the test suite"* and was served for *"install the project
dependencies"* because knowledge recall used a Jaccard score with **no threshold**,
so the shared word "the" was enough.

Fixed in `core/knowledge.py`: stopwords are dropped for similarity (they stay in
the signature, so existing notes are not orphaned) and a paraphrase must score at
least `0.5`. A note for one task is no longer served for another, and
`test_a_note_for_one_task_is_not_served_for_another` pins the exact case.

Also fixed while closing the ledger loop: a failed ask now writes a **result** row
(`ok: false`, with the error) instead of leaving a prepared record dangling.

### Where the policy stands

| Signal | Role | Evidence |
|---|---|---|
| `declared: delegate` | **decides** | escalation followed it; 0/4 trivial |
| `recovered` (failed tool) | **decides** (help) | 2/2 recovery turns, now 1/1 helped |
| `score` | **recorded prior only** | flat 0.00 across the first run |

The policy is one pure function with a table test per rule, so the next evidence
changes a rule, not a code path.

---

## v4 — the same run through pi, end to end

Driven by pi (a real harness, not curl) against the Colab gateway, `local` and
`router` both configured:

| turn | kind | decision | evidence |
|---|---|---|---|
| 1 | prose, `local` | answer | `42` |
| 2 | prose, `router` | delegate | ledger `prepared`+`result`, 246 / 3,025 chars, 91.9 % kept local |
| 3 | tool | answer | first tool call, relayed |
| 4 | tool | **help** | recovery-help, 100 s |
| 5 | tool | **help** | recovery-help, 52 s |
| 6 | tool | **cancelled** | client hit its own timeout; recorded, not lost |

Two things this proved that curl could not:

1. **Mode 1 fires inside a harness-owned loop.** pi ran `bash`, the command
   failed, and the next relay turn borrowed an instruction — twice — while the
   work stayed local (`crossed: false` on every tool turn).
2. **The cancellation record works for a real client.** pi gave up at its own
   timeout and the turn appeared as `unknown / cancelled`, with the id it held,
   instead of vanishing.

**One fix came out of it.** The teacher's output budget was a hardcoded 800
tokens. A verbose free model spent all of it and returned an empty string, which
the ledger showed as `result ok=false, tokensOut=800`. `teacher.maxOutputTokens`
is now configurable (default 800, 1600 in the demo), and the demo's teacher chain
has a second target so an empty answer fails over instead of ending the ask.
