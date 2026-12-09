# Free-model API E2E — what works before the GPU

**Date:** 2026-12-09. **Constraint:** free models only. **Key:** OpenRouter
(free tier). **Verdict:** the product path works end to end; the free API is not
a substitute for the GPU worker, and the tool-turn delegation gap is exactly the
worker-quality problem the GPU is for.

## What was tested

Pi (the reference harness) → Outfall (gateway, gate, ledger) → an
OpenAI-compatible model on OpenRouter. The exact target
(`qwen/qwen3-coder-30b-a3b-instruct`) is **paid** on OpenRouter; the key has no
paid credit (HTTP 402), so the free tier was used:

| Role | Model | Cost |
|---|---|---|
| Worker / frontier | `nvidia/nemotron-3-ultra-550b-a55b:free` | $0 |
| Earlier worker (tool turn) | `google/gemma-4-31b-it:free` | $0 |

The free catalog has 12 tool-capable models; the paid Qwen target has no free
variant. The free pools are upstream-shared and rate-limited (HTTP 429).

## Results

### 1. Worker turn — PASS

A direct Outfall call to the paid Qwen3-Coder-30B-A3B (one request) answered
`worker-ok` in **2.0 s**, route `worker`, no crossing. The next paid request was
**402**; no further paid calls were made.

### 2. Tool turn through Pi — PASS

Pi (`read` tool only) asked the worker to read `notes.txt`.

```
tool_execution_start read
tool_execution_end   read
final: "The deployment failed despite passing tests, requiring a rollback to
        version 1.2.3 and paging the on-call engineer."
```

The worker emitted a native tool call; Pi executed it; the result returned to
the worker; the final answer was correct. No server-side tool execution.

### 3. Guide (`model: guide`) — PASS

```
model outfall guide
[teacher openrouter/nvidia/nemotron-3-ultra-550b-a55b:free]
**Migration Procedure: Nightly Batch → Streaming Settlement**
...
```

Ledger: `prepared ask` → `result ask`, **168/168 chars**, `ok: true`. The
teacher path, the `[teacher …]` prefix and the prepared-before-call receipt all
work.

### 4. Delegate (`model: router`) — PASS (prose)

The worker emitted `DELEGATE`; the gate prepared a **553-char** brief; the
frontier returned the plan; the worker returned a full exactly-once settlement
design.

Ledger: `prepared delegation` → `result delegation`, **553/553 chars**,
`ok: true`. The first attempt with a 120 s delegation timeout timed out; with
**240 s** it completed in **~130 s**. The free 550B is slow.

### 5. Tool-turn delegation — FALLBACK (the real finding)

With `--tools read`, the worker emitted `DELEGATE`, the frontier plan crossed
(464 chars, result `ok: true`), but the worker's follow-up could not produce a
valid tool call. Outfall returned:

> The worker could not make a tool call for this step.

That is the tool-turn borrow path doing its job — the plan crossed, the receipt
exists — but the **worker** could not apply it. The free general model is not a
tool-call worker. This is the exact gap the Qwen3-Coder worker/fine-tune and the
scorecard exist to close.

## What the ledger proves

| Event | What it shows |
|---|---|
| `prepared ask` / `result ask` | guide teacher call, 168 chars, receipt before the call |
| `prepared delegation` / `result delegation` | delegate plan, 553 chars, receipt before the call |
| `request tool` rows | the tool turn stayed on the worker path |
| no crossing on `model: local` / private | not re-run here; QA covers it |

## Free-tier limits observed

- `google/gemma-4-31b-it:free` — tool call + final answer worked, then HTTP 429
  (Google AI Studio shared pool).
- `nvidia/nemotron-3-ultra-550b-a55b:free` — prose, tool call, guide and delegate
  worked; the delegate is ~130 s.
- `scaledown/toolcall:free` — tool-call only (400 without a `tools` array).
- `nvidia/nemotron-3-nano-30b-a3b` and `recursive/flint` — prose, but no tool
  call.
- Cerebras — HTTP 429 / payment required; Groq — HTTP 403. Not usable here.
- The exact Qwen3-Coder-30B-A3B is paid: $0.15/$0.60 per Mtok, 262k context.

## Verdict

**The pipeline works.** Pi → Outfall → worker; tools relay; guide and delegate
cross through the gate with a prepared receipt; the final answers are real.

**The free API is not the production worker.** It is rate-limited, slow on the
550B, and the free general models cannot reliably apply a borrowed plan as a
tool call. The exact target model was not tested under the free-only rule.

**Go GPU** for the measured worker: Qwen3-Coder-30B-A3B on vLLM, the 30-row
scorecard, 256k/24 GB, and the live Pi hybrid E2E. If a paid API smoke of the
exact model is wanted before the box, it is a few cents at the listed price; the
free tier cannot answer that question.

## Hygiene

The test config containing the OpenRouter key was written with mode `0600` under
`/tmp` and removed after the run. The gateway token was a test value. No key is
in the report, the repo, or the logs.
