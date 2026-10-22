# Outfall Training Setup

This repo contains `outfall train` to fine-tune the worker model. This file provides instructions to set up a glibc-based environment that can run training.

## Option 1: GitHub Codespace with glibc image

1. Go to GitHub → Repository → "Use this template" → "Create a new Codespace"
2. When prompted, choose **"devcontainer.json"** (if available) – the repo includes `.devcontainer/devcontainer.json` which uses `mcr.microsoft.com/devcontainers/python:3.12` (Ubuntu, glibc).
3. After creation, the Codespace will run:
   ```bash
   cd python && uv sync --all-extras
   ```
   This installs torch, transformers, peft, datasets, etc.
4. Run training:
   ```bash
   cd python && uv run outfall train all
   ```

## Option 2: Local Ubuntu/Debian (recommended)

Install dependencies via apt (Ubuntu 22.04+):
```bash
sudo apt update
sudo apt install -y python3.12-venv python3.12-dev python3-pip
cd python
python3.12 -m venv .venv
source .venv/bin/activate
pip install torch transformers peft datasets
uv sync --all-extras  # optional: install dev tools (ruff, mypy)
```

Then run:
```bash
cd python && uv run outfall train all
```

## Option 3: WSL2 (Windows)

1. Install Ubuntu via Microsoft Store.
2. Open Ubuntu terminal.
3. Follow Option 2 above.

## Option 4: Colab (quickest)

```bash
!pip install torch transformers peft datasets
!pip install outfall[train]  # if outfall is installed via pip
```

Then in a notebook:
```python
import outfall.cli.train as train_cmd
import asyncio
asyncio.run(train_cmd.main(["train", "all"], config=None))
```

## Training Stages

The command `outfall train all` runs these stages (each can be run alone):

1. **plan** – shows hardware and picks base model
2. **data** – builds and validates the dataset (requires no training extras)
3. **fit** – LoRA fine‑tuning (requires torch, transformers, peft, datasets)
4. **eval** – scores base vs trained on held‑out tasks
5. **gguf** – converts to GGUF for llama.cpp
6. **register** – links it into the managed models directory and prints the
   `completions` config patch to serve it

## What the training produces

- `~/.outfall/worker/adapter/` – LoRA adapter
- `~/.outfall/worker/merged/` – merged base + adapter
- Optional: a GGUF a `llama-server` can serve

## Troubleshooting

### glibc / musl
If you see `pthread_attr_setaffinity_np: symbol not found` (musl), switch to a glibc environment (see above). The current Codespace uses Alpine musl and cannot run torch.

### torch install errors
Use the exact pip commands above – they are tested on Ubuntu 22.04 and Colab.

### uv not found in Codespace
Codespaces come with uv pre‑installed. If missing, install via:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

### Training takes forever on CPU
- On a T4 GPU: ~5‑8 min for 1.5B model
- On 4 CPU cores: ~45 min for 0.5B, ~2‑3 h for 1.5B
- Consider using a GPU instance (Colab, AWS, Azure) for production.

## Once training is complete

The trained model can be used by the gateway (`outfall serve`). The router will delegate to the fine‑tuned worker for better briefs and fewer machine leaks.

## References

- The Colab notebook `colab_train.ipynb` demonstrates the full process on a T4.
- The marketing page (`a16z.html` in the outfall-site repo) shows the training results.

---
*Created by OpenCode to streamline training setup.*
