# Model, OS, runner — the target stack (revised)

**Date:** 2026-12-07. **For:** the lead and the Solution Architect. **Scope:**
the worker model, OS and inference runner for the 256k–512k hybrid. **Revision:**
llama.cpp is rejected after the demo failure; mistral.rs replaces it as the
portable/package runner. The target server runner stays vLLM.

## The decision in one line

**Target server: Linux + NVIDIA CUDA + vLLM + Qwen3-Coder-30B-A3B (256k).**
**Package/portable runner: mistral.rs (Rust, MIT).** **Laptop/secondary: macOS with
BYO MLX/Ollama + Qwen3.8-27B (256k on 64 GB).** Windows out of phase 1. The base URL
stays runner-agnostic.

## Why the model

**Qwen3-Coder-30B-A3B (or the current Coder successor).** 30B total / 3B active
MoE; 256k native, 1M with YaRN; trained for agentic coding and tool calling;
Apache-2.0 (verify the current card). It directly targets the 37.5 % tool problem:
that is a 4B result. A 30B coder is a much better tool chooser and brief author;
the fine-tune becomes optional.

**General/laptop:** Qwen3.8-27B — 256k, tool calling, 6-bit MLX on 64 GB.
**Max quality:** GLM-5 / DeepSeek V4 on multi-GPU; not the first target.

## Why mistral.rs for the package

**Freedom + performance + packaging, not “already wired.”**

- **Lightweight:** a Rust engine with an installer and prebuilt binaries; no
  Python/torch/CUDA stack in the wheel. macOS/Linux/Windows installers; Docker;
  Python/Rust SDKs.
- **Flexible:** CUDA, Metal, CPU, multi-GPU/distributed; GGUF, safetensors,
  GPTQ, AWQ, HQQ, FP8, ISQ; LoRA/X-LoRA; multiple models; OpenAI-compatible
  `/v1` **and Anthropic-compatible `/v1/messages`**; tool calling with grammar/
  strict schema; MCP; Skills; file inputs; web UI; Prometheus.
- **Fast:** continuous batching, paged attention, prefix caching; faster than
  llama.cpp in its own published benchmarks, and close to vLLM on decode for
  small/MoE models. It does **not** match vLLM’s large-model 30B prefill; that is
  the target-server job.
- **MIT**, ~7.9k stars, active (Dec 2026), 789 forks. Not a toy.
- **The agentic loop is optional.** Disable mistral.rs’s server-side shell/
  Python/tool execution; the Outfall harness owns tools. The runner serves model
  inference and tool calls, not execution.
- **Why not llama.cpp:** the demo failure is enough. It is single-user-oriented,
  weaker at long-context agentic serving, and its templates/tool behavior cost us
  time. Do not keep it as the default.

## Why vLLM for the target server

- 30B/256k prefill, paged attention, prefix caching, OpenAI-compatible, tool
  parsers; Linux/NVIDIA; Apache-2.0.
- It is heavy and not packable: Python/torch/CUDA, GBs. It lives in a container/
  compose, not the wheel.
- **SGLang** is the alternative if the agentic/prefix-caching bake-off wins.
- If mistral.rs wins the 30B/256k bake-off, it can become the single runner; until
  then, vLLM is the performance target.

## The runner matrix

| Tier | Runner | Managed? | Role |
|---|---|---|---|
| **Portable/package** | **mistral.rs** | **yes** — installer/binary; model separate | laptop/workstation/edge; GGUF/safetensors; CUDA/Metal/CPU; OpenAI+Anthropic |
| **Target server** | **vLLM** | **yes** — container/compose, not in the wheel | 30B/256k max prefill/throughput; Linux/NVIDIA |
| **Compatible BYO** | any OpenAI-compatible endpoint: SGLang, Ollama, MLX, LM Studio | **no** — accepted, not managed | user's choice; no runner-specific code |
| **Rejected** | llama.cpp | no | demo failure |

**Two managed runners, not five.** The product tests and maintains exactly two:
mistral.rs for the portable/package tier and vLLM for the target server. Everything
else is reachable through the same OpenAI-compatible base URL but is not a
first-class integration. SGLang is a **replacement candidate** for the vLLM slot,
not a third runner. If mistral.rs wins the 30B/256k bake-off, the product can
collapse to one.

## How “packed” works

1. `outfall init` detects any OpenAI-compatible endpoint. It only **manages**
   two: mistral.rs (portable) and vLLM (target server). Ollama, MLX, SGLang and
   LM Studio are accepted as bring-your-own; they are not installed or tested as
   first-class.
2. If no endpoint exists, it offers the **mistral.rs** installer/binary:
   install/pin the binary, write the config, and download or point at a model
   (GGUF or safetensors).
