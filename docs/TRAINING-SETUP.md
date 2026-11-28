# Training setup

**Status:** current. This page gets a machine ready to run `outfall train`. It
does not repeat what the run *is*: the run narrative is [`COLAB.md`](COLAB.md),
the rules a run must obey are [`FINE-TUNE-RULES.md`](FINE-TUNE-RULES.md), the
traps that have already cost GPU hours are [`FAILURES.md`](FAILURES.md), and the
numbers that decide the next step are in [`STATUS.md`](STATUS.md).

Training is a **maintainer path, not a shipped feature.** The dataset builder
lives in `python/tools/rewrite_dataset/`, which the wheel does not carry
(`pyproject.toml` packages `src/outfall` only). `outfall train` from an
installed wheel fails with that instruction on purpose. **Start from a
source checkout.**

```bash
git clone https://github.com/6yte96/outfall && cd outfall/python
uv sync --all-extras          # torch, transformers, peft, datasets
uv run outfall train plan     # what this machine can actually train, and why
```

`plan` is not decoration. It prints the hardware the runtime was really given,
and the training stage refuses a ≥1.5B base on CPU rather than starting a run
that cannot finish (`FAILURES.md` §1.2). Read its output before spending a GPU
hour.

## Docker (recommended)

The repo ships `docker-compose.yml`, which mounts the checkout at
`/workspaces/outfall` and prepares the Python 3.12 image:

```bash
# from the repo root
docker compose up -d outfall-train
docker exec -it "$(docker compose ps -q outfall-train)" bash
cd /workspaces/outfall/python
uv run outfall train all
```

The first start runs `uv sync --all-extras`, so allow a few minutes.

## Devcontainer / Codespace

`.devcontainer/devcontainer.json` uses the same
`mcr.microsoft.com/devcontainers/python:3.12` image and runs
`uv sync --all-extras` on create. Open the repository in a Codespace with that
devcontainer selected, then:

```bash
cd python && uv run outfall train all
```

A Codespace image based on **Alpine/musl cannot run PyTorch** (the symptom is
`pthread_attr_setaffinity_np: symbol not found`). Use the devcontainer image or
Docker above; do not debug torch inside musl.

## Local Ubuntu / Debian

```bash
sudo apt update
sudo apt install -y python3.12-venv python3.12-dev
cd python
uv sync --all-extras
uv run outfall train all
```

`uv` creates and owns the virtualenv; a separate `pip install torch …` is
redundant and can disagree with the lockfile.

## WSL2

Install Ubuntu from the Microsoft Store and follow the local section above.

## Colab

The full narrative, including the two-arm evaluation and the six notebook bugs
that were paid for, is [`COLAB.md`](COLAB.md). Two things to carry over:

- the notebook runs from a **checkout**, not from `pip install outfall[train]`;
  the builder is not in the wheel;
- run the **base model through the same eval before training**, or the trained
  number has nothing to be compared against.

## Stages

`outfall train [stages]`, verified from `outfall train --help`:

| stage | what it does | needs training extras |
|---|---|---|
| `plan` | shows the hardware it got and picks a base model | no |
| `data` | builds and validates the dataset | no |
| `fit` | trains the LoRA adapter | yes |
| `eval` | scores base vs trained on the held-out split | yes |
| `gguf` | merges and exports a GGUF for a completion host | yes |
| `register` | links the GGUF under the models dir, prints the config patch | no |
| `all` | `plan data fit eval gguf register` | — |

The default working directory is `~/.outfall/worker` (`--out` overrides it).

## What a run produces

- `~/.outfall/worker/adapter/` — the LoRA adapter. **This is the artifact a run
  must produce**; an interrupted run still leaves the last checkpoint's adapter.
- `~/.outfall/worker/merged/` — the fp16 base with the adapter applied.
- `~/.outfall/worker/outfall-worker.gguf` plus quantised variants — what a
  `llama-server` serves.
- `outfall train register` links the GGUF into `OUTFALL_MODELS_DIR` (copying when
  the filesystem cannot link) and prints the `local.provider: "completions"` config
  patch. It does not edit the config for you.

## Without a GPU

The two end stages are reproducible on any machine:

```bash
cd python/tools
uv run python -m rewrite_dataset.build 4      # 464 rows: 360 train / 104 held-out
uv run python -m rewrite_dataset.evaluate --model <id> --provider ollama
```

See [`REWRITE-DATASET.md`](REWRITE-DATASET.md) for the builder, validator and
evaluator, and [`MODEL-RUNNERS.md`](MODEL-RUNNERS.md) for serving the result.
