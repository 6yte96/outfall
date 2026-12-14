---
type: research
confidence: medium
question: How can Outfall make frontier escalation (hybrid mode) more reliable and effective?
sources:
- /tmp/opencode/research/research_notes/Reliable frontier escalation/escalation-signals-and-routing.md
- /tmp/opencode/research/research_notes/Reliable frontier escalation/planner-executor-patterns.md
- /tmp/opencode/research/research_notes/Reliable frontier escalation/handoff-priming-and-context.md
- /tmp/opencode/research/research_notes/Reliable frontier escalation/reliability-trust-and-measurement.md
created: 2026-12-14
description: Frontier escalation reliability — evidence, Outfall diagnosis, ranked options, 0.3.x and 0.4/0.5 policy, measurement.
generated:
  by: agent:architect
  at: 2026-12-14T00:00:00Z
---

# Trigger frontier escalation on verified failure

Outfall should stop treating the worker's own `DELEGATE` line as the main road
to the frontier. The strongest escalation evidence in the notes is in coding
agents, where a test-triggered cascade cut total GPU-hours by up to **33%** and
still matched the strong model on SWE-bench Verified, nearly matching an oracle
router ([Timeout Cascades, 2026](https://arxiv.org/abs/2611.24324)); Outfall
already has the raw signal (`escalation.Signals.recovered`) and the borrow
mechanism (`tool_plan.decide_tool_turn`), but the signal fires only on recovery
turns with a teacher and can never trigger a plan borrow on its own. The 0.3.x
policy should therefore be: **escalate when an objective check fails** (failing
test, non-zero exit, lint or schema error), allow **one** plan borrow per
harness turn even without a `DELEGATE` line, keep the privacy gate and the
prepared crossing receipt exactly as they are, cap frontier calls per task, and
package the brief with the failing output, the plan so far and the edit-site
context. The two lead ideas should not ship as proposed: an architecture warm-up
is unmeasured and the closest evidence is mixed-to-negative, and a
mention-triggered frontier call is invisible spend for an unproven benefit; an
explicit frontier ask is worth keeping as a user-invoked path. Plan-first
review, post-attempt diff checks, self-consistency and a difficulty classifier
all rank below that, and the classifier should stay a logged prior, never a
trigger. Measure with an oracle-defined "needed help" set, pass@k with and
without the frontier, cost per solved task and latency, on a held-out private
suite plus Terminal-Bench and SWE-bench Pro rather than the contaminated
SWE-bench Verified.

## Outcome signals beat self-report, and two models are enough

The dependable escalation signals are outcome-grounded or distribution-grounded,
not introspective. Calibrating a Qwen2.5-7B agent's step confidence against
episode success raised AUROC from near chance to **0.68–0.85**, and the top-10%
most confident steps succeeded about **4.3×** more often than average ([Can an
Agent Learn to Predict Its Own Failure?,
2026](https://arxiv.org/abs/2610.18614)); but a raw confidence number is not a
calibrated probability, and the recommended practice is to route on the ranking
only after checking on your own traffic that lower-scored answers are wrong more
often ([OpenRouter,
2026](https://openrouter.ai/blog/insights/confidence-thresholds-for-model-escalation-routing/)).
Semantic entropy detects confabulation in meaning space across models and tasks
([Farquhar et al., *Nature*,
2024](https://www.nature.com/articles/s41586-024-07421-0)), but normally costs
**5–10×** more compute; semantic entropy probes recover most of that from a
single generation, reducing the overhead to "almost zero" ([Kossen et al.,
2024](https://arxiv.org/abs/2406.15927)). A query-level difficulty classifier is
a weaker instrument: it allowed up to **40% fewer** large-model calls with no
quality drop ([Hybrid LLM, ICLR 2024](https://arxiv.org/abs/2404.14618)), yet
the cascade analysis shows why difficulty alone is the wrong trigger: extra
depth stops helping when the score reflects shared query difficulty rather than
whether *this* model answered correctly, even at the same AUROC ([Bouchard,
2026](https://arxiv.org/abs/2605.06350)).

The cost-quality results are large and consistent, with the caveat that they are
measured on different benchmarks and model pairs and should not be compared to
each other directly. FrugalGPT matched the best individual model with up to
**98% cost reduction**, or beat GPT-4 by **4%** at the same cost ([Chen,
Zaharia, Zou, 2023](https://arxiv.org/abs/2305.05176)); RouteLLM cut cost by
over **85% on MT-Bench, 45% on MMLU and 35% on GSM8K** while holding **95%** of
GPT-4's performance ([LMSYS, 2024](https://lmsys.org/blog/2024-07-01-routellm));
AutoMix reduced compute by over **50%** for comparable performance ([NeurIPS
2024](https://arxiv.org/abs/2310.12963)). Depth is the part most relevant to
Outfall: two-model cascades improved mean accuracy by **2.1–8.2 percentage
points** over single-model selection, while allowing more than two models failed
to improve accuracy in **118 of 135** comparisons and added at most **0.43 pp**
([Bouchard, 2026](https://arxiv.org/abs/2605.06350)). Two tiers is the practical
design; a third tier is not supported.

Coding is the best-documented domain because tests are a near-oracle deferral
signal. On 36 open-weight models, small models kept up on easy and medium tasks
and failed on hard ones, and a small-first, escalate-on-need policy reached
**33% lower GPU-hour cost** (16.4% on all tasks) without sacrificing accuracy,
nearly matching an oracle task router ([Timeout Cascades,
2026](https://arxiv.org/abs/2611.24324)). A second study on Aider Polyglot
solved **215–222** exercises with escalation versus **205 (91.1%)** for a
settings-matched ten-fast-try baseline ([Escalate on Failure,
2026](https://arxiv.org/abs/2611.38055)). That same study is the best evidence
about *when*: escalating earlier gave no accuracy gain distinguishable from
noise and took longer (2 h 17 min–5 h 00 min versus 2 h 07 min), and starting
the reasoning tries in a **fresh conversation** solved 222 and 219 versus
215–217 when the failed conversation was kept. Both coding papers are recent
preprints with one benchmark each and in-sample tuning, so the direction is
credible and the exact numbers are not a ranking.

What is plausible but unmeasured matters as much. No study measures escalation
in a privacy-gated local-first router where only a redacted brief crosses; no
study measures a judge model's accuracy specifically as an escalation gate; and
no study isolates the value of individual brief elements such as failing test
output or "plan so far." Those are hypotheses, not evidence, and Outfall should
treat them as experiments.

## Priming and packaging are where the gains and the harms both live

Few-shot examples are the best-measured priming lever for small models, but the
effect is strongly model- and task-dependent. On Llama-3.2-3B-Instruct, few-shot
examples contributed **+21.5%** and tool documentation **+5.0%**, while a
227.8M-parameter hypernetwork added **0%**; the 3B model reached **79.7%** of
GPT-5's average performance at roughly **10× lower latency** ([Meta-Tool, ACL
Findings 2026](https://aclanthology.org/2026.findings-acl.492)). LangChain
measured tool-calling jumps from **16% to 52%** for Claude 3 Sonnet and **11% to
75%** for Claude 3 Haiku with three semantically similar examples ([LangChain,
2024](https://www.langchain.com/blog/few-shot-prompting-to-improve-tool-calling-performance)).
The same lever can be worthless or harmful: Llama3.2-1B and Phi-4-Mini-Reasoning
both scored **0%** in a few-shot setting because they produced verbose reasoning
instead of the required single-digit answer ([MDPI Computers,
2026](https://www.mdpi.com/2073-431X/15/7/430)), and on GPT-OSS-20B for Java,
zero-shot pass@1 was **39.57%** while fixed examples scored **14.35%**, with
retrieval-based 3-shot recovering to **40.87%** ([System Prompts for Code
Generation, 2026](https://arxiv.org/html/2602.15228v1)).

The surrounding evidence argues for a compact, stable prompt rather than a
richer one. Roleplay framing reduced accuracy in every small clinical model
tested, with Phi-3 Mini falling from **48.0% to 26.5%** on MedQA ([Prompt
Sensitivity in Small Clinical Models,
2026](https://arxiv.org/html/2603.00917v2)); instruction-retrieval experiments
estimated roughly **−8 percentage points per log-token** of prompt length ([Big
Reasoning with Small Models, 2026](https://arxiv.org/html/2510.13935v1)); and
the best placement result put examples in the system prompt with only the
question in the user message ([LLM Shots, WWW Companion
2025](https://dgraux.github.io/publications/Sys-User-Prompt_PromptEng_2025.pdf)).
Repository context files are not a shortcut around this. A rigorous 2026 study
found LLM-generated AGENTS.md/CLAUDE.md files *reduced* success in **5 of 8**
settings and raised cost about **20%**, with developer-written files still
adding steps ([Gloaguen et al., 2026](https://arxiv.org/abs/2602.11988));
another study found **28.64% lower median runtime** with comparable completion
([2026](https://arxiv.org/abs/2601.20404)); a third found no statistically
significant correctness effect in a low-power ablation
([2026](https://arxiv.org/html/2607.27250)). No controlled study compares a
static system prompt against warm-up turns, and none isolates an "architecture
summary" as priming.

Handoff packaging has better support than architecture priming. Agentless's
hierarchical localization beat feeding whole files: a skeleton format found
ground-truth elements **62.00%** of the time versus **56.67%** for complete file
content ([Agentless, FSE
2025](https://lingming.cs.illinois.edu/publications/fse2025.pdf)). SWE-agent's
history processor, which collapses all but the last five observations, scored
**18.0%** versus **15.0%** for full history, and a 100-line file viewer scored
**18.0%** versus **12.7%** for the full file ([SWE-agent, NeurIPS
2024](https://proceedings.neurips.cc/paper_files/paper/2024/file/5a7c947568c1b1328ccc5230172e1e7c-Paper-Conference.pdf)).
Aider sends a ranked signature map of the repository fitted to a token budget
rather than whole files, and its docs say sending many or all files "will likely
do more harm than good" ([Aider repo map](https://aider.chat/docs/repomap)).
Long inputs degrade performance even with perfect retrieval and masked
distractors, by **13.9%–85%** across five models ([Context Length Alone Hurts,
EMNLP Findings 2025](https://aclanthology.org/2025.findings-emnlp.1264)), and
Chroma's 18-model study found a ~300-token focused input beating a ~113K-token
input across all models ([Chroma,
2025](https://research.trychroma.com/context-rot)).

The unmeasured part is exactly the part Outfall would ship: no ablation isolates
failing test output, "plan so far" or explicit constraints in a handoff brief,
and no study measures compression specifically before a frontier handoff. Those
bundles are [hypothesis]-supported by the mechanisms above, not proven.

## Outfall's gap: escalation waits for the worker to admit defeat

Today the frontier is reachable from a normal request through four doors. The
first is the worker's own protocol line: in prose it is a `DELEGATE` reason, and
in a harness tool turn `tool_plan.decide_tool_turn` returns `borrow` only when
`can_delegate and not plan_used and brief`; a second request is stripped,
because there is one hidden delegation per harness turn
(`python/src/outfall/core/tool_plan.py`). The second is a failed tool with
auto-ask: `escalation.decide` returns `help` for a recovery turn only when
`relay and recovered and teacher`, and returns `answer` when no teacher exists
(`python/src/outfall/core/escalation.py`). The third is a one-shot nudge:
`task_shape.looks_complex` gives a too-brief answer on a build-shaped request
exactly one chance to delegate, and never triggers a remote call itself
(`core/task_shape.py`); `brief.py` and `handover.py` repair briefs but do not
decide to escalate (`core/brief.py`, `core/handover.py`). The fourth is the user
choosing `model: guide`, which is user- or harness-invoked by contract, and
which is a **400** in private mode (`docs/team/contracts.md` §2, §4, §7, §9).

That design makes under-escalation the expected behaviour, not an accident. The
complexity score is deliberately not a trigger — `COMPLEX_PRIOR` is 0.75 and the
policy records `answered-despite-complexity` rather than overriding the worker
(`core/escalation.py`) — so the only automatic door is a worker-authored line or
a failed tool that has a teacher. The evidence says self-report is the weakest
signal and outcome signals are the strongest, yet Outfall's outcome signal is
the narrowest one. Seeing the frontier consulted **once in four real tasks** is
consistent with that structure, though four tasks cannot estimate a rate; treat
it as a signal that the door is too narrow, not as a measured 25%.

There is a second conversion problem behind the first. Reaching the frontier is
not the same as benefiting from it: in a tool turn the borrowed plan goes back
to the worker, and the free-model end-to-end run recorded exactly the failure
this predicts — the plan crossed (464 chars, `ok: true`) but the worker could
not produce a valid tool call afterward, and the turn ended with "The worker
could not make a tool call for this step"
(`product/handoffs/2026-12-09-free-model-e2e.md`). Any measurement has to
separate *trigger → plan applied → task solved*. The worker scorecard adds the
other half of the picture: the remaining weakness is post-result restraint, with
`tool_result%` stuck at **66.7%** while structured calls reached 100%, and the
follow-up run moved tool-call accuracy from 63.6% to 90.9% without moving it
(`packaging/SCORECARD-NOTES-2026-12-13.md`). A worker that keeps calling tools
after a result already answers is a worker whose failures no current signal
names.

## The lead's two ideas: one is a prompt experiment, one is already half-shipped

**Warming the worker with core architecture before the first query.** What is
supported: concise, stable instructions plus a few task-relevant examples are
the best-measured priming recipe, and examples in the system prompt with the
question alone in the user message had the lowest variance across benchmarks
([LLM Shots,
2025](https://dgraux.github.io/publications/Sys-User-Prompt_PromptEng_2025.pdf)).
What is unproven: that an architecture summary helps at all. No study isolates
it, the nearest evidence (repository context files) is mixed and leans negative
for LLM-generated content ([Gloaguen et al.,
2026](https://arxiv.org/abs/2602.11988)), and long prompts cost accuracy at
roughly **−8 pp per log-token** ([Big Reasoning with Small Models,
2026](https://arxiv.org/html/2510.13935v1)). Cost and privacy: a warm-up is
local, so it crosses nothing by itself, but it spends tokens on every request
and, unless it is byte-identical across requests, defeats the prefix cache that
keeps repeated prompts cheap and fast ([Anthropic caching
docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching))
[hypothesis]. There is also a second-order leak: architecture text in the
worker's context can surface in a `DELEGATE` brief, and the gate generalises
paths and hosts, not architecture semantics [hypothesis]. Verdict: do not ship
an architecture warm-up as a default; run one A/B of the current prompt against
a compact protocol contract plus 2–4 examples, and keep only what wins.

**A user-facing frontier ask, `/frontier-ask` or triggered by mentioning it,
that always gives the worker frontier insight.** What is supported: the durable
UX across shipped coding products is the explicit, reversible mode toggle with a
reviewable artifact and an approval step, not an invisible router
([planner/executor notes](https://cursor.com/blog/plan-mode)); Outfall already
ships the explicit version as `model: guide`, which returns a teacher procedure
with an `ask` ledger record and an `ask_sent` event (`docs/team/contracts.md`
§2, §4). What is unproven: that injecting frontier insight "always" improves the
worker's next turn, and that a mention should trigger it automatically. The
guide path has no measured quality delta in Outfall's notes, and a mention
trigger that scans all text would let any tool result or pasted content spend
frontier calls by saying "ask the frontier" — an indirect prompt-injection
surface ([OWASP
LLM01:2025](https://genai.owasp.org/llmrisk/llm01-prompt-injection/))
[hypothesis]. Cost and privacy: each ask is one gated, receipted crossing; in
private mode it must remain a **400** (`contracts.md` §7); the returned text
enters the local conversation as untrusted remote content [hypothesis]. Verdict:
keep the explicit command (or `guide`), make a mention produce a one-line
suggestion the user confirms, and never auto-call. This helps the user get
frontier insight; it does not fix the worker's under-escalation.

## Ranked options: verifier first, difficulty classifier last

| Rank | Option                                                         | Expected value                                                                    | Risk                                                                                       | Call                                                                              |
| ---- | -------------------------------------------------------------- | --------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------- |
| 1    | Verifier/objective-failure gated escalation                    | Highest: the only signal with coding-cascade evidence and an existing hook        | Medium: failure detection from tool output is heuristic; the worker may not apply the plan | Ship in 0.3.x                                                                     |
| 2    | Better brief packaging (repo map, failing output, plan so far) | High: raises the value of every crossing                                          | Medium: larger crossing, authorship tension for router-generated maps                      | Ship the failing-output/plan slice in 0.3.x; repo map after an Architect contract |
| 3    | Budget and consent controls                                    | Enabler: makes automatic escalation safe and auditable                            | Low: quota, cost and ledger machinery already exist                                        | Ship with option 1                                                                |
| 4    | Explicit frontier-ask UX                                       | Medium: durable UX, helps users unblock, not the worker's autonomy                | Low: one gated call per ask; private mode already 400s                                     | Ship explicit only; mention = suggestion                                          |
| 5    | Concise priming with few-shot examples                         | Medium: cheap and local, but model-dependent                                      | Low: local tokens only                                                                     | A/B before default                                                                |
| 6    | Plan-first with a frontier plan review                         | Medium: plan quality measurably helps executors                                   | Medium-high: pays a frontier call per task; a bad plan caps the worker                     | 0.4, opt-in                                                                       |
| 7    | Post-attempt frontier check of the worker's diff               | Low-medium: catches bad patches, but judge-as-gate accuracy is unmeasured         | Medium: frontier call per attempt; diff is code that would cross                           | 0.4, gated experiment only                                                        |
| 8    | Self-consistency on high-stakes turns                          | Low-medium: strong mechanism evidence, mostly on math; costs k local samples      | Low: local only                                                                            | 0.4, high-stakes answers only                                                     |
| 9    | Local difficulty classifier as a trigger                       | Low: difficulty is a shared-query signal; Outfall's own eval found the score flat | Medium: over-escalation                                                                    | Keep as a logged prior, never a trigger                                           |

The top two are one policy, not two features. Option 1 decides *when* to cross;
option 2 decides *what crosses*. The evidence supports both halves: tests are
the near-oracle deferral signal ([Timeout Cascades,
2026](https://arxiv.org/abs/2611.24324)) and hierarchical, skeletonized context
beats whole-file context ([Agentless, FSE
2025](https://lingming.cs.illinois.edu/publications/fse2025.pdf)). Option 3 is
not a quality lever but a precondition: OWASP names unbounded consumption a
top-10 risk ([OWASP
LLM10:2025](https://genai.owasp.org/llmrisk/llm102025-unbounded-consumption/)),
and users who are asked constantly learn to approve everything, with full
auto-approve rising from roughly **20% to over 40%** as users gain experience
([Anthropic autonomy
study](https://www.anthropic.com/research/measuring-agent-autonomy)). Approvals
should sit at meaningful boundaries — crossing, spend, destructive action — not
every step.

The bottom of the ranking is where enthusiasm should stop. A difficulty
classifier as a trigger ranks last because Outfall already measured its
complexity estimate as flat (0.00 on every task, including the hard ones, as
recorded in `core/escalation.py`'s provenance note), and because the cascade
decomposition says a score that tracks query difficulty rather than this model's
correctness stops paying at depth even when its AUROC looks fine ([Bouchard,
2026](https://arxiv.org/abs/2605.06350)). Self-consistency is a strong mechanism
with the wrong economics here: it turned GSM8K chain-of-thought from a baseline
into **+17.9 points** ([Wang et al., ICLR
2023](https://arxiv.org/abs/2203.11171)), but k local samples on a 30B worker
cost latency on every high-stakes turn, and code is not math. Post-attempt diff
review is the most speculative frontier call in the list: no source measures
judge accuracy as an escalation gate, and a diff is exactly the kind of code
payload the gate cannot semantically redact.

## The 0.3.x policy and the 0.4/0.5 policy

For 0.3.x, ship one trigger, one package and one cap. **Trigger:** extend
`escalation.Signals` with an objective-failure reason (failed test, non-zero
exit, lint or schema error, repeated identical tool call), and let
`tool_plan.decide_tool_turn` return `borrow` for one plan when that reason is
present even if the worker wrote no `DELEGATE`; keep `plan_used` so a second
request is still stripped, and route the recovery case to a plan borrow rather
than a guide procedure when a remote exists. **Package:** when borrowing on
failure, attach the failing command and its verbatim output, the worker's plan
so far and the edit-site windows, all inside the existing 4,000-character
handover cap and the quarter-of-task attachment cap (`core/handover.py`);
`brief.attach_material` already does the attachment and the brief stays first
and stays the request (`core/brief.py`). **Cap and consent:** one frontier call
per task by default, the existing quota check as the hard ceiling, a config key
to turn it off, and a dashboard receipt the user can see. The gate stays
generalise → redact → rescan → block, the prepared crossing record is written
before the call, and private mode crosses nothing. **UX:** keep `guide`
explicit, and add a mention-triggered suggestion, not a call. **Priming:**
prepare the compact contract-plus-examples variant behind a flag and run the
A/B; do not change the default prompt on faith.

For 0.4/0.5, add learning, but only on records that carry no task text. **Policy
learning:** use `contracts/decision_record.py` fields (verifier failure, failure
class, turn index, repeated call, declared move, brief completeness, task shape,
score prior) as features and logged outcomes as labels (frontier plan applied,
task solved), calibrate on Outfall's own traffic, and keep the deterministic
rules as a fallback and as the audit explanation. **Plan-first:** an opt-in mode
that asks the frontier for a decision-complete plan on declared-complex tasks,
with dynamic replanning after an executor failure, because dynamic replanning
alone added **10.31 points** over a static plan in Plan-and-Act ([ICML
2025](https://arxiv.org/abs/2503.09572)). **Post-attempt check:** only after a
verifier failure, never on every attempt. **Self-consistency:** k=3–5 on
high-stakes answer turns, majority answer, logged as a separate turn.
**Classifier:** a feature in the policy, not a mode switch.

Explicitly **not** recommended: an architecture warm-up as a default (no
measured effect, token cost, cache-busting, mixed context-file evidence);
automatic frontier calls on mere mention (invisible spend, injection surface,
contradicts the explicit-toggle pattern); the complexity score as a trigger
(flat in Outfall's eval, shared-difficulty signal); three-or-more-model cascades
(**118 of 135** comparisons showed no gain); carrying the failed conversation
into the frontier attempt (fresh context solved 222/219 versus 215–217); and
self-refine loops without external feedback, which can *reduce* accuracy ([Huang
et al., 2023](https://arxiv.org/abs/2310.01798)).

## Measurement: define "needed help" with an oracle, then count

The suite should be three layers. A public layer: Terminal-Bench for terminal
work, with Docker environments, human-verified solutions and tests, reporting
resolution rate, cost and tokens on its leaderboard
([tbench.ai](https://www.tbench.ai/)); SWE-bench Pro for repo-level coding,
because SWE-bench Verified is no longer a valid frontier measure; and
HumanEval/MBPP for function-level pass@k. A private layer: 30–60 held-out tasks
drawn from real Outfall/harness traffic, including tool turns with real tool
results, rotated between releases. A worker-capability layer: the existing
96-row scorecard, kept as a baseline and read with its own ±3-row noise caveat
(`packaging/SCORECARD-NOTES-2026-12-13.md`).

The core metrics are relative, not absolute. Run every task three ways —
worker-only, frontier-only, and the escalated policy — and define a task as
*needing help* when the worker fails and the frontier succeeds. Then
**escalation precision** is the share of escalated tasks that needed help, and
**recall** is the share of help-needed tasks that were escalated. This is the
operational form of the cascade AUROC framework, and it is an inference from
that theory, not an established benchmark name. Alongside it report **pass@1**
(primary) and pass@k with the unbiased estimator `1 − C(n−c,k)/C(n,k)`, never
reporting k greater than n because no unbiased estimator exists there
([openai/human-eval](https://github.com/openai/human-eval)); **cost per solved
task**; latency p50/p95; escalation rate; brief characters per crossing; gate
block rate; receipt completeness; repeated cycles per task; and the two
conversion rates (trigger → plan applied, plan applied → task solved).

Overfitting is the default outcome unless the protocol prevents it. Pre-register
the metric and the decision rule before each A/B, tune nothing on the test
split, keep the private suite unseen, rotate tasks, report confidence intervals,
and check contamination by asking whether the model can reproduce the gold
patch. The SWE-bench Verified case is the cautionary one: OpenAI stopped
evaluating it on **23 February 2026** after finding that **59.4%** of audited
problems in the 27.6% subset had test cases rejecting functionally correct
submissions, that all frontier models tested could reproduce the original gold
patch, and that state of the art had moved **74.9% → 80.9% in six months**; it
recommends SWE-bench Pro
([OpenAI](https://openai.com/index/why-we-no-longer-evaluate-swe-bench-verified/)).
A benchmark that everyone overfits stops measuring the thing it was built for.

The A/B matrix before each option ships:

| Option                    | A/B                                                  | Primary metric                                                  | Guardrail                                               |
| ------------------------- | ---------------------------------------------------- | --------------------------------------------------------------- | ------------------------------------------------------- |
| Verifier-gated escalation | on/off, same suite, same worker                      | pass@1 on help-needed tasks and cost per solved task            | escalation precision; plan-application rate             |
| Brief packaging           | old brief vs packaged brief at the same trigger      | task solved after applying the plan; frontier answer usefulness | crossing characters; gate verdicts                      |
| Budget controls           | red-team, not a quality A/B                          | budget actually stops spend                                     | receipt records the stop; no crossing without a receipt |
| Frontier-ask UX           | `guide` vs no guide on stuck tasks                   | share of stuck tasks solved after the ask; cost per solved      | usage rate; private-mode 400                            |
| Priming                   | current prompt vs compact contract + 2–4 examples    | pass@1 per worker model                                         | prompt tokens; cache-hit rate                           |
| Plan-first                | on/off on the declared-complex subset                | pass@1; cost; latency                                           | plan-application rate; over-escalation rate             |
| Post-attempt diff check   | gated check vs no check, after verifier failure only | judge precision against the oracle                              | cost; crossing size                                     |
| Self-consistency          | k=1 vs k=3–5 on high-stakes answers                  | pass@1                                                          | latency p95                                             |
| Difficulty classifier     | prior-only vs prior-as-trigger                       | AUROC on logged traffic                                         | over-escalation rate                                    |

## What we still cannot know

Several questions are unanswerable from the notes or from four tasks. Can the
Qwen3-Coder-30B worker actually apply a frontier plan in a tool turn? The
free-model run says a general free model could not, and the GPU worker is
untested. What share of real tasks are help-needed at all? What is the worker's
true `DELEGATE` rate and calibration? Does priming help the actual worker model,
and does it survive prefix caching? Can a repo map be attached without crossing
private content? Does a learned classifier beat the verifier on Outfall's
traffic, and does a frontier plan raise pass@1 or merely change the failure
mode? Judge accuracy as an escalation gate is unmeasured in the literature, and
no source measures escalation inside a privacy-gated router, so Outfall's own
suite would be the first evidence.

The GPU box and more traffic are what would resolve them: the real worker's
plan-application rate, the help-needed rate, the priming delta, and the
privacy-gate false-negative rate on real briefs. Until then, the honest position
is that the direction is well-supported (outcome signals over self-report, two
tiers over three, packaged context over transcripts) and the Outfall-specific
magnitudes are hypotheses.

## Conclusion

The reliability problem is not that Outfall lacks a frontier; it is that the
frontier is behind a door only the weakest signal can open. The worker's own
admission of difficulty is uncalibrated by construction, while the one signal
the literature trusts most — an objective failure such as a failing test —
already exists in the router as `recovered` and is wired to the narrowest
branch. Moving that signal to the centre, packaging the evidence with it, and
capping what it can spend is a small change with the best evidence behind it,
and it keeps the gate, the receipt and private mode exactly where they are.

The larger lesson is that escalation quality is a two-stage property. A system
can reach the frontier and still fail because the worker cannot apply what came
back, which is precisely what Outfall's end-to-end run recorded. That is why the
measurement plan separates trigger, application and outcome, and why priming or
a user-facing ask cannot substitute for fixing the trigger. The options that
sound most like "making the worker smarter" rank lowest; the option that makes
the router notice a real failure ranks first.