3. The target server uses a vLLM container/compose; the package does not bundle
   vLLM.
4. The wheel never carries the runner binary or weights. An offline/self-contained
   install is a separate platform-specific `outfall-runner` bundle.
5. The runner's server-side agentic execution stays off; the Outfall harness
   executes tools and enforces the boundary.
6. The BYO endpoints are a compatibility path, not a support matrix: one base
   URL, no runner-specific product code.

## Host reality

| Tier | Host | Model | Context |
|---|---|---|---|
| **Primary** | 1× 96 GB GPU (RTX Pro 6000/H100 80 GB) or 2× 48 GB; Linux | Qwen3-Coder-30B-A3B | 256k via vLLM; 512k optional server |
| **Portable/workstation** | 128 GB Strix Halo; 96 GB GPU; Linux | Qwen3-Coder-30B-A3B | 256k via mistral.rs (bake-off) |
| **Mac** | 64 GB+ Apple Silicon | Qwen3.8-27B 6-bit / Qwen3-Coder-30B | 256k via MLX/mistral.rs |
| **Laptop** | 16–32 GB | Qwen3.5-4B/8B or smaller 256k | 256k nominal; quality lower |
| **Server max** | multi-GPU / 256 GB+ | GLM-5 / DeepSeek V4 | 256k–512k |

**512k is a capability, not the default.** Conventional attention needs hundreds
of GB of KV cache; hybrid/linear-attention models can do it on less. Use a
hybrid-attention model or a multi-GPU host; do not promise 512k on a laptop.

## Bottlenecks to watch

- **mistral.rs at 30B/256k** is not yet proven at vLLM’s prefill throughput; the
  bake-off decides whether it is the portable tier or the single runner.
- **449 open issues** and a younger project than vLLM; pin a release and test.
- **vLLM** is heavy/CUDA-centric; not packable; the target server, not the
  laptop.
- **Ollama** caps 256k by VRAM (48 GB+) and lacks `tool_choice`; not the target.
- **MLX** is macOS-only. Ollama/MLX/SGLang are BYO endpoints, not managed integrations.
- **llama.cpp** is out of the default path; keep it only as a legacy/custom
  option if a user asks.

## What this changes

1. **The package runner is mistral.rs**, not llama.cpp. The wheel stays pure
   Python; the runner is optional.
2. **The target server runner is vLLM**; SGLang is the replacement candidate, not a third managed runner.
3. **The install is two-part for the server** (runner container + Outfall); the
   portable path uses the mistral.rs installer.
4. **The runner's server-side agentic execution is disabled**; Outfall owns the
   tools and the boundary.
5. **Training/export later:** LoRA merge → safetensors for vLLM and GGUF for
   mistral.rs; phase 2.
6. **The phase-1 proof uses the target-class worker** on vLLM, or mistral.rs if
   it wins; the 4B phi4-mini is only the baseline.

## The bake-off that settles it

| Arm | Model | Runner |
|---|---|---|
| A | Qwen3-Coder-30B-A3B | vLLM (target) |
| B | Qwen3-Coder-30B-A3B | mistral.rs (portable) |
| C | Qwen3-Coder-30B-A3B | SGLang (agentic) |
| D | Qwen3.8-27B | mistral.rs / MLX (laptop) |
| E | GLM-5 / DeepSeek V4 (if hardware) | vLLM |

Measure tool choice, brief authorship, apply quality, tokens, 256k stability,
prefill/decode latency and memory. The winner becomes the target; mistral.rs must
prove it can hold the 30B/256k workload to be the single runner.

## Open questions

- mistral.rs 30B/256k prefill and tool-parser reliability; the exact release.
- vLLM vs SGLang on the agentic workload.
- 512k: product promise or optional server capability? Recommendation:
  capability, not a default.
- The portable installer: mistral.rs binary vs a platform `outfall-runner`
  bundle.
- The model revision/license and the vLLM/mistral.rs tool-call parser.
- Training export: safetensors + GGUF; phase 2.

## Sources

- mistral.rs: MIT, Rust, 7.9k stars, active; paged attention/prefix caching,
  CUDA/Metal/CPU, OpenAI+Anthropic, tool calling, GGUF/safetensors, installer.
- vLLM: Apache-2.0; long-context paged attention/prefix caching; Linux/NVIDIA;
  OpenAI/tool parsers.
- SGLang: Apache-2.0; RadixAttention/prefix caching; agentic serving.
- Ollama: MIT; 256k at 48 GB+; no `tool_choice`.
- MLX: MIT; Apple Silicon; 256k on 64 GB.
- Freehand/llama.cpp: rejected as the package runner; Freehand is the external
  harness, llama.cpp is the failed demo path.
