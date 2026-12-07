# Product — the 6yte96 workspace

This folder holds **decisions and public handoffs**, not code. 6yte96 writes
here; the lead approves; the delivery roles consume. The team's live state is
`docs/team/state.md`; this folder holds the product artifacts that state
references.

**Role migration (2026-12-07).** The project now uses the global nine-role team.
Historical docs may still name the retired seats; the current mapping is
Product Designer → 6yte96, Solution Architect → Architect, Systems Engineer /
Training Engineer → Backend Builder, Verification & Demo → QA. Live docs below
use the current roles.

## Current state (2026-12-06)

**Release: `0.3.0` — the Boundary Beta, wheel-first.** The lead's direction on
2026-12-06 is that the installable wheel and the boundary engine are the release;
the worker fine-tune is not on the critical path. PR #2 merged (`ac57443`), the
version is `0.3.0` (the `v0.2.0` tag is already used by the 2026-10-08 commit),
and the classifiers now match the CI matrix. The three-week window is running on
its two-week cut: no second host, no tool-path measurement.

Still before the tag: the clean-machine wheel verdict, the PyPI pending publisher,
release notes, and the site's swap from waitlist to install.

| Artifact | File | State |
|---|---|---|
| Roadmap | `roadmap.md` | draft for lead review; wheel-first order recorded 2026-12-06 |
| Product brief — the worker earns the tool turn | `briefs/2026-11-28-the-worker-earns-the-tool-turn.md` | proposed; not on the 0.3.0 path |
| **Story — the inversion** | `story.md` | **canonical, 2026-12-02** — ownership thesis, the five inversions, the flywheel, the 5 percent; the site and application cut from this |
| Beta window plan — compressed to 0.3.0 | `plans/2026-11-28-beta-3-week.md` | **active, revised 2026-12-06** — week 1 slipped; the two-week cut is in force |
| Release brief + page package — 0.3.0, the Boundary Beta | `releases/0.3.0.md` | **revised 2026-12-06** — wheel-first; version collision resolved; mechanics and claims updated |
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
- a verification verdict from QA;
- a command in the repo with its output.

No source, no claim. If the only source is the lead's memory, write the brief
without the claim and ask.

## The what / how / whether boundary

- **6yte96** — what, for whom, why, and when. Market shape, feature
  set, release scope, packaging, message.
- **Architect** — how. Contracts, invariants, architecture, technical
  risk, falsifiers.
- **Lead** — whether. Priority, merge, release, risk acceptance.

6yte96 does not specify implementation. The Architect does not change the
roadmap. A release brief is not approved until the Architect has named the
technical risk and QA has named the proof.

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
Product brief  →  Architect names the risk and the falsifier
               →  Engineering builds; QA proves
               →  Release brief with verified claims
               →  Site handoff to outfall-site and public owners
               →  Lead makes the release call
```

A release brief without a QA verdict is a draft, not a release.
