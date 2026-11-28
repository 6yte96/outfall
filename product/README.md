# Product — the Product Designer's workspace

This folder holds **decisions and public handoffs**, not code. The Product
Designer writes here; the lead approves; the delivery seats consume.

## Current state (2026-11-28)

| Artifact | File | State |
|---|---|---|
| Roadmap | `roadmap.md` | draft for lead review |
| Product brief — the worker earns the tool turn | `briefs/2026-11-28-the-worker-earns-the-tool-turn.md` | proposed |
| Release brief | `releases/0.2.0.md` | **not written** — blocked on merge + verification verdict |
| Site handoff | `handoffs/0.2.0-site.md` | **not written** — blocked on the release brief |

The public story was corrected in this pass: `README.md` and
`docs/WHAT-IS-OUTFALL.md` had drifted from the mechanism (the gate was described as
redacting "the outbound conversation"; guide mode was described as automatic; the
dashboard table and setup steps were stale). The roadmap records the correction;
the lead approves both public pages.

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
