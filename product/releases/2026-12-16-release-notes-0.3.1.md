# Outfall 0.3.1 — Apache-2.0, measured Qwen4 worker, honest demo tooling

**Release date:** 2026-12-16. **License:** Apache-2.0 (the 0.3.0 release was
MIT and is yanked on PyPI). **Package:** `outfall 0.3.1`.

The hybrid beta now has a measured cloud worker and a license that matches the
open engine. One base URL still serves OpenAI Chat, OpenAI Responses and
Anthropic Messages; the harness owns the loop and tools, the local worker
authors everything that crosses, and the deterministic gate plus prepared
crossing ledger sit in front of every frontier call.

## What is measured

- **Worker:** `Qwen/Qwen4-35B-A3B-FP8`, revision `96ea0a85…`, served as
  `qwen4-35b-a3b` on **one H100 80 GB** with the vLLM Qwen4 image
  (`sha256:63a160…`, observed vLLM `0.1.dev26393+gf247de72b`), `qwen4` tool and
  reasoning parsers, `nvfp4` KV cache, served context **262,144** tokens.
- **Scorecard** (full 96-row chat set, 72 six-tools rows; baseline and
  `--required` arms identical):
  - `six_tool_call%` **87.5** (n=32) — clears the ≥ 80 bar; 7/8 seeds at 100 %.
  - `structured_call%` 100 (n=44), `no_tool_needed%` 100 (n=24),
    `tool_absent%` 100 (n=4), `exact_call%` 63.6 (n=44), `overall%` 75.0
    (n=96), `held_out_overall%` 100 (n=32).
  - Baseline timing 155.3 tok/s; `--required` 151.9 tok/s.
- **256k proof:** 258,793 prompt tokens → needle `ORANGE-7-DELTA-9421` returned
  in 8.95 s, no OOM.
- **Hybrid E2E:** local answer; worker-authored delegate with prepared + result
  ledger rows; guide teacher path; private request refused with 400 before SSE
  and no ledger row; `model: "local"` prose dead end returns a normal 200
  completion with no crossing (never a 500); no-provider local completion;
  mid-turn worker stop returns a clean error without crashing the gateway.
  Crossings CLI and `/api/crossings` agree; the ledger holds worker-authored
  sanitized briefs and ask envelopes only. The Pi plan/implement demo writes
  both files and runs a real `1 passed` pytest; the dossier delegate returns 200
  with `**Worker's read**`. The initial run found the forced-local prose 500;
  after the fix it was live-rechecked on the same Qwen4 H100 worker with the
  installed 0.3.1 wheel — non-stream, streaming and private requests all
  returned HTTP 200 with zero crossings and zero remote calls.

## What changed

- **Apache-2.0 engine** with `LICENSE`/`NOTICE` in the wheel and sdist; metadata
  updated to `Apache-2.0`. Version `0.3.1` (package, lock, dashboard).
- **Engine placement:** vLLM is the managed server / cloud GPU engine (rank 1,
  `local.provider: "openai"`); llama.cpp is the managed laptop / local engine
  (rank 2, `local.provider: "completions"`). Ollama stays `outfall init`'s
  zero-install compatibility host. Worker probes send `local.apiKey` for
  authenticated vLLM/Modal hosts.
- **`model: "local"` is a promise:** a forced-local prose turn that emits
  `DELEGATE` gets one local-only nudge, then a normal 200 fallback completion
  with a `fallback` event; it never calls a provider or writes a crossing.
- **Demo tooling fixed:** `pi_demo.sh` / `agent_loop.py` extract plain Markdown
  file headings and JSON `files` plans reliably, and the verifier only reports
  PASS after a real test function or top-level assert executed (no more false
  green when pytest collects zero tests).
- **Tests:** 1,131 hermetic tests pass; ruff and mypy `--strict` clean.

## Install

**Distribution status (2026-12-17):** the public GitHub release `v0.3.1`
carries the verified wheel and sdist (built by the tag workflow; hashes below).
PyPI upload is pending a founder-side trusted-publisher fix; `0.3.0` remains
yanked and must not be installed. The repository is public (default branch
`release/0.3.0`).

```bash
# from this public GitHub release
pip install https://github.com/6yte96/outfall/releases/download/v0.3.1/outfall-0.3.1-py3-none-any.whl

# once 0.3.1 is published to PyPI
pip install outfall==0.3.1     # or: uv tool install outfall==0.3.1
outfall --help
```

Release artifacts:

- `outfall-0.3.1-py3-none-any.whl` — sha256
  `87c1d35bb299c6f4b0d49b56e1fc0cbc067e302a70377b6065ad5c46011530c6`
- `outfall-0.3.1.tar.gz` — sha256
  `ff6d0aa6739e3ca7d7ed017691667d5648402f89e84ef7f8166b36965791710c`

Weights and runtime binaries are fetched separately; they are never shipped in
the wheel.

## Limits and trust boundary

- The measured worker is a **rented / controlled GPU host**, not a laptop. Use
  the runbook's Modal Proxy Token path; never expose an unauthenticated worker
  port, never put real customer data on the host, and delete the token/volumes
  when done. The page says "a host you control", not "your laptop".
- 262,144 tokens is the served window on an 80 GB H100/H200-class card. There
  is no 24 GB Qwen4 claim; use llama.cpp with a smaller GGUF on a laptop.
- Guide is user/harness-invoked. Single operator, one process; no multi-user,
  SSO, hosted service, MCP, or vision input.
- The fine-tuned worker adapter is not shipped; the quality claim above is the
  stock Qwen4 model with its runtime named.
- The demo's kept-fraction figure is a character ratio from a run, not a
  savings or price guarantee.

## Evidence

- Scorecard: `packaging/SCORECARD-2026-12-16-qwen4-35b-a3b-vllm-h100.md`
  (`+ -required`, JSON pairs beside them).
- Evaluation evidence: `product/handoffs/2026-12-16-qwen4-modal-evaluation-evidence.md`.
- Runbook: `docs/team/operations/runbooks/worker-host.md`; decision:
  `docs/team/architecture/ADR-002-qwen4-worker.md`; QA verdict:
  `docs/team/test-report.md`.
