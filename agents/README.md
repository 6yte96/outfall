# Outfall team agents

Six OpenCode **primary modes**: four delivery seats, one lead-side product
seat, and one workforce maintainer outside delivery. The human lead runs the
session; the mode sets the seat's write scope.

OpenCode has no agent-order field and sorts primary modes by ID. These names are
clean on purpose, so **Tab+Shift is alphabetical**. The intended workflow order
is not the cycle order:

```text
plan (built-in) → Product Designer → Solution Architect → Systems Engineer
  → Training Engineer → Verification Demo → Workforce Maintainer
```

`plan` is the project's default agent (`.opencode/opencode.json`), so a new
session starts there.

| Mode | Seat | Writes |
|---|---|---|
| `Product Designer` | Product Designer (lead-side) | `product/`, `README.md`, `docs/WHAT-IS-OUTFALL.md` |
| `Solution Architect` | Solution Architect | docs, except `STATUS.md`, `DEMO.md`, `WHAT-IS-OUTFALL.md`, `history/` |
| `Systems Engineer` | Systems Engineer (Runtime) | request path, gateway, privacy, providers, CLI, their tests |
| `Training Engineer` | Training Engineer (Worker/Model) | dataset, training, export, eval, runners, training docs |
| `Verification Demo` | Verification & Demo Engineer | tests, CI, release, demo |
| `Workforce Maintainer` | Management / HR | the team ecosystem, contracts, scopes, verifier |

## Start a session

Start in `plan` to scope the question, then switch to the seat that owns it. Open
a session in the repo, pick the mode, then one line:

```text
Act as the Outfall systems engineer according to agents/systems-engineer.md.
Task: make the six-tool turn relay a well-formed call on the stock worker.
```

```text
Act as the Outfall product designer according to agents/product-designer.md.
Task: decide whether the worker fine-tune or the harness relay is the next
release bet, and write the brief for the site handoff.
```

The mode is the permission boundary; the contract is the job. Read both before
writing.

## What / how / whether

| Question | Owner |
|---|---|
| What do we build, for whom, why now, and in what order? | **Product Designer** |
| How is it built, and what must stay true? | **Solution Architect** |
| Is it proven? | **Verification & Demo Engineer** |
| Does it ship? | **Lead** |

The Product Designer decides the product shape and proposes the release; the
Solution Architect decides the technical shape; the Lead makes the final call.
No seat overrules another outside its question.

## The Workforce Maintainer

The Workforce Maintainer is the **management / HR seat outside the delivery
team**. Use it when the change is structural: add or retire a seat, change a
write scope, update a contract, run the verifier, onboard someone, or change the
team's cadence. It maintains the team, not the product: no code, no tests, no
roadmap, no public copy.

## Rules every seat knows

1. **One owner per surface.** You write only inside your frontmatter scope. If a
   change needs another seat's path, stop and say so; do not edit it.
2. **Read the map and the state first:** `AGENTS.md`, then `docs/STATUS.md`.
3. **Graph before grep, when the graph exists:** if `graphify-out/graph.json`
   exists, run `graphify query "<question>"` before raw search and
   `graphify update .` after code changes. If it does not exist, go straight to
   `grep`/`read` and say the graph is absent.
4. **No claim without a run.** Quote the command and its output. "Should work"
   is not evidence.
5. **The author never merges their own work.** CI is the floor; the human lead
   merges.
6. **The gate stays deterministic and on the path:** generalise → redact →
   rescan → block, prepared crossing record before the provider call. No
   transcript forwarding. Tool turns stay local.
7. **Pure Python, no second language.** The dashboard is plain JS with no build
   step.
8. **One question per change.** Leave the next question open rather than
   pre-empting it.
9. **Escalate with a decision, not a status.** One page: question, options,
   recommendation, what you need.
10. **When done:** changed files, exact evidence, and what is still open.

`python/tests/` is the one shared surface: the seat that changes behaviour writes
the failing-first test; Verification owns the suite's strategy and may add
regression tests anywhere. No seat edits another seat's module to make a test
pass.

## The lead is not a mode

The human lead decides priority, scope, merge, release, and risk acceptance. No
agent merges, publishes, or accepts risk. The lead owns `docs/STATUS.md` and the
contracts in `agents/` and `.opencode/agents/`.

The Product Designer is the one mode that sits beside the lead rather than
inside delivery: it shapes the market, the roadmap, the release, and the public
message. It still cannot ship, merge, or approve an architecture.

The Workforce Maintainer sits outside delivery too, but on the other side: it
owns the team's structure and contracts, not the product.

## Public handoffs

The Product Designer writes the release brief and the site handoff in
`product/`. `outfall-site` is a separate repo; the handoff is Markdown, and no
site code or Node tooling enters this repo. Every claim in the handoff carries
its evidence and verified date. The site owner publishes; the lead approves.

## Verify the wiring

```bash
bash scripts/verify-agents.sh
```

It checks that every role has a contract and a mode, that each mode declares a
write scope, that internal scopes are workspace-relative, that the modes are
registered with OpenCode, that no numeric or leading-space prefix is left behind,
and that no retired mode is referenced.

## Ready check before the first session

1. `bash scripts/verify-agents.sh` passes.
2. `opencode debug agents` lists the six modes.
3. The product baseline is green: `uv run pytest -q`,
   `uv run ruff check src tests`, `uv run mypy src`.
4. Commit `agents/`, `.opencode/`, `product/`, and `scripts/` so every seat
   shares the same modes.
5. Start in `plan`, then switch to the seat that owns the question.

## Changing the team

Structural changes belong to the Workforce Maintainer with the lead's approval,
not to an operational mode: adding or retiring a seat, changing a write scope,
changing a contract. Update the contract, the mode file, this map, and run the
verifier in the same pass.
