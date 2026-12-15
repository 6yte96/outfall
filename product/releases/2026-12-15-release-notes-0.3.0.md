# Outfall 0.3.0 — Hybrid Beta

The first beta where an owned agent does the work and borrows the frontier through
a boundary you can see.

**The frontier gets the brief. Never the conversation.**

## What this is

A local worker answers first and uses the tools your harness already has. When a
task needs more, the frontier is a capability:

- **consult** (`model: guide`) for a procedure,
- **delegate** for a plan, from a brief the worker wrote,
- **`outfall_consult`** as a native tool the router injects and handles itself.

Both paths cross only through the deterministic gate, and the receipt is written
before the call. One base URL serves OpenAI Chat, OpenAI Responses and Anthropic
Messages, so the agent you already run can point at it.

## What ships

- the deterministic gate: generalise → redact → rescan → block;
- private mode: nothing crosses (a 400 for `guide`, before any stream);
- the prepared crossing receipt, and an unwritable ledger blocks the call;
- the three wire surfaces, tool relay, and the harness seam;
- the router-injected `outfall_consult` tool;
- the dashboard and the CLI;
- the production wheel and sdist: MIT licence, `py.typed`, dashboard assets;
- the Pi reference: `outfall connect pi` writes `router`, `local`, `guide`, and
  the `pi-outfall` extension adds status, receipts, modes and private mode.

## What does not ship

- the learning engine and portable memory/context export (0.4.0);
- a packaged Pi client (a Pi extension and a recipe ship);
- managed runners (the worker host is configured in Outfall);
- multi-user, SSO, approval flow, or a hosted service;
- MCP, vision;
- a cost guarantee.

## Measured

- **1,094 hermetic tests**; ruff and mypy strict clean.
- **0/23 leaks, 0/25 over-redactions** on the privacy corpus.
- **129,964-token** context request answered correctly on an API worker.
- **Six-tool worker scorecard: 100 %** (n=32, 8/8 seeds) on Qwen3.8-27B, with
  `tool_result%` 66.7 and `tool_absent%` 75 still below where we want them.
- The hybrid verified on Pi with real providers: tool turn, guide (prepared ask
  receipt), delegate (prepared delegation receipt).

The worker is the next chapter: the release target is Qwen3-Coder-30B-A3B on
vLLM at 256k, and its scorecard is not in this release. We publish what we have
with its runtime, and the gap beside it.

## Limits

- Single operator, one process.
- `guide` is invoked by the user or harness; the worker does not auto-consult.
- A 24 GB worker host is a 16–32k context, not 256k.
- The worker host is a trust boundary: "a host you control", not "your laptop".

## Install

```bash
pip install outfall        # or: uv tool install outfall
outfall init               # a worker: Ollama, or --llama-cpp
outfall                    # the gateway, the token and the dashboard URL
outfall connect pi         # the harness provider block
```

MIT. Four runtime dependencies. Weights and `llama-server` are fetched at first
run, never shipped in the wheel.
