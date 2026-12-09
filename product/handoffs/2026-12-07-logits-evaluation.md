# Logits evaluation — provider, training partner, competitor

**Date:** 2026-12-07. **For:** the lead and the Solution Architect.
**Site:** <https://logits.com>. **Status:** evaluation, not a plan change.

## Verdict

**Logits is not a runner. It is a hosted model factory, inference provider and
router.** It matters to Outfall in three ways: an optional frontier provider, a
possible phase-2/3 training partner, and a competitor that validates the
“personalized open model” thesis. It does **not** change the two managed runners
(mistral.rs portable, vLLM target).

## What it is

- **Inference:** OpenAI-compatible at `https://api.logits.com/v1`, plus
  Anthropic `/v1/messages`; tools, batch, compressed bodies, files.
- **Models:** Kimi K3.1 Pro (1,048,576 context/output; tools, vision, video),
  DeepSeek V4.1 Flash (1,048,576 context; tools, vision, logprobs), and
  abliterated variants. No Qwen3-Coder listed; custom models are separate.
- **Model factory:** custom Qwen3.8 27B post-trained with RL/LoRA on your
  workflow; benchmark-as-code; held-out evals; shadow traffic; A/B ramp;
  one-step rollback; the customer keeps the model, adapters, benchmark, data
  record and shadow ledger, and has the right to leave with them.
- **Router:** Argmax, a hosted router that learns from your workflows.
- **Serving:** high-throughput managed GPUs; their Dyno note reports SGLang at
  4.01× stock on Muse Spark, evidence of serving expertise, not a product.

## Privacy — the strong part

- **Zero data retention for inference:** prompts and outputs are held in memory
  while the response is generated, then discarded; not stored in databases,
  logs, analytics or backups; not trained or evaluated on; no one at Logits can
  read them; models run on GPUs dedicated to Logits, not forwarded to another
  provider; the Responses API requires `store: false`.
- A short-lived GPU prefix cache is in memory only, not on disk.
- **Training is different:** custom training uses your workflow data under a
  separate agreement; that is the crossing to gate and record. Data centers are
  in the US.

## License and ownership

- The **platform is proprietary hosted**; there is no open-source license for
  the serving stack. The models are open-weight (DeepSeek/Kimi/Qwen); the custom
  model and adapters are the customer’s, with a contractual right to leave.
- The open-model licenses vary; verify the specific model/adapters before
  redistribution.
- This is not a self-hosted runner; the “run it yourself” path means exporting
  the model/adapters, not running Logits’s serving stack locally.

## Performance and benchmarks — use with care

- Their benchmark page runs OpenRouter’s harness themselves, on their API;
  OpenRouter did not run or review it. DeepSeek V4.1 Flash is **below the peer
  median** on GPQA Diamond and τ²-bench airline; Kimi K3.1 Pro is **at or above
  the median**. The 27B custom case is one customer, self-reported.
- The Bithumb case claims 96.5 % cost reduction, 402/402 QA checks and a 27B
  tuned model at 72.5 % vs GPT-5.6 Sol 71.8 % (200 rows/arm); the base was
  46.0 %. It is a strong signal for domain fine-tuning, not a distribution.
- The serving numbers (TTFT p50 140 ms, 75 tok/s, 94.9 % KV hit) are
  self-reported.
- **Conclusion:** useful provider candidate and training evidence; independent
  verification required before a public claim.

## Fit for Outfall

### 1. Optional frontier provider — yes

- Add `logits` to the provider catalog as an OpenAI/Anthropic-compatible remote;
  the user brings a key; the gate/ledger applies.
- Attractive for long-context frontier tasks: Kimi K3.1 Pro 1M context, tools,
  zero-retention inference, dedicated GPUs, no forwarding.
- Test Kimi/DeepSeek on a real task; do not make it the default; the provider
  chain remains ordered by fit.
- No runner change: the harness still points at Outfall’s base URL; Logits is
  behind the capability chain.

### 2. Training partner — promising, phase 2/3

- Their model factory is the phase-2/3 personalization path: Qwen3.8 27B,
  benchmark-as-code, held-out evals, shadow/A/B, ownership/right to leave.
- Outfall could add an optional `train` capability: data-export gate, consent,
  minimization, receipt; model/adapters returned; served locally with
  mistral.rs/vLLM; the customer keeps the model.
- This is exactly the training-export boundary (B1) from the architecture gaps:
  the data leaves the machine; the user must see and approve the corpus; the
  provider sees it; the model/adapters must come back and be verified.
- Request: DPA/training terms, export format (LoRA/safetensors/GGUF), benchmark
  code, shadow ledger, deletion proof, pricing, data residency, and whether the
  adapter runs on mistral.rs/vLLM.

### 3. Competitor — yes, on the personalized-model thesis

- Logits sells “open models trained on your work,” cheaper than frontier, with
  ownership and the right to leave. That validates the market Outfall is
  betting on.
- Outfall’s difference is **the owned agent**: local worker, memory,
  constitution, harness, control over what leaves, provenance receipts. Logits
  is a hosted model factory; it does not give the user a local agent or a
  per-crossing boundary.
- Do not let Outfall become “Logits with a gateway.” Compete on control and the
  local agent, not on cost or fine-tuning alone.

### 4. Not a runner — no change

- Logits is hosted inference. It cannot replace mistral.rs (portable) or vLLM
  (target server) for the local/owned path.
- If Logits ever ships a local runtime or opens Dyno, revisit; today it is a
  provider/partner.

## Recommendation

1. **Keep the runner decision:** mistral.rs portable, vLLM target, other
   endpoints BYO; llama.cpp rejected.
2. **Add Logits as an optional provider** (catalog + docs); test Kimi 1M and
   DeepSeek V4.1 Flash on a real long-context task; note zero-retention
   inference and US data centers.
3. **Evaluate the training partnership for phase 2/3**, not phase 1. Do not let
   it derail the hybrid. The export gate/consent/receipt must exist first.
4. **Position against it:** Outfall = owned local agent + control + receipt;
   Logits = hosted model factory. The product’s moat is the boundary, not the
   fine-tune.
5. **Use their patterns:** benchmark-as-code, shadow traffic, A/B ramp,
   one-step rollback, data record/right to leave. They fit Outfall’s receipts
   and phase-2/3 evals.

## Open questions

- Training data terms/DPA, export format, adapter compatibility with
  mistral.rs/vLLM, deletion proof, data residency.
- Whether the 27B custom model can be served locally at 256k and with tools.
- Independent verification of the Bithumb/27B and serving numbers.
- Pricing/terms for custom training; self-serve vs sales-led.
- Whether Logits’s router/Argmax overlaps Outfall’s capability broker or is
  complementary.

## Sources

- <https://logits.com>, `/inference`, `/privacy`, `/docs`, `/benchmarks`,
  `/notes/dyno-meta-harness`
- Logits privacy policy: zero retention for inference; training under separate
  agreement; US data centers.
- Logits benchmarks: self-run OpenRouter harness; DeepSeek below median, Kimi
  at/above; custom 27B case self-reported.
