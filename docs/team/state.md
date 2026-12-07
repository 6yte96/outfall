---
type: tracker
description: Current run state, phase, decisions, files, risks, and next role.
generated:
  by: agent:product-designer
  at: 2026-12-07T00:00:00Z
---

# Run State

## Goal

- Ship `0.3.0` wheel-first (wheel + boundary engine). Phase 1 is the universal
  hybrid: owned agent, one base URL, Pi reference client; the fine-tune is off
  the critical path.

## Phase

- phase 1 planning (0.3.0 release prep continues)

## Decisions

- 2026-12-06: `0.3.0`; `v0.2.0` is taken (2026-10-08). Wheel-first, two-week
  cut, release page leads with install/gate/ledger, site waitlist swaps at T+0.
- 2026-12-06: the bet is data protection, user control, personalized
  intelligence; training is a later sandbox lifecycle. Cost/budget are
  operational.
- 2026-12-06: product is an owned agent (worker + memory + constitution +
  capabilities + provenance receipts), not another router/gateway/policy layer.
  The universal base URL is the destination; the harness is the proving ground;
  Pi is the reference client. Phase 1 blueprint: base URL first, Pi second; G3
  external harness before G4 Pi.
- 2026-12-07: target stack — Linux/CUDA/vLLM + Qwen3-Coder-30B-A3B (256k; 512k
  optional server); macOS/MLX/Ollama + Qwen3.8-27B; Windows out; bake-off at G0.
- 2026-12-07: runner packaging — two managed runners: **mistral.rs** (Rust/MIT,
  portable/package) and **vLLM** (target server); other OpenAI-compatible
  endpoints are BYO, not managed; llama.cpp rejected after the demo; no hard
  dependency; wheel pure Python.
- 2026-12-07: Freehand (MIT/Python/alpha, Microsoft) is a G3 external
  harness/benchmark competitor, not the reference (no sandbox/approvals, no
  extension API, frontier-model benchmarks).

## Constraints

- Every public claim traces to `docs/STATUS.md`, `docs/DEMO.md`, or a verdict.
- No waitlist or "invite only" on the release page.
- No `v0.3.0` tag until the clean-wheel verdict and the PyPI publisher exist.
- The site is a separate repo; handoffs only.

## Changed

- 0.3.0 metadata (pyproject/uv.lock/`__init__`/dashboard/packaging); PRs
  #2/#3/#4 merged; GitHub `pypi` env; `release/0.3.0`; master green.
- Docs: `product/releases/0.3.0.md`, roadmap, beta plan, README; site
  handoff/PyPI runbook. The phase-1 planning drafts were not retained; the
  blueprint is the next artifact.

## Tests

- 1014 pytest passed (2026-12-06); ruff + mypy strict clean.
- Wheel: 95 files; clean-venv install; `outfall --help`; version `0.3.0`.
- Installed-wheel demo: dashboard 200; handover guard refused a whole-task
  brief; ledger prepared+result; audit row.
- CI PRs #3/#4: 3.12/3.13/3.14 + build green.

## Risks

- PyPI publisher missing (`outfall` 404); full `USER-JOURNEY` §6 acceptance
  needs a real worker/host; site still waitlist.
- `docs/STATUS.md` says `architecture` is unmerged; stale.
- Phase 1 blueprint not written; D1–D17 not drafted; base URL capability/apply,
  memory/constitution schemas, model-catalog migration and inline extension
  unbuilt; no prototype.
- Target hardware unavailable; 512k is server-only; vLLM/SGLang/mistral.rs
  integration and exact model revision unverified.
- mistral.rs at 30B/256k is unproven vs vLLM prefill; 449 open issues; pin/test.
- Freehand is alpha/no sandbox; local-30B fit untested.

## Next

- Lead: PyPI pending publisher; QA clean-machine §6 on 0.3.0; site swap; tag
  only after the verdict.
- G0: write the phase-1 blueprint (D1–D17), then the lead signs it; bake-off
  (Qwen3-Coder/Qwen3.8-27B/vLLM/SGLang/mistral.rs); runner packaging; Architect
  ratifies base URL/memory/constitution/receipt/inline contract.
- G1 → G2 → G3 external harness (OpenCode/Cline/Freehand container) → G4 Pi
  reference → G5 QA.

## Approval

- Lead direction 2026-12-06: wheel-first; do 1-4; fine-tune off the release
  path.

## Gates
<!-- Four fixed rows. Update Decision, Date, and Evidence in place. Never add a row. -->

| Gate   | Decision | Date       | Evidence                                             |
| ------ | -------- | ---------- | ---------------------------------------------------- |
| scope  | approved | 2026-12-06 | lead instruction: wheel-first 0.3.0; do 1-4          |
| stack  | approved | 2026-12-06 | PR #2 merged (`ac57443`); Python/FastAPI; 1014 tests |
| deploy | pending  |            | PyPI publisher, clean-machine verdict, site swap     |
| ship   | pending  |            | lead release call after the verdict                  |

## History
<!-- Newest first. Keep the newest 20. Rewrite this section; never append a second one. -->

- 2026-12-07: model/OS/runner brief; runner packaging (mistral.rs portable, vLLM
  target; llama.cpp rejected after demo); Freehand evaluated as G3 candidate,
  not reference.
- 2026-12-07: target stack recommended (Linux/vLLM/Qwen3-Coder-30B-A3B 256k;
  Mac/MLX/Qwen3.8-27B); bake-off at G0.
- 2026-12-06: 0.3.0 wheel-first prep; PRs merged; wheel clean-installed/demo;
  pypi env; publisher pending.
- 2026-12-04: v6 one-file state; pre-v6 history is in `.iwe/archive/v5/log.md`.
