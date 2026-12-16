---
type: decision
status: superseded
created: 2026-12-08
description: The 0.3.0 worker is Qwen3-Coder-30B-A3B-FP8 on vLLM, 256k on 80 GB, 32k on 24 GB; the worker host becomes a trust boundary.
tags:
- worker
- vllm
- qwen
- hybrid
- release
- 0.3.0
generated:
  by: agent:architect
  at: 2026-12-08T00:00:00Z
---

# ADR-001 — The 0.3.0 worker: Qwen3-Coder-30B-A3B on vLLM

> **Superseded for the 0.3.1 model/tool-parser pin by [ADR-002 — Qwen4-35B-A3B
> on vLLM](ADR-002-qwen4-worker.md).** This record stays as the 0.3.0 decision
> and the trust-boundary rationale.

## Context

0.3.0 is the Hybrid Beta: a local worker answers first with tools, and the
frontier is reached only by `delegate` (a worker-written brief) or `guide` (a
requested procedure), through the deterministic gate and the prepared crossing
ledger. The demo worker — phi4-mini 3.8B Q4 on CPU, llama.cpp — proved the
boundary but scored 37.5 % on the six-tool fixture at 2 tok/s. It is not the
product. The lead's direction: run a proper worker, target a 20–40× step change,
and hold the 80 % tool-choice bar.

## Decision

- **Model:** `Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8`, revision
  `dcaee4d4dfc5ee71ad501f01f530e5652438fde0` (31.2 GB weights).
- **Runner:** vLLM 0.35.0 (`vllm/vllm-openai:v0.35.0`), OpenAI-compatible,
  native tool calls with `--tool-call-parser qwen3_xml`.
- **Context:** 262,144 native; 256k on one 80 GB card, 32k on 24 GB at 4-bit.
  512k is YaRN and a server option, not a laptop promise.
- **Outfall side:** no product code. `local.provider: "openai"`, `baseUrl`,
  `apiKey`, `modelPath` = the served model name, `nCtx` = the real window.
- **Reference client:** Pi via `outfall connect pi`; opencode is the second
  harness. The managed runner UI stays 0.4.0.

## Why

1. **The active-parameter ratio is the speed.** 30.5B total, 3.3B active, 8 of
   128 experts. It is a 30B model with the decode cost of a 3B model, which is
   how a 50–100× speed jump over a CPU 3.8B is credible.
2. **The context is native.** 262,144 is the trained window, not a rope
   extension. The Phi long-rope cliff that broke the demo (`nCtx` 4096 vs 8192)
   is not in play.
3. **The tool format is a first-class parser.** `qwen3_xml` is vLLM's parser for
   Qwen3-Coder; `hermes` is the Qwen3 non-Coder parser. The wrong parser looks
   like a model failure and is not one.
4. **The worker host already exists.** `local.provider: "openai"` relays native
   tool calls through any OpenAI-compatible endpoint. The beta needs a config,
   not a new runner integration.

## Rejected options

| Option                      | Why not for 0.3.0                                                                                                                               |
| --------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| **phi4-mini 3.8B (demo)**   | 37.5 % tool choice at 2 tok/s; it proved the boundary, not the product.                                                                         |
| **llama.cpp CPU**           | The rope cliff, the 2 tok/s decode and the fabricated-tool-result failure mode. Rejected after the demo; no return path.                        |
| **mistral.rs**              | The portable runner for 0.4.0, but 30B/256k prefill is unproven against vLLM and 449 open issues is a release risk. Not the measured path now.  |
| **Qwen3.8-27B dense**       | The macOS/MLX path; dense 27B decode is slower than the 3.3B-active MoE and the beta's Linux target is throughput. Keep it for the Mac profile. |
| **2×24 GB tensor parallel** | More failure modes, PCIe traffic and KV duplication for no capability the single 80 GB card lacks.                                              |
| **Hosted worker API**       | The worker is the private side of the boundary; putting it in a vendor cloud deletes the claim.                                                 |
| **14B / T4**                | Cannot claim 30B or 256k; a demo downgrade, not the beta.                                                                                       |
| **SGLang / TGI**            | Viable, but vLLM has the `qwen3_xml` parser, the tool-call path and the team's target stack. One runner, measured.                              |

## Consequences

- **The quality claim moves.** The 37.5 % demo number stays published as the
  baseline; the beta's number is the proper-worker scorecard (30-row six-tool
  fixture, 18 unique seeds, ≥ 80 %, other rates unregressed).
- **The speed claim is measured, not asserted.** Same prompt, both runtimes,
  median of three; the 20–40× target is a floor, not a headline.
- **The worker host is a trust boundary.** If the 80 GB card is rented, the
  worker's context is on a host the operator does not physically own. The gate
  protects the frontier crossing; it does not protect the worker host. The
  release page says "a host you control", not "your laptop".
- **256k is a hardware claim.** One 80 GB card (H100/A100) or 128k on A100 with
  FP16 weights; 24 GB gets 16–32k depending on quantization and KV dtype.
- **Two pins, not a range.** vLLM 0.35.0 and the model revision above; record
  the image digest and the revision in the scorecard (R29).
- **No new component.** The managed runner UI, the Pi package and Songe remain
  0.4.0. The beta ships a recipe and a measurement.

## Status

Accepted 2026-12-08. The lead approved the proper worker; the stack gate is
already approved. The bring-up and the scorecard are the release conditions, not
this decision.
