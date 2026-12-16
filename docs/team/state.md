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

- 0.3.0 **released** 2026-12-15 (PyPI + GitHub release). The measured worker
  gate is **prepared for DevOps** (Modal runbook + internal wheel, 2026-12-16);
  the box run (scorecard, 256k proof, hybrid E2E) is still open.

## Decisions

- 2026-12-06: `0.3.0`; the product is an owned agent (worker + boundary +
  receipts), not a router/gateway; base URL first, Pi second; vLLM/Qwen3-Coder
  target, Mac/MLX later.
- 2026-12-08: worker host = **trust boundary** (ADR-001, threat-model); a rented
  host must be dedicated/controlled; synthetic or approved data only.
- 2026-12-09: 0.3.0 scope frozen; Pi package/Songe/context export and managed
  runner UI are 0.4.0; the worker scorecard is the release gate.
- 2026-12-09: consult lives at the Outfall layer (`outfall_consult`); Pi is a
  reference harness via extension, not a fork.
- 2026-12-15: 0.3.0 published; engine relicensed Apache-2.0 for the next release
  (0.3.0 stays MIT); open source fixed; no patent filing.
- 2026-12-16: managed engine order **vLLM first** (`provider: "openai"`, runner
  `core/runners/vllm.py`), **llama.cpp second** (`provider: "completions"`);
  **placement: vLLM = servers / cloud GPU boxes, llama.cpp = laptops / local**
  (`target` in `engines.py`, wizard/snapshot/docs); Ollama stays
  `outfall init`'s zero-install compatibility host. Worker probes send
  `local.apiKey`.
- 2026-12-16: cloud GPU path = **Modal Server** with pinned vLLM image digest +
  model revision, Modal Proxy Token auth, `--min-containers 1` for the session
  then stop; dedicated H100 box kept as fallback.

## Constraints

- No public worker port; Modal Server auth stays on (never `--unauthenticated`;
  never shared GPU).
- Trust boundary: a rented worker sees the private task; synthetic/approved data
  only; destroy the volume/disk; rotate keys.
- Pins: model revision `dcaee4d4dfc5ee71ad501f01f530e5652438fde0`; image
  `vllm/vllm-openai` index digest `sha256:626d4b…`; vLLM 0.35.0; parser
  `qwen3_xml`; KV `fp8`; 262144 on 80 GB, 32k on 24 GB only.
- Do not publish a worker number before QA verdict; runtime labels required.
- PyPI `0.3.0` predates the vLLM runner and is MIT; use the internal wheel path.

## Changed

- 2026-12-16: `2cc4cbf` feat(runner) + `0c7ab90` integrate + `4c34ac3` auth +
  `00d2a17` engine targets: vLLM engine 1 = servers/cloud GPU boxes, llama.cpp
  engine 2 = laptops/local; wizard/dashboard/API; worker probes carry
  `local.apiKey` (Modal/vLLM auth); tests.
- 2026-12-16: runbook `docs/team/operations/runbooks/worker-host.md` updated
  with the Modal Server path, wiring, scorecard, E2E, cleanup, failure playbook;
  handoff `product/handoffs/2026-12-16-gpu-worker-modal-handoff.md`.
- 2026-12-16: internal build `python/dist/outfall-0.3.0-py3-none-any.whl` sha256
  `4f08054b…48632`; sdist sha256 `35c66885…94491`; twine PASS.
- 2026-12-15: 0.3.0 published; CI fixed; docs say local-first AI agent with a
  frontier boundary; license notes.

## Tests

- 1,114 pytest passed (2026-12-16); ruff clean; mypy strict clean (90 files).
- Clean venv wheel check: `outfall --help`; `VllmRunner` + `LlamaCppRunner`
  import; version 0.3.0; `twine check` PASS on wheel and sdist.
- vLLM worker config builds via `Outfall._build_local`; forwards tools and
  relays native `tool_calls` with Bearer proxy token; worker probes carry
  `local.apiKey`; snapshot order vLLM then llama.cpp.

## Risks

- Worker gate unmeasured: scorecard, 256k proof, hybrid E2E need the cloud GPU
  run; `--min-containers 1` H100 is billable until `modal app stop`.
- 256k needs 80 GB + fp8; 24 GB = 32k only; A100 uses `--kv-cache-dtype auto`.
- vLLM 0.35 flags changed: `--disable-log-requests` is gone; request logging is
  off by default; use `--disable-uvicorn-access-log`.
- Modal Provider must be checked: auth/billing/capacity; Proxy Token secret
  never in repo/logs.

## Next

- **DevOps (now):** execute the runbook — Modal deploy §2, warm/verify §3, wire
  §4, scorecard §5, hybrid E2E §6, stop/cleanup §7, evidence §10. Handoff lists
  artifacts, pins and hard stops.
- **QA:** independent verdict on the returned evidence (scorecard, E2E, clean
  wheel); no worker number published before it.
- **Then:** 0.4.0 (Pi package, Songe, context export); 0.5 training + dataset;
  decision model last (local only, never remote).

## Approval

- Lead 2026-12-09: 0.3.0 scope frozen; hybrid + proper worker in.
- Lead 2026-12-15: "You can tag now" → v0.3.0 published.
- Lead 2026-12-16: prepare the Modal cloud GPU worker path for DevOps.

## Gates
<!-- Four fixed rows. Update Decision, Date, and Evidence in place. Never add a row. -->

| Gate   | Decision | Date       | Evidence                                             |
| ------ | -------- | ---------- | ---------------------------------------------------- |
| scope  | approved | 2026-12-09 | scope lock frozen: hybrid + proper worker; 0.4.0 out |
| stack  | approved | 2026-12-09 | 1,041 tests; package/Pi/overlay                      |
| deploy | approved | 2026-12-15 | PyPI outfall 0.3.0; GitHub release v0.3.0            |
| ship   | approved | 2026-12-15 | lead: "You can tag now"; v0.3.0 published            |

## History
<!-- Newest first. Keep the newest 20. Rewrite this section; never append a second one. -->

- 2026-12-16: vLLM engine 1 / llama.cpp engine 2, auth probes, Modal runbook +
  internal wheel prepared for DevOps; worker scorecard/E2E still open.
- 2026-12-15: 0.3.0 published (PyPI + GitHub release); CI fixed; engine
  relicensed Apache-2.0 for future releases; legal/license notes.
- 2026-12-14: escalation research — objective failure beats self-report; two
  models enough; measure task success; warm-up A/B only.
- 2026-12-09: 0.3.0 scope frozen; `outfall_consult` at Outfall layer; QA SHIP.
- 2026-12-09: Pi prompt overlay; free-model E2E evidence; proper worker gate.
- 2026-12-08: ADR-001 worker stack; remote-host threat model; worker runbook.
- 2026-12-08: 0.3.0 Hybrid Beta; Songe evaluation; roadmap 0.4/0.5.
- 2026-12-07: model/OS/runner brief (vLLM target, llama.cpp demo only).
