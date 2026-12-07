# Product — the Product Designer's workspace

This folder holds **decisions and public handoffs**, not code. The Product
Designer writes here; the lead approves; the delivery seats consume.

## Current state (2026-12-06)

**Release: `0.3.0` — the Boundary Beta, wheel-first.** The lead's direction on
2026-12-06 is that the installable wheel and the boundary engine are the release;
the worker fine-tune is not on the critical path. PR #2 merged (`ac57443`), the
version is `0.3.0` (the `v0.2.0` tag is already used by the 2026-10-08 commit),
and the classifiers now match the CI matrix. The three-week window is running on
its two-week cut: no second host, no tool-path measurement.

Still before the tag: the clean-machine wheel verdict, the PyPI pending publisher,
release notes, and the site's swap from waitlist to install.

**Target worker (2026-12-06):** 256k–512k context on a host the user controls;
the 4B/4K numbers are a baseline, not the architecture. The architecture is
exploratory; the hard invariants are the boundary, the deterministic gate, the
ledger before the call, harness-owned execution, swappable models, and claims
that never exceed the mechanism.

**The bet (2026-12-06):** protect user data, control what leaves, personalized
intelligence. The 0.3.0 gate covers inference; training usually happens in a GPU
sandbox, so the next architecture bet is a training-export gate/consent/ledger
and a local lessons loop before sandbox weights. Cost and budget are operational,
not the bet.

| Artifact | File | State |
|---|---|---|
| Roadmap | `roadmap.md` | draft for lead review; wheel-first order recorded 2026-12-06 |
| Product brief — the worker earns the tool turn | `briefs/2026-11-28-the-worker-earns-the-tool-turn.md` | proposed; not on the 0.3.0 path |
| **Story — the inversion** | `story.md` | **canonical, 2026-12-02** — ownership thesis, the five inversions, the flywheel, the 5 percent; the site and application cut from this |
| Beta window plan — compressed to 0.3.0 | `plans/2026-11-28-beta-3-week.md` | **active, revised 2026-12-06** — week 1 slipped; the two-week cut is in force |
| Release brief + page package — 0.3.0, the Boundary Beta | `releases/0.3.0.md` | **revised 2026-12-06** — wheel-first; version collision resolved; mechanics and claims updated |
| **Architecture gaps — the product read** | `architecture-gaps-2026-12-06.md` | **diagnosis, 2026-12-06** — seven structural gaps behind the current troubles; questions for the Architect, decisions for the lead |
| **Product brief — Phase 2: the hybrid harness** | `briefs/2026-12-06-hybrid-harness.md` | **superseded 2026-12-06** by the universal hybrid blueprint; retained for the hybrid/harness history |
| **Harness evaluation — mini-swe-agent, Pi, OpenCode** | `handoffs/2026-12-06-harness-evaluation.md` | **verdict, 2026-12-06** — Pi package for phase 1; OpenCode the full-harness alternative; mini-swe-agent a research baseline, not the harness |
| **Phase 1 blueprint — the universal hybrid** | `plans/2026-12-06-phase-1-blueprint.md` | **rewritten 2026-12-06** — universal base URL first, Pi reference client second; memory/constitution/receipts; external-harness G3 before Pi; D1–D16 |
| **Model, OS, runner — the target stack** | `handoffs/2026-12-07-model-os-runner.md` | **recommendation, 2026-12-07** — Linux + vLLM + Qwen3-Coder-30B-A3B (256k); macOS + MLX/Ollama + Qwen3.8-27B; two managed runners: mistral.rs portable, vLLM target; other endpoints BYO; llama.cpp rejected; 512k optional server; bake-off at G0 |
| **Freehand evaluation — license, security, fit** | `handoffs/2026-12-07-freehand-evaluation.md` | **evaluated, 2026-12-07** — MIT/Python/alpha; strong external base-URL harness, not the reference; no sandbox/no approvals; frontier-model benchmarks; test in G3 |
| **Re-conception — from router/gateway to the owned agent** | `plans/2026-12-06-agent-native-reconception.md` | **discussion, 2026-12-06** — agent-native frame: memory, constitution, capabilities, provenance receipts; the base URL is the universal port, Pi the reference client; the gateway blueprint is paused |
| Site correction handoff — wheel-first release | `handoffs/2026-12-06-0.3.0-wheel-first-handoff.md` | **ready** — the waitlist-to-install swap, the claims table, the do-not-say list |
| PyPI publisher runbook | `handoffs/2026-12-06-pypi-publisher-runbook.md` | **ready** — the four fields and the pending-publisher path |
| Landing page brief — the evidence catalog | `handoffs/2026-11-28-landing-page-brief.md` | draft — the fuller claims/asset reference; superseded **for 0.3.0** by the release brief above |
| **Landing page proposal — live site review** | `handoffs/2026-12-02-landing-page-proposal.md` | **ready, 2026-12-02** — five claim failures with replacements, new section order, the memory ledger, FAQ fixes |
| Pre-launch one-pager — copy deck, ships now | `handoffs/2026-12-02-prelaunch-one-pager.md` | buildable — 7 sections, real copy, no pricing, no install CTA; the proposal above is the live-site diff |
| Website structure — seven pages (post-release) | `handoffs/2026-12-02-website-structure.md` | deferred — the plan for the day the beta opens; pricing page deferred |
| Startup application answers | `handoffs/2026-11-29-startup-application-answers.md` | draft — idea-section answer bank; team and TAM marked `«FILL»` |
| **Site handoff, delivered to `outfall-site`** | `handoffs/2026-12-02-outfall-site-handoff.md`, copied to `outfall-site/docs/OUTFALL-LANDING-HANDOFF.md` | **delivered, 2026-12-02** — story, live-page review, section copy, claim rules; no timeline |

