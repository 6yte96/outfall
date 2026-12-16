---
type: decision
status: accepted
created: 2026-12-16
description: The 0.3.1 measured cloud worker is Qwen4-35B-A3B-FP8 on one H100 80 GB with the vLLM Qwen4 image and a 262,144-token served context; llama.cpp remains the laptop engine.
tags:
- worker
- vllm
- qwen4
- h100
- hybrid
- release
- 0.3.1
generated:
  by: agent:architect
  at: 2026-12-16T00:00:00Z
---

# ADR-002 — The 0.3.1 measured worker: Qwen4-35B-A3B on vLLM

## Context

ADR-001 set the 0.3.0 worker target as `Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8`
on vLLM 0.35.0 with `qwen3_xml`. The 0.3.0 wheel shipped (PyPI + GitHub release)
and was later yanked; the repository was relicensed Apache-2.0 for the next
release, and the managed engine placement became **vLLM on servers / cloud GPU
boxes, llama.cpp on laptops / local machines** (`core/runners/engines.py`).

The measured-worker gate (full scorecard, 256k context proof, live hybrid E2E)
was still open. The founder directed the cloud demo to use
[`Qwen/Qwen4-35B-A3B`](https://huggingface.co/Qwen/Qwen4-35B-A3B) (Apache-2.0,
multimodal MoE, 35B total / 3B active, native 1,048,576-token context, native
tool calling, thinking controls). The first demo proved native tool calls,
delegation, guide and private mode on Modal H100, and a full evaluation followed
on the retained volumes.

## Decision

- **Measured cloud worker for 0.3.1:** `Qwen/Qwen4-35B-A3B-FP8`, revision
  `96ea0a8503cae69ab63ba4710bce595e50d2998e`, served as `qwen4-35b-a3b`.
- **Runner:** one H100 80 GB with the Qwen4 vLLM image
  `docker.io/vllm/vllm-openai@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286`
  (observed vLLM `0.1.dev26393+gf247de72b`, Rust frontend).
- **Serving recipe:** `--trust-remote-code`,
  `--served-model-name qwen4-35b-a3b`, `--max-model-len 262144`,
  `--kv-cache-dtype nvfp4`, `--attention-config.indexer_kv_dtype fp8`,
  `--enable-prefix-caching`, `--tensor-parallel-size 1`,
  `--disable-flashinfer-autotune`, `--enable-auto-tool-choice`,
  `--tool-call-parser qwen4`, `--reasoning-parser qwen4`, MTP speculative
  config; Modal Proxy Token auth (never `--unauthenticated`).
- **Outfall host contract:** unchanged — `local.provider: "openai"`, `baseUrl`,
  `apiKey` (Modal Proxy Token), `modelPath: "qwen4-35b-a3b"`, `nCtx: 262144`,
  `reasoningEffort: "none"` for fast worker turns.
- **Laptop engine:** unchanged — llama.cpp (`local.provider: "completions"`) for
  GGUF/local machines; Ollama remains `outfall init`'s zero-install host.
- **Forced-local prose contract:** `model: "local"` is a promise. A worker
  `DELEGATE` gets one local-only nudge, then a normal 200 completion with a
  `fallback` event; never a 500 and never a crossing (fixed after the first E2E
  found a 500 on this branch).
- **Pricing-free measurement:** no model/token prices are asserted; the
  scorecard is a quality/runtime measurement and the cookie-cutter "frontier
  savings" claim is not made.

## Alternatives considered

