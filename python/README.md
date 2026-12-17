# outfall

**A local-first AI agent with a frontier boundary.** A small model on your own machine answers every
request first. Only work it genuinely cannot do is escalated to a frontier model
— and only as a brief the worker wrote, after a deterministic gate has stripped
the machine's context.

> **The invariant:** the worker authors every byte that leaves, and every crossing
> is recorded *before* it happens. "What left this machine" is an audit trail, not
> a promise.

## Why

Every company now sends its context — code, tickets, customer data — to someone
else's model to get work done. Outfall inverts that: the model you own answers
first, and the model you rent only sees the problem, never your setup.

```text
                     ┌──────────────── your machine ────────────────┐
 request ──► worker ─┤ answers locally                              │
                     │ needs help? ──► ASK  (the teacher teaches)   │
                     │ beyond it?  ──► DELEGATE (the brief crosses) │
                     └───────────────────┬──────────────────────────┘
                                         │  gate: generalise → redact → rescan
                                         ▼
                             frontier model (brief only)
```

## Install

`outfall` is a CLI, so install it as one — isolated on your `PATH`, no virtualenv
to activate:

```bash
uv tool install outfall      # fastest, recommended
```

Either of these installs the same wheel:

```bash
pipx install outfall         # if you already use pipx
pip install outfall          # universal fallback
```

The published artefact is a wheel, so every installer gets identical code. `uv`
is first because the tool environment is disposable and the dependency resolve is
seconds; `pip` is there because it is on every machine that has Python.

## 60-second quickstart

```bash
outfall init            # a worker: Ollama if present, or `--llama-cpp` to fetch one
outfall                 # start the gateway, print the token and dashboard URL
```

Run both in the same directory: `init` writes `outfall.config.json` beside you and
`outfall` reads it from there.

Then either talk to it directly:

```bash
outfall chat "summarise this in one sentence: the deploy failed after the tests passed"
```

…or hand it to a harness you already use (any OpenAI- or Anthropic-compatible
client works):

```bash
outfall connect pi                  # writes pi's provider block, owner-only
pi --provider outfall --model router "design an exactly-once settlement ledger"
```

`model: router` is the default: the worker tries first and escalates when it must.
`model: local` forces the worker and never leaves the machine — even when the
worker emits `DELEGATE`, `ASK`, or a tool turn fails with `teacher.autoAsk` set.
`model: guide` consults the frontier for a guide, and the worker applies it locally.

## What you get

| | |
|---|---|
| **Local worker** | vLLM on a GPU server (`local.provider: "openai"`) or llama.cpp on a laptop (`completions`); Ollama stays the zero-install `outfall init` host; the worker model is swappable |
| **Two modes** | *guide* — the worker borrows instruction and does the work; *delegate* — the worker writes the brief and the frontier does it |
| **Deterministic gate** | generalise paths/hosts/repos → redact credentials → rescan → block. No model involved, so untrusted text cannot influence what is forwarded |
| **Crossing ledger** | the exact payload is written *before* the provider call; an unwritable record blocks the call (`outfall crossings`, `GET /api/crossings`) |
| **Audit log** | every gate outcome, JSONL, `outfall audit` |
| **Dashboard** | status, events, crossings, decisions, config at `/dashboard` |

## What it deliberately is **not**

- **Not an agent loop.** Tool calling belongs to your harness. Outfall **relays**
  tool definitions and tool calls to and from the local worker; it never executes
  one, and the harness conversation never crosses. A stuck worker may borrow a
  plan with a brief it wrote (`model: local` disables that).
- **Not a model.** It routes to the worker you already have.
- **Not a proxy that "cleans" text.** The worker authors the payload; the gate is
  the floor under that authorship, not the feature.

## Status

`0.4.0` (in development) — Apache-2.0, early, and honest about it. Pure Python, 1,136 tests, ruff + mypy strict
clean. Verified end to end with pi: local answers, gated delegation (in one
recorded run on one synthetic task, 90.6 % of a 4,574-character dossier stayed
local, with no PII in the crossed payload), worker-borrowed instructions on a
failed tool, and a crossing ledger written before every call.

The worker fine-tune is roadmap, not shipped: today's quality is whatever local
model you point it at.

## Documentation

Public docs live at <https://outfall.operivora.com>.

If you are working from a source checkout, the same material is in `docs/`:

- `STATUS.md` — what works, what is measured, what is next
- `ARCHITECTURE-LENS.md` — the ownership thesis and the decisions behind the design
- `WORKER-MODES.md` — the two modes and the authorship invariant
- `HARNESS-INTEGRATION.md` — the contract a harness codes against (`/v1/capabilities`)
- `DEMO.md` — run the demo, and what the real runs proved
- `FAILURES.md` — what has already gone wrong on the training path, and the probe that guards it

## License

Apache-2.0. The license ships with the package (`LICENSE`).
