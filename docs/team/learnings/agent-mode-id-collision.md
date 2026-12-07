---
type: learning
kind: trap
created: 2026-12-02
description: A project mode whose id equals a workspace team role shadows that role and blocks spawning it.
generated:
  by: Maintainer/deepseek-v4.1-flash
  at: 2026-12-02T22:10:00Z
---

# A project mode id shadows a workspace role of the same name

## Trap

OpenCode resolves agents by **id**. A project mode at `.opencode/agents/<id>.md`
wins over the workspace role at `~/.config/opencode/agents/<id>.md`. When the
project defines `Product Designer` and `Solution Architect` as `mode: primary`,
the global workspace roles of the same ids disappear: `opencode debug agents`
reports the project variant for both ids, the workspace variants are never
listed, and the supervisor cannot spawn them as subagents. Nothing errors — the
roles are simply unreachable.

## Symptom

`opencode debug agents` shows `Product Designer | primary` where the team role
should be `Product Designer | all`, and every spawn of that role silently
resolves to the project mode.

## Fix

Prefix project-specific modes so their ids are unique — here
`Outfall Product Designer` and `Outfall Solution Architect` — and leave the
workspace role ids clean. Renaming the file renames the id; there is no separate
id field to edit.

When renaming, update every reference that names the **mode id**:

- the `**Mode:**` line in the role contract (`agents/<role>.md`) — the seat name
  stays the same;
- `agents/README.md` mode table and workflow text;
- `MODE_IDS` and any hardcoded mode list in `scripts/verify-agents.sh`.

## Check

After the rename, `opencode debug agents` must show both ids:

``` text
Product Designer | all          # workspace role, spawnable
Outfall Product Designer | primary   # project mode
```

## Scope

Seat/role names are not mode ids. A handoff saying `agent: Product Designer`
refers to the workspace role; only the OpenCode mode id carries the prefix.
