---
type: tracker
description: Current run state, phase, decisions, files, risks, and next role.
generated:
  by: agent:product-designer
  at: 2026-12-07T00:00:00Z
---

# Run State

## Goal

- Ship `0.3.0` as the **Hybrid Beta**: the boundary, a real worker
  (Qwen3-Coder-30B-A3B on vLLM), and consult/delegate on one base URL. Phase 1
  is the universal hybrid; the fine-tune is off the critical path.

## Phase

- 0.3.0 Hybrid Beta — code/package/Pi, the free-model E2E and the Pi prompt
  overlay are done; the GPU worker is the only gate for the scorecard/128k/E2E.

## Decisions

- 2026-12-06: `0.3.0`; `v0.2.0` is taken (2026-10-08). Wheel-first, two-week
  cut, release page leads with install/gate/ledger, site waitlist swaps at T+0.
- 2026-12-06: bet = data protection, user control, personalized intelligence;
  training later; cost operational.
- 2026-12-06: product is an owned agent (worker + memory + constitution +
  capabilities + receipts), not another router/gateway; base URL first, Pi
  second; G3 before G4.
- 2026-12-07: Linux/vLLM/Qwen3-Coder-30B-A3B (256k), Mac/MLX; Windows out;
  mistral.rs portable; llama.cpp rejected; Freehand G3, Logits optional.
- 2026-12-08: own boundary/hybrid/base URL/gate/ledger/receipt; integrate Pi,
  Songe, vLLM/Qwen; Logits optional; component freeze.
- 2026-12-08: Interoperable Context validates portable skills/docs, leaves
  memories out; Outfall owns portable memory/rules/receipts; 0.4.0 export.
- 2026-12-08: 0.3.0 = **Hybrid Beta** (boundary + `model: guide` + delegate)
  with a **proper worker**; 5-day sprint, target Dec 12. Pi package/Songe/
  context export = 0.4.0. The phi4-mini 37.5 % is the demo baseline.
- 2026-12-08: worker = Qwen3-Coder-30B-A3B-FP8/vLLM 0.35.0; 256k@80 GB,
  16–32k@24 GB; rented host = **trust boundary** (ADR-001, threat-model,
  runbook).
- 2026-12-09: 0.3.0 scope frozen (`product/releases/2026-12-08-0.3.0-lock.md`):
  hybrid in; learning/context export/Pi package/managed runners out; worker
  scorecard is a gate. Tag moves if the worker gate moves; no boundary-only/demo
  worker under the hybrid name.
- 2026-12-09: package `83ddcc7` — LICENSE, public URLs, twine PASS, 1,040 tests;
  Pi CLI = harness; `pi-outfall` extension (no fork).
- 2026-12-09: free-model E2E (OpenRouter): tool/guide/delegate pass, tool-turn
  delegate fallback; paid target 402; GPU justified.
- 2026-12-09: Pi prompt overlay (outfall section; no customPrompt) verified;
  Groq Qwen3.8-27B (not 25B): simple/guide pass, tool 429, 128k 413. Provider UA
  fix `1c1cec0`; extension `f7fabac`.
- 2026-12-09: launch evidence brief; novel core = worker-authored payload +
  fail-closed ledger; no first/zero-leak/80% claims.

## Constraints

- Public claims trace to `docs/STATUS.md`, `docs/DEMO.md`, or a verdict; no
  waitlist on the release page; no `v0.3.0` tag before the wheel verdict and the
  PyPI publisher.
- Site = separate repo, handoffs only. No public vLLM port; the worker host is
  inside the trust boundary.
- A decision model runs worker-side only, never remotely.

## Changed

- 2026-12-09: code `d4a6a3e` — guide route, private refusal (marker/
  defaultPrivate, stream/non-stream), catalog dedupe, OpenAI eval adapter; 1,037
  tests.
- 2026-12-09: package `83ddcc7` (license/URLs/twine, 1,040 tests); Pi extension
  `pi-outfall` at `~/.pi/agent/extensions` (own repo `e174765`).
- 2026-12-09: provider UA fix `1c1cec0` (Groq/Cloudflare); Pi prompt overlay
  `f7fabac` (outfall section, tools preserved); 1,041 tests.
- Docs: ADR-001, contracts, threat-model, test-plan, the 0.3.0 plan, the worker
  runbook; scope lock rewritten 2026-12-09; site/PyPI handoffs.
- 2026-12-09: snapshot at
  `/home/byte/Area_51/out-fall/outfall-plan-archive/2026-12-09/`; code/package
  committed; warm-up kit in `~/6yte96/projects/outfall/warmup/`.

## Tests

- 1,041 pytest passed (2026-12-09, 62.7 s); ruff + mypy strict clean.
- QA code-shot **SHIP**; package report `packaging/REPORT-0.3.0.md`; Pi
  extension loaded on 1.6.0 and exercised against a live gateway.
