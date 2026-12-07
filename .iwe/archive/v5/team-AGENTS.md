# Team memory — agent guide

This is **this project's** IWE graph. One project, one graph. Never read or
write another project's `docs/team`.

Run `iwe` from the project root. The config is `.iwe/config.toml` with
`workspace.path = "docs/team"`.

## At the start of a phase

``` bash
iwe retrieve -k index -d 2 -c 1
iwe retrieve -k state -d 2 -c 1
iwe retrieve -k product -d 1 -c 1
iwe find --filter '{type: gate}' -f keys
```

Read `state.md` and the latest gate before re-deriving anything.

## At the end of a phase

1. Update `state.md` in place: Goal, Phase, Decisions, Constraints, Changed,
   Tests, Risks, Next, Approval.
2. Append one line to `log.md`.
3. Post the four-line shift note in chat.
4. If this is a gate, write `gates/<gate>.md` and link it from `gate-log.md`.
5. Run from the project root: `agents/verify-state.sh`.
6. Stop. Do not start the next phase.

No per-step handoff document. The chat carries the context; `state.md` is the
checkpoint.

## Canonical paths

| Path                                    | Type        | Owner                              |
| --------------------------------------- | ----------- | ---------------------------------- |
| `product.md`                            | tracker     | 6yte96                             |
| `brief.md`                              | tracker     | 6yte96                             |
| `state.md`                              | tracker     | every agent                        |
| `spec.md`                               | spec        | 6yte96 / Architect                 |
| `gates/<gate>.md`                       | gate        | 6yte96 at the gate                 |
| `architecture/ADR-<n>.md`               | decision    | Architect                          |
| `contracts.md`                          | reference   | Architect                          |
| `threat-model.md`                       | reference   | Architect                          |
| `test-plan.md`                          | reference   | Architect                          |
| `test-report.md`                        | reference   | QA                                 |
| `research/<slug>.md`                    | research    | 6yte96 or a research child         |
| `plans/<slug>.md`                       | plan        | Backend Builder / Frontend Builder |
| `bugs/<slug>.md`                        | bug         | QA or the builder                  |
| `releases/<version>.md`                 | release     | 6yte96                             |
| `operations/deployments/<env>.md`       | deployment  | DevOps Engineer                    |
| `operations/runbooks/<service>.md`      | runbook     | DevOps Engineer                    |
| `operations/incidents/<date>-<slug>.md` | incident    | DevOps Engineer                    |
| `seo/audits/<date>-<slug>.md`           | seo-audit   | SEO Engineer                       |
| `seo/issues/<slug>.md`                  | seo-issue   | SEO Engineer                       |
| `seo/keywords/<cluster>.md`             | keyword-map | SEO Engineer                       |
| `learnings/<slug>.md`                   | learning    | anyone                             |
| `handoffs/step<N>.md`                   | handoff     | legacy, pre-2026-12-04             |
| `log.md`                                | log         | every agent                        |

## Gate frontmatter

``` yaml
---
type: gate
gate: scope            # scope | stack | deploy | ship
decision: approved     # pending | approved | rejected
decided_by: founder
created: 2026-12-04
description: One sentence.
generated:
  by: 6yte96/deepseek-v4.1-flash#high
  at: 2026-12-04T12:00:00Z
---
```

Body: `## Decision`, `## Evidence`, `## What changes`, `## Open risks`.

## Rules

- One project, one graph. No cross-project links.
- Never `mv` or hand-delete a document; use `iwe rename` or `iwe delete`.
- A hub link, not a directory, makes a document part of a family.
- Never leave a phase without updating `state.md` and posting the shift note.
- `verify-state.sh` must print `STATE OK` before you stop.
- No secrets, tokens, or customer data in the graph.
- Model policy (founder, 2026-12-03): default `opencode-go/deepseek-v4.1-flash`,
  QA at `opencode-go/deepseek-v4.1-flash#high`. Free models are allowed;
  `opencode-go/glm-5.3-flash` is the free fallback and GLM 5.3 Flash is the last
  option only, never the default. No paid model (Claude Haiku 5.5 or any other)
  without a new founder decision. QA family separation is waived by the founder
  for cost.
