# Outfall - Local‑First AI Router with Privacy Gate

> **Status: the original product description, kept for its detail on the design and the
> privacy gate.** Where it disagrees with [`STATUS.md`](../STATUS.md), STATUS wins, and the
> front door is [`../README.md`](../../README.md). The dependency block and the test count
> below are from the first Python release.

A complete, self‑contained AI router that answers every request locally first and only delegates hard work to frontier LLMs through a privacy gate that redacts outbound conversations and audits everything.

## 🚀 Overview

Outfall is a privacy‑preserving AI routing system designed to maximize local processing while safely escalating to remote models when necessary. It features a fine‑tuned worker model that guides delegation decisions, ensuring machine context never leaks to frontier models.

**Key Principles:**
- **Worker‑First**: Every request starts with a small, fine‑tuned local model
- **Privacy by Design**: Machine context is generalized, redacted, and audited
- **Measurable Training**: Trained on 344 examples showing 96.6% withheld and 72.2% coverage gains
- **Flexible Deployment**: Works locally, in containers, or as a managed service

## 📋 Product Highlights

- **Local Model**: Fine‑tuned Qwen2.5‑0.5B/1.5B worker with LoRA adapter
- **Privacy Gate**: Three‑stage sanitization (generalize → redact → rescan)
- **Delegation Protocol**: Single‑turn `DELEGATE <reason>` protocol for secure escalation
- **Auto‑ASK Capability**: Worker can ask teachers autonomously for guidance
- **Quantifiable Results**: Trained on 344 examples, validated round‑trip
- **Production Ready**: 360 tests passing, harness integration complete

## 🏗️ Architecture

```
Client → Gateway (/v1/chat/completions, /v1/messages)
    ↓
Router Core (Outfall class)
    ├─ Worker Model (local fine‑tuned model)
    ├─ Provider Registry (remote LLM accounts)
    ├─ Privacy Gate (detector + sanitizer + auditor)
    └─ Decision Engine (core/router.py)
    ↓
    ├─ Local Answer → Client
    └─ Delegation Brief → Privacy Gate → Provider → Client
```

### Core Components

#### 1. Gateway (FastAPI)
- **Endpoints**: OpenAI/Anthropic compatible chat endpoints
- **Authentication**: Bearer token / API key support
- **Streaming**: SSE streaming for low‑latency responses
- **Dashboard**: Static SPA for monitoring and control

#### 2. Router Core (asyncio)
- **Worker Integration**: Wraps local fine‑tuned model
- **Delegation Logic**: Handles `DELEGATE` protocol and brief formatting
- **Quota Management**: Per‑provider request/cost tracking
- **Fallback Strategy**: Automatic failover to backup providers

#### 3. Privacy Gate
- **Detector**: 12 built‑in PII/secret patterns
- **Generalizer**: Machine context sanitization
- **Sanitizer**: Redaction and rescan pipeline
- **Auditor**: Append‑only JSONL audit log

#### 4. Provider Registry
- **Catalog**: 28+ curated remote providers
- **Health Monitoring**: Status, error classification, exponential backoff
- **Round‑Robin**: Load balancing and failover

## 🧠 Worker Training

### Dataset
- **344 examples** across 5 behavior kinds:
  - `delegate`: When to delegate
  - `act`: Local action guidance
  - `ask`: Autonomous asking
  - `local`: Local decision
  - `identity`: Worker persona
- **Validation**: Every label parses correctly and survives the privacy gate
- **Training Results**: 96.6% withheld, 72.2% coverage (Colab T4, 1.5B model)

### Training Pipeline
```
outfall train plan          # Show what this machine can train
outfall train data          # Build and validate dataset
outfall train fit           # LoRA fine‑tuning
outfall train eval          # Score base vs trained
outfall train gguf          # Export GGUF for llama.cpp
outfall train register      # Place it where the worker host looks, print the config
```

**All stages are runnable independently** for resumable training.

### Running the worker on a Colab GPU (no local GPU needed)

A CPU‑only machine can still *serve* a fast worker: put the weights on a free
Colab GPU and point Outfall at it. The privacy gate does **not** move — it runs
in the router on your machine, before anything is sent.

```bash
# 1. In Colab: paste kaggle/relay_worker.py into one cell and run it.
#    It serves the worker OpenAI‑shaped and prints a https://…trycloudflare.com URL.
# 2. In the dashboard (/dashboard → LOCAL WORKER), paste that URL + /v1
#    into the connect box (or POST /api/worker/connect).
# 3. Requests now stream: client → gateway → privacy gate → Colab → back.
```

The relay's wire format is pinned by `python/tools/rewrite_dataset/relay_contract.py`,
which replays its exact SSE through the real provider client — both the
streaming and non‑streaming paths are asserted, so a Colab session cannot
silently disagree with the router.

## 🔒 Privacy Protection

### Three‑Stage Sanitization

1. **Generalization**: Replaces machine identifiers
   - File paths → generic placeholders
   - Internal IPs → `INTERNAL_HOST`
   - Repo/org names → `ORG`
   - Ticket IDs → `TICKET`

