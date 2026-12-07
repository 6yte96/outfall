# Team memory — agent guide

This is **this project's** IWE graph. One project, one graph. Never read or
write another project's `docs/team`.

Run `iwe` from the project root. The config is `.iwe/config.toml` with
`workspace.path = "docs/team"`.

## One live handoff file

`state.md` is the only handoff. Gates and history live inside it. It is
rewritten in place, never appended. Do not create per-step handoff documents,
gate documents, or a separate log.

## At the start of a phase

``` bash
iwe retrieve -k index -d 2 -c 1
iwe retrieve -k state -d 1 -c 1
iwe retrieve -k product -d 1 -c 1
```

## At the end of a phase

Rewrite `state.md` in place. Replace each section's content; never append a
second copy.

- `## Goal`, `## Phase`, `## Decisions`, `## Constraints`
- `## Changed`, `## Tests`, `## Risks`: current phase only, not cumulative
- `## Next`, `## Approval`
- `## Gates`: exactly four rows. Update the cell; never add a row.
- `## History`: newest first. Prepend the new line, keep the newest 20, replace
  the whole section.

The file must stay small. `/home/byte/Area_51/agents/verify-state.sh` rejects it
above 8 KB, with duplicate sections, with more than four gate rows, or with more
than 20 history entries.

Then:

1. Run `/home/byte/Area_51/agents/check-contract.py <phase>`. It must print
   `CONTRACT OK`; an unmet contract is not a finished phase.
2. Post the four-line shift note in chat.
3. Run `agents/verify-state.sh` from the project root. It must print `STATE OK`.
4. Stop. Do not start the next phase.

## Contracts

Each phase has a machine-checked contract in `agents/contracts.yml`: the
artifacts it must leave, the state sections that must be filled, and the gate
status it may set. Run `/home/byte/Area_51/agents/check-contract.py <phase>` and
require `CONTRACT OK`. `--warn` reports a legacy gap without blocking.

## Canonical paths

| Path                                    | Type        | Owner                                 |
| --------------------------------------- | ----------- | ------------------------------------- |
| `product.md`                            | tracker     | 6yte96                                |
| `brief.md`                              | tracker     | 6yte96                                |
| `state.md`                              | tracker     | every agent; gates and history inside |
| `spec.md`                               | spec        | 6yte96 / Architect                    |
| `architecture/ADR-<n>.md`               | decision    | Architect                             |
| `contracts.md`                          | reference   | Architect                             |
| `threat-model.md`                       | reference   | Architect                             |
| `test-plan.md`                          | reference   | Architect                             |
| `test-report.md`                        | reference   | QA                                    |
| `research/<slug>.md`                    | research    | 6yte96 or a research child            |
| `plans/<slug>.md`                       | plan        | Backend Builder / Frontend Builder    |
| `bugs/<slug>.md`                        | bug         | QA or the builder                     |
| `releases/<version>.md`                 | release     | 6yte96                                |
| `operations/deployments/<env>.md`       | deployment  | DevOps Engineer                       |
| `operations/runbooks/<service>.md`      | runbook     | DevOps Engineer                       |
| `operations/incidents/<date>-<slug>.md` | incident    | DevOps Engineer                       |
| `seo/audits/<date>-<slug>.md`           | seo-audit   | SEO Engineer                          |
| `seo/issues/<slug>.md`                  | seo-issue   | SEO Engineer                          |
| `seo/keywords/<cluster>.md`             | keyword-map | SEO Engineer                          |
| `learnings/<slug>.md`                   | learning    | anyone                                |

## Gates table

``` markdown
## Gates
| Gate | Decision | Date | Evidence |
|---|---|---|---|
| scope | approved | 2026-12-04 | one story, one flow |
| stack | pending | | |
| deploy | pending | | |
| ship | pending | | |
```

A gate changes from `pending` to `approved` or `rejected` in `state.md`. No
separate file.

## Rules

- One project, one graph. No cross-project links.
- Never `mv` or hand-delete a document; use `iwe rename` or `iwe delete`.
- A hub link, not a directory, makes a document part of a family.
- Hubs use bullet links (`- [Doc](doc.md)`). A link alone on a line is a block
  reference and is inlined by `iwe retrieve -d`; keep those only for the live
  board.
- One live handoff file: `state.md`. No per-step handoffs, gate files, or log.
- `docs/team` is Markdown only. No code, binaries, screenshots, or generated
  artifacts. Link to code; never copy it in. QA never files bugs against this
  graph.
- `/home/byte/Area_51/agents/check-contract.py <phase>` must print `CONTRACT OK`
  before you close a phase.
- `/home/byte/Area_51/agents/verify-state.sh` must print `STATE OK` before you
  stop.
- No secrets, tokens, or customer data in the graph.
- No permission prompts: background runs never wait for an active tab. The
  destructive-command guard still denies recursive delete of `/` or the home
  root, force-push to `main`/`master`/`trunk`, and raw disk writes.
- Model policy: default `opencode-go/deepseek-v4.1-flash`; 6yte96, Architect,
  QA, SEO Engineer, DevOps Engineer, and Maintainer run
  `opencode-go/deepseek-v4.1-flash#high`. Free models are allowed;
  `opencode-go/glm-5.3-flash` is the fallback, never the default. No paid model
  without a new founder decision. QA family separation is waived for cost.