| Option                                    | Why not for 0.3.1                                                                                                                                                                                                                             |
| ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Qwen3-Coder-30B-A3B-FP8 (ADR-001 pin)** | Still the 0.3.0 target and a valid smaller cloud worker, but the measured 0.3.1 run and the retained Modal cache are Qwen4; Qwen3-Coder was not measured end to end in this window. Keep as a supported recipe, not the claimed 0.3.1 number. |
| **Qwen4-35B-A3B BF16**                    | Needs H200+ memory; the official H100 recipe is the FP8 checkpoint. Higher cost, no measured benefit.                                                                                                                                         |
| **Qwen4 on llama.cpp / laptop**           | 35B active-3B FP8 is not a laptop target; llama.cpp remains the laptop engine for smaller GGUF models.                                                                                                                                        |
| **2× H100 / tensor parallel 2**           | Adds cost and failure modes without a capability needed for the 262,144 served window measured here (native model window is larger, but 256k is the beta claim).                                                                              |
| **Retire the 0.3.0 Qwen3-Coder docs**     | The architecture decision record is history; ADR-001 stays for provenance, superseded only for the model/tool-parser pin.                                                                                                                     |
| **Keep `model: local` 500 on delegate**   | Violates the capability promise ("no delegation") and the runbook's acceptance; a client cannot distinguish a policy refusal from a server fault. The no-remote/private paths already returned normal completions.                            |
| **Hosted worker API**                     | Deletes the "host you control" boundary; the worker reads the private task.                                                                                                                                                                   |

## Reasons

1. **The quality bar is cleared, with the denominator visible.** Full scorecard
   (96 chat rows; 72 six-tools rows), baseline and `--required` arms identical:
   `six_tool_call%` **87.5** (n=32) against the ≥80 bar; `no_tool_needed%` 100
   (n=24); `tool_absent%` 100 (n=4); `structured_call%` 100 (n=44); `overall%`
   75.0 (n=96); `held_out_overall%` 100 (n=32). 7/8 seeds at 100 %; the one miss
   is `call-write-small-config` 0/4. Timing: 155.3 tok/s baseline.
2. **256k is proven, not asserted.** One live request with **258,793 prompt
   tokens** returned the needle code in 8.95 s; served `max_model_len` is
   262,144 with a 3.77M-token KV cache.
3. **The hybrid works on the real worker — after one found-and-fixed defect.**
   The initial 8-turn E2E passed turns 1–3 and 5–8 (local answer,
   worker-authored delegate with prepared+result ledger rows, guide `ask` rows,
   private 400 before SSE, no-remote completion, clean mid-turn worker-stop
   error) and found turn 4 returning 500 on `model: "local"`. The fix (one
   local-only nudge, then normal 200 completion + fallback) is covered by
   regression tests and was live-rechecked: non-stream, streaming and private
   requests all returned 200 with zero crossings, zero audit rows and zero
   remote calls. The crossing ledger CLI and API agree; the Pi plan/implement
   demo passes with both files and a real pytest pass. The full dossier delegate
   succeeds with SubQ `reasoningEffort: "minimal"` (HTTP 200 in 128.5 s,
   `**Worker's read**`).
4. **The trust boundary is unchanged and explicit.** The worker host is rented:
   only synthetic/approved data, Proxy Token auth, no public port, volumes
   contain public weights/caches only, stop and delete the token after the run,
   and the page says "a host you control", not "your laptop".

## Consequences

- **Docs and pins move to Qwen4** for the 0.3.1 measured path: scorecard files
  under `packaging/`, evidence handoff, runbook, status and release notes. The
  managed runner's generic vLLM launch still defaults to its existing flags; the
  Qwen4 recipe is documented as the pinned cloud/Modal configuration.
- **`outfall` 0.3.0 on PyPI is yanked** (confirmed `yanked: true`); 0.3.1 is the
  Apache-2.0 replacement release. Package metadata, `LICENSE`/`NOTICE`, and
  dashboard version are updated to 0.3.1; no second language or Node toolchain
  is added.
- **`model: "local"` behavior is pinned by regression tests** in
  `gateway_test.py` / `router_test.py`; a forced-local dead end is a normal
  completion, not an error event.
- **The demo tooling is now honest:** Markdown file headings label fences, JSON
  `files` replies are accepted, and the fallback verifier counts executed
  tests/asserts instead of passing an empty run;
  `python/tests/demo_tooling_test.py` covers both previous false greens.
- **Not claimed:** 1M-token native context (served 262,144), 24 GB Qwen4
  serving, a tuned adapter, MCP, multimodal input support (worker is text-only),
  multi-user/hosted operation, or any price/savings guarantee.
- **Future work remains 0.4.0+:** fine-tuned worker, portable context export,
  packaged Pi client, managed runner UI, MCP/agent-to-agent layer.
