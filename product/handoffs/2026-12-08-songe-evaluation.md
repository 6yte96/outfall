# Songe evaluation — the personalization layer we were going to build

**Date:** 2026-12-08. **For:** the lead. **Repo:**
<https://github.com/sous-labs/songe> · **License:** Apache-2.0 · **Language:**
Python. **Status:** evaluation; G0 and the phase-1 prototype are stalled until
the integration decision.

> **Superseded 2026-12-17:** the founder chose Outfall's **own learning wheel +
> general Knowledge Box**, with no Songe dependency (Songe is dev/coding-limited
> and a competitor). See
> [ADR-003](../../docs/team/architecture/ADR-003-learning-wheel-knowledge-box.md).
> The integration options below are not adopted; this page is retained as
> evaluation evidence.

## The one line

**Songe is a local continual-learning proxy: it records the agent’s work, learns
lessons from hindsight, trains a LoRA adapter on idle compute, checks it on the
user’s own moments, and uses it only if it is better.** It is the flywheel
Outfall’s architecture-gap memo said was missing — already built, Apache-2.0,
Python, local, and wired to **pi and opencode**.

## What it is

- **Position:** `agent (opencode / pi / any OpenAI-compatible client) → Songe
  (127.0.0.1:7613/v1) → local model server → model`. An OpenAI-compatible
  pass-through proxy; it records each exchange to SQLite; it maps the model name
  to the current learned version; a version swap/rollback is one atomic pointer.
- **Learning:** reads corrections, stated rules, retries and tool errors; writes
  lessons; a **Quick Dream** adds notes/preferences to the system prompt; a
  **Deep Dream** trains a LoRA adapter on practice scenes written from the
  lessons (real conversations are never trained on by default). On-policy
  self-distillation; the original model is the teacher and the judge.
- **Check:** at moments from the user’s own conversations, the version in use
  and the candidate answer; the original weights judge each answer against the
  user’s feedback; the candidate is used only if it wins more than it loses,
  does not drift (KL ≤ 0.05), stays healthy (tool-call validity, empty answers,
  looping), and is tested at full and half strength. One-step rollback.
- **Privacy:** no account, no telemetry, no cloud by default; secrets in a
  conversation are never learned; `songe forget`, `X-Songe-Learn: off`,
  `#nolearn`; real conversations are not trained on; the experience log is the
  asset, weights are a cache.
- **Optional Frontier distillation:** a nightly Dream can ask a frontier model
  (any OpenAI-compatible API, or Claude Code/Codex login) for reference answers
  and judgements; off by default; secrets redacted; nightly budget; it never
  runs tools.
- **Model servers:** LM Studio, vLLM, Ollama, llama.cpp, mlx-lm; tested LM Studio
  macOS and vLLM Linux; training on Apple Silicon (MLX), NVIDIA and AMD
  (PyTorch); no GPU = proxy/record only.
- **Agents:** opencode and pi set up automatically; any OpenAI-compatible client.
- **Hardware:** 32 GB GPU for Qwen3.8-Flash-Next; 96 GB for Qwen3.8-27B FP8;
  measured runs on RTX 5090/RTX PRO 6000/L40S/H200; idle-compute scheduling with
  a memory guard and battery/power checks.
- **Maturity:** created 2026-11-20; ~602 stars (1,265 on the search snapshot),
  18 open issues, 5 tags, no releases; alpha, active.

## Why it matters to Outfall

1. **It solves the gap we called missing.** Outfall’s architecture gaps:
   P5 lessons store “not started,” the flywheel is a story, the fine-tune is a
   static synthetic dataset. Songe has the lessons store, the training loop, the
   check, the rollback and the adapter serving — local, Apache-2.0, Python.
2. **It supports the same harnesses and runners.** pi and opencode are its
   agents; vLLM/llama.cpp/mlx-lm/LM Studio/Ollama are its servers. It is already
   in the exact integration surface Outfall chose.
3. **Its roadmap is our hybrid.** “Local models that work alongside frontier
   models. A frontier agent such as Claude directs, and your local model does
   more of the work, learning from that collaboration until it can take on more
   by itself.” That is Outfall’s guide/subagent thesis, with a learning engine
   attached. Songe is either a component or a direct competitor — not a neutral
   tool.
