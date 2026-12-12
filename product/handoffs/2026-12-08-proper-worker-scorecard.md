# The proper worker — 0.3.0 scorecard and five-day plan

**Date:** 2026-12-08. **Owner:** Architect. **Decision:** 0.3.0 runs a real
worker, not the demo model. The phi4-mini Q4 / CPU number was a proof of the
boundary, not a product. The beta is measured on Qwen3-Coder-30B-A3B served by
vLLM on a GPU host.

## What "20–40×" means — and what it does not

20–40× is a **speed and scale** multiplier, not an intelligence multiplier. The
honest table, measured on the same prompts before and after:

| Axis | Baseline: phi4-mini 3.8B Q4, CPU, 4k | Proper worker: Qwen3-Coder-30B-A3B, vLLM, GPU | Multiple |
|---|---|---|---|
| decode tok/s | **2** (measured; WORKER-CONTRACT) | 100–200 single stream | **50–100×** |
| time to first token | tens of seconds | sub-second | **20–100×** |
| context | 4,096 | 32,768 on 24 GB; 262,144 on 80 GB | **8× / 64×** |
| six-tool choice | 37.5 % | bar **≥ 80 %** | **2.1×** |
| agentic task success | not measured | a 10-task suite, new number | new |

The 20–40× number is the **floor**, not the ceiling: the measured baseline is
2 tok/s, so a 100 tok/s worker is 50×. Do not publish the multiple until the
same prompt has been timed on both runtimes.

A 20–40× jump in *tool-choice accuracy* in five days is not credible; that is a
training campaign, and it would move the date. The speed and context multiples
are credible because they come from the model, the runner and the GPU, not from
a fine-tune. The quality gate is the existing 80 % bar.

## The baseline (day 0, before anything changes)

Run on the current host and record, not assume:

- `six_tool_call%`, `structured_call%`, `exact_call%`, `no_tool_needed%`,
  `tool_absent%` on the 30-row six-tool fixture;
- decode tok/s and TTFT on a fixed prompt (the R29 rule: name the runtime —
  build, host, model file, nCtx, grammar arm);
- the context that actually fits without the rope cliff.

The evaluator is `python/tools/rewrite_dataset/evaluate.py`; the fixture is the
`six-tools` rows in `python/tools/data/worker_identity.jsonl`. The number is
37.5 until this run re-measures it (R31).

## The host

| Option | Fits | Use |
|---|---|---|
| 1× H100 80 GB (or A100 80 GB) | 30B-A3B FP8, native 256k, FP8 KV | **target** |
| 1× L40S / A10 / 4090 24 GB | 30B-A3B 4-bit, 32k | fallback |
| 2× 48 GB, tensor parallel | 30B-A3B FP8, 128k | alternative |

256k is a **server capability**, not a laptop promise. The laptop path stays
32k. Windows is out.

## Serve it

```bash
# vLLM, OpenAI-compatible, native tool calls.
# Qwen3-Coder uses the qwen3_xml parser, NOT hermes (that is Qwen3 non-Coder).
vllm serve Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8 \
  --host 0.0.0.0 --port 8000 \
  --enable-auto-tool-choice --tool-call-parser qwen3_xml \
  --max-model-len 262144 --kv-cache-dtype fp8   # 80 GB card
```

On 24 GB: the same model at 4-bit (`AWQ`/`GPTQ`), `--max-model-len 32768`.
The model is **30.5B total / 3.3B active, 48 layers, 4 KV heads, native
262,144 context**; FP8 weights are ~30 GB and the 256k FP8 KV is ~13 GB, so one
80 GB card fits it without heroics. 512k is YaRN, and it is a server option,
not a laptop promise.

Outfall config — no product code change; this is the existing worker host:

```json
"local": {
  "provider": "openai",
  "baseUrl": "http://<host>:8000/v1",
  "modelId": "Qwen/Qwen3-Coder-30B-A3B-Instruct",
  "nCtx": 32768
}
```

