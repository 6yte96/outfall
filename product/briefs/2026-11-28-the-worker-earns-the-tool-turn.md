# The worker earns the tool turn

**Product brief — proposed, 2026-11-28.** Owner: Product Designer. Decision:
**proposed** (not approved). Every number below is sourced; nothing is projected.

## The problem

An agent is only as useful as the tools it can drive. Outfall's promise is that the
agent loop stays in your harness, on your machine, and the frontier only ever
receives a worker-written task. That promise is already demonstrable at the
boundary — the gate, the prepared crossing record, and the local tool relay are
measured and pinned. It is not yet demonstrable in the one workflow developers
actually run: an agent editing their code.

The worker that must choose the tool is stock, and on the measured rows it gets the
call right **37.5 %** of the time (`six_tool_call%`, STATUS, 2026-11-28). The bar is
**> 80 %**. On those rows the call is wrong more often than it is right, and no
amount of gateway compatibility fixes that impression.

The market gap is not "another router". A router decides *where* traffic goes.
Outfall's differentiator is that the outbound artifact is *authored by the local
worker* and *recorded before it is sent*. If the worker cannot drive a tool turn,
that differentiator is invisible in the workflow that matters.

## User

**Primary — the harness developer.** One machine, 16 GB, at least one provider key,
already driving an agent harness. They will judge the product on the first tool
turn, not on the architecture.

**Secondary — the security / platform owner.** They sign off on outbound AI
traffic. They will judge the boundary, which is already measured; they will not
rescue a worker that cannot work.

## Evidence

| Evidence | Source | Date |
|---|---|---|
| `six_tool_call%` = **37.5** on stock phi4-mini, llama.cpp, 30 rows | `docs/STATUS.md` | 2026-11-28 |
| Release bar **> 80 %** on the same rows and host, other rates unregressed | `docs/STATUS.md` | 2026-11-28 |
| Ollama scores the same model at **50.0**, which is why the bar is measured on the runtime the product serves | `docs/STATUS.md` | 2026-11-28 |
| A native tool call was relayed in **1.1 s** on a Colab T4 with `qwen3.5:4b` | `docs/DEMO.md` | 2026-11-10 |
| The harness conversation never crosses on a tool turn; a stuck worker may borrow a plan with its own brief | `docs/STATUS.md`; `tool_plan_test.py` | 2026-11-28 |
| The gate holds at **0/23 leaks, 0/25 over-redactions** | `docs/STATUS.md`; `privacy_corpus_test.py` | 2026-11-28 |
| Three wire surfaces relay tools, and unsupported fields 400 instead of being dropped | `docs/STATUS.md`; `harness_surface_test.py` | 2026-11-28 |

## The bet

If the worker clears the bar, the product can *show* the loop — worker picks the
tool, the harness executes it, nothing crosses — instead of arguing it. That is the
demo that makes the architecture legible and the first worker claim the site can
carry without an asterisk.

If it does not clear the bar, the boundary story still ships. The learning story
does not.

## In scope

- Dataset rows for tool turns, including the tool-turn delegation rows STATUS names
  as missing.
- The adapter and its GGUF export.
- The score on the same 30 rows and host (llama.cpp), using the repo's own
  evaluator.
- Regression on `tool_result%`, `no_tool_needed%`, `tool_absent%`.
- One six-tool turn through the gateway against the tuned worker.
- The public claim, only after the verification verdict.

## Out of scope

- M12 (subagent process, message bus, MCP) and auto-ask.
- Any change to the wire contract, the privacy gate, or the harness surface.
- A new harness integration.
- Vision, file input, remote tool relay.
- Training for a benchmark we did not define, or a number we cannot re-run.
- Pricing, packaging, or an enterprise edition.

## Success metric

`six_tool_call%` > 80 on the same 30 rows and host, with `tool_result%`,
`no_tool_needed%` and `tool_absent%` unregressed. The number today is 37.5.

## Release criterion

A verification verdict naming the command and its output, plus the six-tool gateway
run on a clean install. Only then may a release brief or the site call the worker
"tuned", quote a percentage, or demo a tool loop as reproducible.

## What not to say

- "tuned worker", "80 %", "knows your codebase", "learns your work" — until the
  verdict names them.
- "saves X %" or any cost number — the kept fraction is a character ratio for one
  task (`docs/DEMO.md`), not a savings claim.
- "the frontier never sees your data" — the gate removes recognised sensitive
  detail; a worker-written brief still crosses.
- "works with every harness" — three wire surfaces are pinned; that is not every
  harness.
- "private by default" — private is a per-request or per-config choice; the default
  is the brief path.
- "replaces the frontier" — it borrows it.
- Any enterprise capability named in the vision page that is not in the repo
  (multi-user keys, approval flow, per-team budgets).

## What would falsify the bet

- The score stays below the bar, or clears it only by regressing another rate.
- The six-tool turn cannot be reproduced through the gateway on a clean install.
- A user's first tool turn fails in a way the dataset does not cover.

## Owners

| Seat | Owns |
|---|---|
| Product Designer | scope, message, what not to say, this brief |
| Solution Architect | names the technical risk and the falsifier before build |
| Training Engineer | dataset, run, export |
| Verification & Demo Engineer | the score and the gateway run |
| Lead | the release call |
