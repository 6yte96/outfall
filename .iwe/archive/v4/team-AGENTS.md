# Team memory — agent guide

This is **this project's** IWE graph. One project, one graph. Never read or
write another project's `docs/team`.

Run `iwe` from the project root. The config is `.iwe/config.toml` with
`workspace.path = "docs/team"`.

## At the start of a step

``` bash
iwe retrieve -k index -d 2 -c 1
iwe retrieve -k product -d 1 -c 1
iwe find --filter '{type: handoff}' -f keys
iwe retrieve -k handoffs/<step> -d 2 -c 1
```

Read the latest handoff and follow its links before re-deriving anything.

## At the end of a step

1. Write `handoffs/step<N>.md` with the frontmatter below.
2. Link it from `handoffs.md` under `## Chain`.
3. Append one line to `log.md`.
4. Run from the project root: `agents/verify-handoff.sh "handoffs/step<N>"`.
5. Post the packet and stop.

## Canonical paths

| Path                                    | Type        | Owner                                 |
| --------------------------------------- | ----------- | ------------------------------------- |
| `product.md`                            | tracker     | Product Designer                      |
| `brief.md`                              | tracker     | Product Designer                      |
| `spec.md`                               | spec        | Product Designer / Solution Architect |
| `architecture/ADR-<n>.md`               | decision    | Solution Architect                    |
| `contracts.md`                          | reference   | Solution Architect                    |
| `threat-model.md`                       | reference   | Solution Architect                    |
| `test-plan.md`                          | reference   | Solution Architect                    |
| `test-report.md`                        | reference   | QA Engineer                           |
| `research/<slug>.md`                    | research    | Product Researcher or the parent      |
| `plans/<slug>.md`                       | plan        | Backend Engineer / Frontend Designer  |
| `bugs/<slug>.md`                        | bug         | QA Engineer or the builder            |
| `releases/<version>.md`                 | release     | Product Designer                      |
| `operations/deployments/<env>.md`       | deployment  | DevOps Engineer                       |
| `operations/runbooks/<service>.md`      | runbook     | DevOps Engineer                       |
| `operations/incidents/<date>-<slug>.md` | incident    | DevOps Engineer                       |
| `seo/audits/<date>-<slug>.md`           | seo-audit   | SEO Engineer                          |
| `seo/issues/<slug>.md`                  | seo-issue   | SEO Engineer                          |
| `seo/keywords/<cluster>.md`             | keyword-map | SEO Engineer                          |
| `learnings/<slug>.md`                   | learning    | anyone                                |
| `handoffs/step<N>.md`                   | handoff     | every agent                           |
| `log.md`                                | log         | every agent                           |

## Handoff frontmatter

``` yaml
---
type: handoff
step: 2
agent: Product Researcher
status: done            # done | blocked | decision_needed
next: Solution Architect
created: 2026-12-01
description: One sentence.
generated:
  by: Product Researcher/glm-5.3
  at: 2026-12-01T12:00:00Z
---
```

Body: `## Goal`, `## Inputs`, `## What I did`, `## Decisions`, `## Evidence`,
`## Files changed`, `## Open questions`, `## Risks`, `## Next agent`.

## Rules

- One project, one graph. No cross-project links.
- Never `mv` or hand-delete a document; use `iwe rename` or `iwe delete`.
- A hub link, not a directory, makes a document part of a family.
- Never leave a step without a handoff.
- `verify-handoff.sh` must print `HANDOFF OK` before you post the packet.
- No secrets, tokens, or customer data in the graph.