The same server works for `mistral.rs` if it exposes the OpenAI surface; vLLM
is the measured path for the beta. The managed runner UI (download, launch,
dashboard control) remains 0.4.0.

## The benchmark adapter (small, measurement only)

`evaluate.py` supports `completions`, `ollama`, `ollama-raw`. Add one
`openai` provider that posts `messages` + `tools` to
`/v1/chat/completions` and reads `tool_calls` or content, so the same 30 rows
score a vLLM worker natively. Roughly 30 lines in `tools/`, no product code, no
new runtime dependency (`httpx` is already used).

Three arms, same rows:

1. **Baseline** — phi4-mini on the current host.
2. **Proper** — Qwen3-Coder-30B-A3B, vLLM native tool calls.
3. **Constrained** — the same, with `tool_choice: required` /
   `parallel_tool_calls: false` and, where vLLM supports it, guided JSON. The
   grammar is a lever, not a claim: only the two-arm delta counts (R30).

## Run it

One command, three views, a required runtime line:

```bash
cd python
uv run python tools/score_worker.py \
  --base-url http://127.0.0.1:8000/v1 --model qwen3-coder-30b \
  --gpu H100 --vllm 0.35.0 --revision dcaee4d4 --max-model-len 262144 \
  --kv-dtype fp8 --parser qwen3_xml
```

It writes `packaging/scorecard-0.3.0.json` and `packaging/SCORECARD-0.3.0.md`.
It refuses to run without the runtime labels, and it prints the real n beside
every rate (the fixture is 72 six-tool rows, 32 calls, 18 seeds).

## The bar

Ship the worker number only if all four hold:

- `six_tool_call%` **≥ 80** on the same 30 rows;
- `no_tool_needed%` and `tool_absent%` unregressed (a model that calls on every
  turn is not better);
- decode tok/s **≥ 20×** the baseline on the same prompt;
- the hybrid E2E works on that worker: one delegate crossing, one guide
  crossing, one ledger.

If the bar is missed, the release still ships the hybrid, but the page carries
the **measured** number and the gap, not a multiplier. No invented benchmark.

## Five days

| Day | Work | Exit |
|---|---|---|
| **D0 — today** | Baseline run; record the numbers; provision the GPU host; start the model download (~60 GB); add the `openai` eval provider. | Baseline + host + adapter |
| **D1** | vLLM up; Outfall pointed at it; smoke a tool turn; run arm 2; fix chat template/tool parser. | Proper worker answers with a native call |
| **D2** | Arm 3 (constrained); tune `max-model-len`, KV, batching; rerun; long-context check. | Scorecard ≥ bar or the gap named |
| **D3** | Hybrid E2E on Pi/opencode: delegate + guide + ledger, on the proper worker. | Both crossings on the real worker |
| **D4** | Independent verification; release notes with the scorecard; go/no-go. | Verdict + page + rehearsal |
| **D5** | Tag, PyPI, GitHub release, page live. | 0.3.0 Hybrid Beta public |

## Risks, named

- **VRAM/KV:** 256k does not fit 24 GB; do not promise it there.
- **Tool parser:** Qwen3-Coder needs `qwen3_xml`; Hermes is the Qwen3
  (non-Coder) parser. The wrong parser looks like a model failure and is not
  one. Pin the vLLM version: `qwen3_xml` is recent.
- **Cold start / download:** 60 GB of weights; start D0, not D1.
- **Runtime version:** pin vLLM and the model revision in the scorecard (R29).
- **Cost:** an H100 is roughly $2–3/hr; five on-demand days are ~$250–350. Stop
  the box when idle. Cost is not the bet, but it is not invisible either.

## One line

**The demo model proved the boundary; the beta runs a real worker. Measure the
speed and context multiples, hold the 80 % quality bar, and publish the number
with its runtime.**