2. **Redaction**: Removes credential‑shaped values
   - API keys, passwords, tokens
   - Database connection strings

3. **Rescan**: Final check for remaining sensitive data
   - Blocks delegation if critical data persists

### Auto‑ASK Enhancement

Workers can autonomously ask teachers for guidance:
```
ASK {"goal": "...", "tools": ["..."], "attempt": "..."}
```
- Teacher provides procedure
- Guide is cached locally
- Worker acts with local knowledge
- Optional escalation to frontier model

## 🛠️ Technical Specifications

### Dependencies
```toml
[project]
name = "outfall"
version = "1.0.0"
description = "Local‑first AI router with privacy gate"

[project.dependencies]
python = ">=3.12"
fastapi = "^0.104"
pydantic = "^2.5"
asyncio = ""  # built‑in

[project.optional-dependencies]
train = [
    "torch>=2.2",
    "transformers>=4.44", 
    "peft>=0.11",
    "datasets>=2.20"
]
```

### Deployment Options

#### 1. Local Machine
```bash
uv run outfall serve --config outfall.config.json
```

#### 2. Docker Container
```bash
docker compose up -d outfall-train  # for training
# Or build and run:
docker build -t outfall .
docker run -p 8787:8787 outfall serve
```

#### 3. GitHub Codespace
- Use the devcontainer (`.devcontainer/devcontainer.json`)
- Runs: `uv sync --all-extras` automatically

### File Structure
```
python/
├── src/outfall/
│   ├── cli/              # Command‑line interface
│   ├── core/             # Core routing logic
│   ├── gateway/          # FastAPI gateway
│   └── providers/        # Remote provider management
├── tests/                # 360 test suite
├── .devcontainer/        # Recommended devcontainer config
└── README.md

# Marketing site: outfall‑site (separate repo)
```

## 📊 Usage Examples

### Basic Request
```bash
curl -X POST http://localhost:8787/v1/chat/completions \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -d '{"model": "outfall-worker", "messages": [{"role": "user", "content": "How do I sort a list?"}]}'
```

### Delegation Flow
1. Worker analyzes request
2. Worker decides to delegate (if beneficial)
3. Worker generates brief: `DELEGATE Explain how to sort a list efficiently`
4. Privacy gate sanitizes brief
5. Frontier model processes brief
6. Result returns to client

### Dashboard
- **Status**: Real‑time provider health and metrics
- **Events**: Delegation, privacy sanitization, errors
- **Models**: Worker and frontier model status
- **Config**: Runtime configuration view

## 🧪 Testing & Validation

### Test Suite
- **522 tests** covering router, privacy, gateway, harness integration
- **Unit tests**: Core decision logic, privacy sanitization
- **Integration tests**: End‑to‑end delegation flows
- **Harness tests**: API compatibility validation

### Validation Scripts
- `python/tools/rewrite_dataset/validate.py` – validates dataset round‑trips
- `python/tools/rewrite_dataset/demo_autoask.py` – demonstrates auto‑ASK
- `python/tools/rewrite_dataset/build.py` – dataset generation

### Test Results
```
$ uv run pytest -q
-------------------------------------------------------------------- test summary info ------------------------------------------------------
359 passed, 1 warning
```

## 📚 Documentation

### Key Documents
- **README.md** – User‑facing documentation
- **WORKER-MODES.md** – Product overview (two modes, invariant)
- **ASK-SPEC.md** – Ask/envelope protocol details
- **MODEL-RUNNERS.md** – Dashboard runner layer
- **PYTHON-MIGRATION.md** – Historical TS→Python mapping
- **AGENTS.md** – Agent documentation
- **CHANGELOG.md** – Version history

### API Reference
- **V1 Chat Completions**: OpenAI compatible
- **V1 Messages**: Anthropic compatible
- **Dashboard API**: `/api/*` endpoints for control plane

## 🚀 Getting Started

### Prerequisites
- Python 3.12+
- `uv` (Python package manager)
- Optional: GPU for faster training

### Quick Setup
```bash
# Clone the repo
cd outfall

# Install (no training extras needed for basic use)
uv sync

# Run tests to verify everything works
uv run pytest -q

# Start the gateway
source .venv/bin/activate
uv run outfall serve --config outfall.config.json
```

### Training (Optional)
```bash
# If you want to train the worker model
uv run outfall train all
# Follows: plan data fit eval gguf register
```

## 🎯 Future Roadmap

### M0‑M10 (Complete)
- Local model integration
- Privacy gate implementation
- Delegation protocol
- Provider management

### M11 (Upcoming)
- Advanced auto‑ASK features
- Multi‑modal support
- Edge deployment optimizations

## 📞 Support & Community

- **Issues**: GitHub Issues
- **Discussions**: GitHub Discussions
- **Slack/Discord**: Community channels
- **Documentation**: GitHub Wiki

## 📝 License

MIT License. See LICENSE file for details.

---

*Created by Byte96 for the Outfall project. This product represents a complete, privacy‑preserving AI routing solution with measurable training results and a working end‑to‑end pipeline.*

**Last Updated**: October 11, 2026