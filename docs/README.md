# docs/

Every document in this repository lives here, except the three that have to be at the root
for tools to find them: [`../README.md`](../README.md) (the front door),
[`../AGENTS.md`](../AGENTS.md) (the map an agent reads first), and
[`../python/README.md`](../python/README.md) (the package's long description, which
`pyproject.toml` names as `readme`).

## Start here

| doc | what it answers |
|---|---|
| [`ARCHITECTURE-LENS.md`](ARCHITECTURE-LENS.md) | **the angle behind every architectural decision** — own your intelligence, data and model; the worker knows it is a worker and consciously borrows capability; read before changing routing, escalation, prompts, the wire format or the training path |
| [`STATUS.md`](STATUS.md) | **where the product is now** — what works, what is verified, the number that decides the fine-tune, what happens next |
| [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md) | **the permission boundary, measured** — real delegated, worker-only and private runs: what crossed, what stayed, and the caveats behind the numbers |
| [`DEMO-2026-11-10.md`](DEMO-2026-11-10.md) | **the demo path on real hardware** — a Colab T4 worker on Ollama, the real gateway and dashboard, the accelerator gate passing, and why the demo uses 4B rather than 0.8B |
| [`ROADMAP.md`](ROADMAP.md) | **where it is going** — the one-runner and one-package decisions, and the phases in order |
| [`FAILURES.md`](FAILURES.md) | **what already went wrong and how not to repeat it** — read before touching the Kaggle train/publish path |
| [`HANDOFF.md`](HANDOFF.md) | **how it got here** — the decision history; §7k is the fine-tune |
| [`WORKER-MODES.md`](WORKER-MODES.md) | the product picture: the two modes, and the invariant that the worker authors everything that leaves |
| [`HARNESS-INTEGRATION.md`](HARNESS-INTEGRATION.md) | the harness contract: `/v1/capabilities`, which fields are honoured, how to prove the gate is on the path |
| [`REVIEW-SUGGESTIONS.md`](REVIEW-SUGGESTIONS.md) | the 2026-10-21 review findings, their resolution, and the one deferred refactor |

## Reference

| doc | what it covers |
|---|---|
| [`WORKER-CONTRACT.md`](WORKER-CONTRACT.md) | the worker's wire format and the dataset contract; §3 carries the measurements |
| [`FINE-TUNE-RULES.md`](FINE-TUNE-RULES.md) | the rules a worker fine-tune and its dataset must obey — what a row may be, what a run may claim, and which rules are machine-checked |
| [`ASK-SPEC.md`](ASK-SPEC.md) | the ask/envelope protocol (Mode 1) |
| [`NEXT-SESSION.md`](NEXT-SESSION.md) | **start here to carry the work forward** — where the work is, what to do in order, and what needs a human |
| [`ARCHITECTURE-DIAGRAM.md`](ARCHITECTURE-DIAGRAM.md) | **the whole system as a picture** — the rendered graph/tree HTML, a Mermaid diagram that renders on GitHub, and a prompt to draw it — plus what a reader should be able to answer from it |
| [`MEASURING-DECISIONS.md`](MEASURING-DECISIONS.md) | **the decision log turned into numbers** — escalation and recovery rates, whether the complexity estimate separates hard from easy, and what the first 10-task run actually showed |
| [`COLAB-MEASURE.md`](COLAB-MEASURE.md) | taking the Phase 2 two-arm grammar measurement on a free Colab T4 — and why the dev box cannot take it at all |
| [`MODEL-RUNNERS.md`](MODEL-RUNNERS.md) | the dashboard runner layer — llama.cpp, unsloth, codespaces — and the nCtx window |
| [`PYTHON-MIGRATION.md`](PYTHON-MIGRATION.md) | the TS→Python migration map and milestone status |

## Training and setup

| doc | what it covers |
|---|---|
| [`QUICK-TRAIN.md`](QUICK-TRAIN.md) | the shortest path to `outfall train` |
| [`SETUP-TRAINING.md`](SETUP-TRAINING.md) | glibc, codespace and Docker environments for training |
| [`REWRITE-DATASET.md`](REWRITE-DATASET.md) | the dataset builder, validator and evaluator — code in `python/tools/rewrite_dataset/` |
| [`COLAB.md`](COLAB.md) | the Colab/T4 training narrative, serving path, troubleshooting |
| [`WORKER-T4.md`](WORKER-T4.md) | the 2026-10-10 T4 run and its scores |
| [`PRODUCT.md`](PRODUCT.md) | the original product description — historical; STATUS wins where they disagree |

## History

| doc | what it covers |
|---|---|
| [`CHANGELOG.md`](CHANGELOG.md) | released versions, Keep a Changelog format |