The public story was corrected in this pass: `README.md` and
`docs/WHAT-IS-OUTFALL.md` had drifted from the mechanism (the gate was described as
redacting "the outbound conversation"; guide mode was described as automatic; the
dashboard table and setup steps were stale). The roadmap records the correction;
the lead approves both public pages.

**Follow-up on boot (2026-11-28).** The one-line quote under the title of
`docs/WHAT-IS-OUTFALL.md` still carried both defects the correction removed
elsewhere: it said the worker "asks for guidance when it is stuck" (guide mode is
user-invoked; `?ask` or `target: {mode: "ask"}`, plus `teacher.autoAsk` on a
failed tool result in a relay turn), and it said in the present tense that the
worker "learns your work", which the roadmap's *what not to say* forbids until a
scored tuned worker exists. Both are now stated as mechanism and as direction.
Awaiting lead approval with the rest of the page.

## The four artifacts

| Artifact | File | Answers |
|---|---|---|
| Product brief | `briefs/YYYY-MM-DD-<slug>.md` | What problem, for whom, why now, and what is out |
| Roadmap | `roadmap.md` | In what order, with what confidence, and what would change it |
| Release brief | `releases/<version>.md` | What ships, to whom, with what proof, and how it rolls back |
| Site handoff | `handoffs/<version>-site.md` | The exact package `outfall-site` and public owners receive |

Use `_template.md` as the starting point for all four.

## The claim rule

Every public claim carries a source and a verified date. Allowed sources:

- a measured number in `docs/STATUS.md`;
- a recorded run in `docs/DEMO.md`;
- a verification verdict from the Verification & Demo Engineer;
- a command in the repo with its output.

No source, no claim. If the only source is the lead's memory, write the brief
without the claim and ask.

## The what / how / whether boundary

- **Product Designer** — what, for whom, why, and when. Market shape, feature
  set, release scope, packaging, message.
- **Solution Architect** — how. Contracts, invariants, architecture, technical
  risk, falsifiers.
- **Lead** — whether. Priority, merge, release, risk acceptance.

The Product Designer does not specify implementation. The Solution Architect
does not change the roadmap. A release brief is not approved until the architect
has named the technical risk and verification has named the proof.

## Handoff to outfall-site

The site is a separate Next.js repo. **Never add site code, Node tooling, or a
build step to this repo.** A handoff is a Markdown brief containing:

- **Audience and promise** — one line each.
- **Feature list** — the user-visible outcome, not the implementation.
- **Claims table** — claim, evidence path or command, measured on, verified by.
- **Assets** — demo link, screenshot paths, exact commands.
- **Do not say** — the claims that are not proven, the private detail, the
  roadmap items that are not shipping.
- **Approval** — lead, date.
- **Site owner** — the person who will implement it in `outfall-site`.

The site's simulator is re-derived from `privacy/generalise.py` by its own
tripwire. If a privacy pattern changes, say so in the handoff and let the site
owner re-run it there. Do not edit the site from this repo.

## Release flow

```text
Product brief  →  Solution Architect names the risk and the falsifier
               →  Engineering builds; Verification proves
               →  Release brief with verified claims
               →  Site handoff to outfall-site and public owners
               →  Lead makes the release call
```

A release brief without a verification verdict is a draft, not a release.
