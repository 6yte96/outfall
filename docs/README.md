# docs

Current documentation for this repository. Two rules:

1. **A current doc describes the tree as it is.** If it disagrees with the code,
   the code wins and the doc is a bug.
2. **History is not documentation.** Superseded pages live in
   [`history/`](history/README.md), are not linked from the reading path, and are
   not maintained.

Both are enforced by `python/tests/docs_test.py`: relative links must resolve,
every page here must be indexed on this page (and every page in `history/` on
that index), and every repo path a current doc names in backticks must exist.
Move a page to `history/` when the tree outgrows it, add it to the history index,
and the test keeps the two lists honest.

The three files that stay outside this folder are [`../README.md`](../README.md)
(the front door), [`../AGENTS.md`](../AGENTS.md) (the map an agent reads first),
and [`../python/README.md`](../python/README.md) (the package description named by
`pyproject.toml`).

## Team memory

The live team state is [`team/state.md`](team/state.md) in the isolated IWE
graph. It records the current phase, decisions, gates, and history; it is not
product documentation. The product docs below remain the authority on the code.

## What it is

[`WHAT-IS-OUTFALL.md`](WHAT-IS-OUTFALL.md) is the product in plain language: what
Outfall is, what it does, the outcomes it is built for, and why it takes the
architecture it does. It is the page to give someone who does not want the
technical detail. `STATUS.md` remains the authority on what works today.

## Read in this order

| # | doc | what it answers |
|---|---|---|
| 1 | [`../AGENTS.md`](../AGENTS.md) | where everything lives, and the conventions |
| 2 | [`STATUS.md`](STATUS.md) | what works today, the numbers that decide, what is next |
| 3 | [`WORKER-MODES.md`](WORKER-MODES.md) | the product: two modes, and the invariant that the worker authors everything that leaves |
| 4 | [`ARCHITECTURE-LENS.md`](ARCHITECTURE-LENS.md) | why the architecture is shaped this way; read before changing routing, escalation, prompts or the gate |
| 5 | [`HARNESS-INTEGRATION.md`](HARNESS-INTEGRATION.md) | the contract a harness codes against: `/v1/capabilities`, honoured fields, proving the gate is on the path |
| 6 | [`HARNESS-ARCHITECTURE.md`](HARNESS-ARCHITECTURE.md) | one router, three wire surfaces, the layer stack, and transparent tool-turn delegation |

## Reference

| doc | what it covers |
|---|---|
| [`WORKER-CONTRACT.md`](WORKER-CONTRACT.md) | the worker's wire format, the dataset contract, and the measurements behind them |
| [`ASK-SPEC.md`](ASK-SPEC.md) | the ASK/teacher protocol (Mode 1) and the knowledge cache |
| [`MODEL-RUNNERS.md`](MODEL-RUNNERS.md) | the runner layer: llama.cpp, Codespaces, model acquisition, the nCtx window |
| [`USER-JOURNEY.md`](USER-JOURNEY.md) | the one-command install and first run, as a contract |
| [`DEMO.md`](DEMO.md) | run the demo locally, and what the real runs proved |
| [`FAILURES.md`](FAILURES.md) | every trap the Kaggle train/publish path has paid for, and the probe that now guards it |
| [`FINE-TUNE-RULES.md`](FINE-TUNE-RULES.md) | what a training row and a run are allowed to claim, and which rules are machine-checked |

## Training

| doc | what it covers |
|---|---|
| [`REWRITE-DATASET.md`](REWRITE-DATASET.md) | the dataset builder, validator and evaluator in `python/tools/rewrite_dataset/` |
| [`TRAINING-SETUP.md`](TRAINING-SETUP.md) | Docker, devcontainer, local and WSL environments, the stages, and the artifacts a run produces |
| [`COLAB.md`](COLAB.md) | the Colab/T4 training narrative, serving path and troubleshooting |

## History

[`history/README.md`](history/README.md) indexes the superseded pages: the build
log, the old roadmap and migration map, released changelog, earlier demos, and
one-off reviews. They are kept for provenance only. When a current doc and a
history doc disagree, the current doc wins.