4. **Its privacy defaults are stronger than ours in one dimension.** No account,
   no telemetry, no cloud, real conversations not trained on, secrets never
   learned. Outfall’s boundary is stronger for the frontier crossing; Songe’s is
   stronger for the local learning loop.
5. **It validates the market.** A local, private, continual-learning proxy with
   pi/opencode support, 600+ stars in three weeks, is demand evidence for the
   exact “personalized local worker” story.

## The overlap

| Layer | Songe | Outfall |
|---|---|---|
| Agent front door | proxy at 7613 | base URL at 8787; universal OpenAI/Anthropic port |
| Local worker | yes (via model server) | yes (via runner) |
| Lessons/memory | **yes** (notes, lessons, versions) | memory v0 planned; not built |
| Training | **yes** (LoRA, on-policy, idle) | not built; phase 2/3 |
| Check/eval | **yes** (own moments, drift, health, rollback) | tests/receipt; no worker eval |
| Frontier hybrid | **no** (only optional distillation) | **yes** (consult/delegate, gate, ledger) |
| Per-crossing control | no (local only) | **yes** (approve/deny, receipt) |
| Universal base URL | no (proxy for local model) | **yes** |
| Agent runtime/harness | no (behind the agent) | **yes** (Pi reference) |
| Ownership/export | local data; learned versions; undo | planned export; local-first |
| License/language | Apache-2.0, Python | Python core; MIT repo? (product) |

**The asymmetry:** Songe owns the **learning loop**; Outfall owns the **boundary
and the hybrid**. They are complementary today. Songe’s roadmap points at the
hybrid, so the complement is not guaranteed.

## The integration options

### 1. Outfall front door, Songe behind it — recommended

```
Pi / opencode / any harness
  → Outfall base URL (boundary, hybrid, gate, ledger)
      → Songe proxy (learning, lessons, adapter)
          → vLLM / mistral.rs / llama.cpp / MLX
  → frontier provider (only a brief, gated)
```

- Outfall remains the one base URL and the control plane.
- The `local` model in Outfall points at Songe; Songe points at the local model
  server; Songe records and learns the worker’s turns.
- The frontier capability stays Outfall’s; Songe’s optional distillation can use
  Outfall as its OpenAI-compatible provider, so the gate/ledger covers it.
- The user gets the flywheel without Outfall building a training engine.
- The conflict: `songe init` writes provider entries into pi/opencode; the
  Outfall launcher writes its own. The integration must choose one front door
  (Outfall) and configure Songe as the upstream, not as the agent provider.

### 2. Songe front door, Outfall behind it — not preferred

The agent points at Songe; Songe points at Outfall; Outfall points at the model.
Songe learns; Outfall gates. But Outfall loses the front-door/base-URL
distribution and the “one base URL” story. Keep Outfall first.

### 3. Embed Songe as a component — deepest

Songe is Python/Apache-2.0; its lessons/training/check modules could be imported
into the Outfall runtime. The user installs one product. But Songe is a service
with a proxy, SQLite, model-server integrations; embedding is a fork/integration,
not a small dependency. Evaluate after the chain works.

### 4. Partner with Sous Labs — parallel

Co-market/integrate: Outfall is the frontier boundary and the agent front door;
Songe is the local learning engine. Outfall can be the OpenAI-compatible
provider for Songe’s frontier distillation. The two install together; the user
keeps both. This is the lowest-risk path to the flywheel.

### 5. Compete — not recommended

Build our own lessons/training/check engine. Songe is ahead, Apache-2.0, Python,
and already supports pi/opencode. Competing would duplicate the layer and delay
the boundary/hybrid, which is Outfall’s actual differentiator.

## What to grab from Songe

1. **The learning method:** hindsight as the signal; on-policy self-distillation;
   the original model as teacher and judge; practice scenes, not real
   conversations.
2. **The check:** own moments, win/loss/tie, drift limit, tool-call validity,
   empty answers, looping, held-out practice, bootstrap; use only if better;
   one-step rollback. This is the worker release gate.
3. **The Quick Dream / Deep Dream ladder:** notes/preferences first, weights
   second. It matches Outfall’s memory-first personalization.
4. **The lessons/versions UX:** choose what it learns; edit/turn off lessons;
   import lessons across models; show why a version was adopted/refused.
5. **The privacy defaults:** real conversations not trained on; secrets never
   learned; no account/telemetry/cloud; `forget`, `nolearn`.