- Free-model E2E: Pi tool turn read/execute/summarize; guide ask 168/168;
  delegate 553/553 (~130 s); tool-turn delegate fallback; free 429s.
- Pi overlay sections verified; Groq Qwen3.8-27B simple/guide pass; tool 429;
  128k 413 (Groq body limit).

## Risks

- PyPI 404; full §6 needs the worker host; site still waitlist.
- Worker host **not here on Dec 9**; 80 GB for 256k, 24 GB only 16–32k; a rented
  host moves the private context off-machine (`threat-model.md`); the scorecard
  is the critical path. If not serving by Dec 10, the tag moves.
- Pi provider in `~/.pi` still lists router/local; rerun `outfall connect pi`
  with the current base URL to add guide.
- Groq Qwen3.8-27B: TPM 429, 413 body; 128k needs GPU/higher tier; 25B not
  offered. Free APIs are rate-limited; the exact Qwen target is paid.

## Next

- **Dec 9:** code SHIP; package `83ddcc7`; Pi extension installed; free-model
  E2E done; Pi prompt overlay; PyPI publisher; box bring-up if live.
- Pi overlay done; Groq Qwen3.8-27B limited (429/413); GPU for 128k/tool.
- **Dec 10:** scorecard; Pi/opencode; delegate + guide; private/no-provider; fix
  only blockers. **Date rule:** box not serving by end of Dec 10 → tag moves,
  scope does not.
- **Dec 11:** hybrid E2E; QA; release notes; site staging; tag rehearsal;
  go/no-go. **Dec 12:** tag, PyPI, GitHub release, page, post.

## Approval

- Lead direction 2026-12-09: 0.3.0 scope frozen; hybrid + proper worker in; the
  date is conditional on the worker gate.

## Gates
<!-- Four fixed rows. Update Decision, Date, and Evidence in place. Never add a row. -->

| Gate   | Decision | Date       | Evidence                                             |
| ------ | -------- | ---------- | ---------------------------------------------------- |
| scope  | approved | 2026-12-09 | scope lock frozen: hybrid + proper worker; 0.4.0 out |
| stack  | approved | 2026-12-09 | 1,041 tests; package/Pi/overlay                      |
| deploy | pending  |            | PyPI publisher, clean-machine verdict, site swap     |
| ship   | pending  |            | lead release call after the verdict                  |

## History
<!-- Newest first. Keep the newest 20. Rewrite this section; never append a second one. -->

- 2026-12-09: research — prior art, validity, impact, claim matrix;
  brief-quality ablation is the load-bearing test.
- 2026-12-09: 0.3.0 scope frozen; BE-1/BE-3 SHIP (1,037); QA closed P2/P3; code
  `d4a6a3e`; snapshot 540 KB; tag moves if worker gate moves.
- 2026-12-09: production package 1,040 tests, twine PASS; Pi extension
  `pi-outfall` tested; free-model E2E: tool/guide/delegate pass, tool-turn
  delegate falls back, GPU justified.
- 2026-12-09: Pi prompt overlay; Groq Qwen3.8-27B simple/guide pass, tool 429,
  128k 413; provider UA fix.
- 2026-12-09: remote worker config clarified — worker in Outfall `local` (trust
  boundary), Pi only points at Outfall.
- 2026-12-08: ADR-001 worker stack; remote-host threat model; worker runbook;
  pre-box plan (guide route, eval adapter, Pi recipe).
- 2026-12-07: Logits = provider/training partner, not runner; zero-retention;
  export boundary applies.
- 2026-12-07: Logits read; grab list (trust labels, export, evidence,
  calls/task, shadow/rollback, benchmark-as-code); story = owned agent vs model
  factory.
- 2026-12-08: Songe evaluated (Apache-2.0/Python): local continual-learning
  proxy, pi/opencode, vLLM/llama.cpp/MLX; fills personalization gap; roadmap
  points at the hybrid. G0/prototype stalled; integrate vs compete.
- 2026-12-08: 0.3.0 Hybrid Beta + proper worker (vLLM/Qwen3-Coder-30B-A3B);
  5-day sprint, target Dec 12.
- 2026-12-07: model/OS/runner brief; runner packaging (mistral.rs portable, vLLM
  target; llama.cpp rejected after demo); Freehand evaluated as G3 candidate,
  not reference.
- 2026-12-07: target stack recommended (Linux/vLLM/Qwen3-Coder-30B-A3B 256k;
  Mac/MLX/Qwen3.8-27B); bake-off at G0.
- 2026-12-06: 0.3.0 wheel-first prep; PRs merged; wheel clean-installed/demo;
  pypi env; publisher pending.
- 2026-12-04: v6 one-file state; pre-v6 history is in `.iwe/archive/v5/log.md`.
