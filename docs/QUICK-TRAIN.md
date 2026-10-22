# Quick Training Setup

This document provides the fastest way to get `outfall train` running.

## 🐳 Docker (Recommended)

If you have Docker, the quickest way is to run a container with the devcontainer image.

```bash
# From the repo root:
docker compose up -d outfall-train
# Wait for setup (typically 2-3 minutes)
# In another terminal:
docker exec -it $(docker compose ps -q outfall-train) bash
cd /workspaces/outfall/python && uv run outfall train all
```

The container will install all training extras (torch, transformers, peft, datasets) and be ready for training.

## 🐧 Local Ubuntu/Debian (Fast)

```bash
# Ubuntu/Debian only
sudo apt update
sudo apt install -y python3.12-venv python3-pip
cd python
python3.12 -m venv .venv
source .venv/bin/activate
pip install torch transformers peft datasets
uv sync --all-extras
cd python && uv run outfall train all
```

## 🐳 GitHub Codespace with glibc

1. Go to GitHub → Repository → "Use this template" → "Create a new Codespace"
2. When prompted, choose **"devcontainer.json"** (if available) – the repo includes `.devcontainer/devcontainer.json` which uses `mcr.microsoft.com/devcontainers/python:3.12` (Ubuntu, glibc).
3. The Codespace will run:
   ```bash
   cd python && uv sync --all-extras
   ```
4. Then run:
   ```bash
   cd python && uv run outfall train all
   ```

## 🚫 Alpine / musl (Current Codespace)

The current environment uses Alpine musl, which lacks glibc needed for PyTorch. Training cannot run here.

**Workarounds:**
- Use Docker (see above)
- Create a new Codespace with the devcontainer (Ubuntu)
- Use a local glibc system

## 📁 What this repo contains

- `python/src/outfall/cli/train.py` – `outfall train` command
- `python/src/outfall/core/worker_train.py` – training pipeline
- `python/tools/rewrite_dataset/demo_autoask.py` – demo of auto‑ASK end‑to‑end
- `SETUP-TRAINING.md` – detailed setup instructions
- `.devcontainer/devcontainer.json` – recommended devcontainer config

## 🚀 Once training is done

The trained model can be used with the gateway (`outfall serve`). The worker will write better briefs and delegate fewer machine details.

## 📊 Expected training results

Based on Colab T4 training (1.5B model):
- Withheld% (never leaks machine): ~96.6%
- Coverage% (keeps substance): ~72.2%

These metrics will be shown by `outfall train eval`.

## 🔧 Full command reference

```bash
# Plan what will happen
cd python && uv run outfall train plan

# Build dataset
cd python && uv run outfall train data

# Fine‑tune (requires training extras)
cd python && uv run outfall train fit

# Evaluate
cd python && uv run outfall train eval

# Export to GGUF for the llama.cpp worker
cd python && uv run outfall train gguf

# Put the GGUF where the worker host looks, and print the config change
cd python && uv run outfall train register
```

Run `outfall train all` for the complete pipeline.

---
*Created to streamline Outfall training setup.*