6. **The adapter serving matrix:** vLLM/llama.cpp/mlx-lm adapters; merged copies
   for LM Studio/Ollama. It solves the runner/adaptor integration Outfall has not
   built.
7. **The idle-compute scheduler:** memory guard, battery/power, stop when the
   user returns; no tool execution at night.
8. **The “experience log is the asset; weights are a cache”** principle: the
   user can rebuild from the log; the model is swappable.
9. **The “one install, one init, then silence”** UX: no ratings, no persona, no
   notifications.
10. **The “behind the agents, no chat UI”** positioning: it validates Outfall’s
    harness-first distribution.

## What not to grab

- The **proxy as the front door**; Outfall must be the one base URL.
- The **local-only training assumption**; Outfall also supports hosted training
  (Logits/partner) for heavy customization.
- The **small-model-only** framing; Outfall targets a 30B/256k worker.
- The **“no frontier routing”** scope; Outfall’s hybrid is the differentiator.
- The **alpha maturity**; pin/version and test; 18 issues, no releases.
- The **Ollama adapter limitation** and the merged-copy path; fine for Songe,
  not the target runner.

## The competitive threat

**High.** Songe is at the same proxy layer, supports pi/opencode, has the
personalization flywheel, and its roadmap explicitly says local models will work
alongside frontier models and learn from that collaboration. If Songe adds
frontier routing, a gate and a receipt, it is Outfall with a better learning
engine. Outfall’s moat is the boundary, the hybrid, the universal base URL and
the receipt — not the training loop. The longer we spend building our own
learning engine, the more Songe’s roadmap catches up.

**The counter:** Outfall is the front door and the control plane; Songe is the
learning engine behind it. The product’s promise is the boundary and the
receipt; Songe’s is the learned model. The two can be one stack — or two
competitors. Decide now.

## Recommendation

1. **Stall G0 and the prototype** until the Songe decision is made. Do not build
   a lessons/training engine in parallel.
2. **Test the chain:** Pi → Outfall (`local` model) → Songe → vLLM/mistral.rs;
   confirm the worker turns are recorded and a Quick Dream/Deep Dream works
   under Outfall; confirm the frontier capability still crosses only a brief.
3. **Talk to Sous Labs:** integration/partnership; Outfall as the front door and
   the frontier boundary; Songe as the learning engine; Outfall as the provider
   for Songe’s optional distillation.
4. **Revise phase 1/2:** phase 1 remains the hybrid/boundary; the personalization
   phase becomes “Songe integration” (Quick Dream in phase 1/2, Deep Dream when
   the adapter check is proven), not a from-scratch training pipeline.
5. **Keep the two-runner decision:** Songe’s adapter serving already supports
   vLLM/llama.cpp/mlx-lm; mistral.rs LoRA support needs a test; the runner choice
   does not change.
6. **Position:** Outfall = the owned agent/boundary; Songe = the local learning
   engine. If partnership fails, the fallback is a thin integration/fork, not a
   competing training stack.

## Open questions

- Does Songe’s proxy chain cleanly behind Outfall’s base URL, or does the
  `songe init` provider entry conflict?
- Can Songe train/serve a LoRA for the 30B coder and mistral.rs? vLLM/llama.cpp
  are tested; mistral.rs is not.
- Does Outfall’s gate/ledger see the frontier distillation if Songe points at
  Outfall as its provider? Is the receipt linked to the training export?
- What does the training data record look like when Songe’s local lessons feed
  a hosted trainer (Logits) — the B1 boundary?
- Is Songe’s check trustworthy enough to be Outfall’s worker release gate, or
  does it need an independent eval?
- Partnership terms: Apache-2.0 integration, co-marketing, data handling,
  support.
- Does the user want local idle training (Songe) or hosted training (Logits) as
  the default? The plan should support both.

## Sources

- Repo: <https://github.com/sous-labs/songe> (Apache-2.0, Python, created
  2026-11-20, 18 open issues, 5 tags, no releases).
- `README.md`, `DESIGN.md`, `ROADMAP.md`, `docs/CHECK.md`, `docs/HARDWARE.md`,
  `docs/FAQ.md`.
- Outfall: `product/plans/2026-12-06-phase-1-blueprint.md`,
  `product/architecture-gaps-2026-12-06.md` (B1, P5), `docs/STATUS.md`.
