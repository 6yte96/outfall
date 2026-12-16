---
type: tracker
description: Current run state, phase, decisions, files, risks, and next role.
generated:
  by: agent:architect
  at: 2026-12-16T00:00:00Z
---

# Run State

## Goal

- Ship **0.3.1**, the Apache-2.0 Hybrid Beta: boundary + crossing ledger + one
  base URL + measured cloud worker (Qwen4-35B-A3B-FP8, one H100, vLLM).
  Publish/verify; founder owns visibility/site.

## Phase

- **0.3.1 release candidate** (2026-12-16): Qwen4 scorecard, 256k, E2E, dossier
  \+ Pi, forced-local live recheck recorded. Initial QA P0/P1 (private/ local
  `ASK` + tool auto-ask paths) fixed with tests + docs. QA re-review and
  publish/final gates remain.

## Decisions

- 2026-12-06/09: owned agent (worker + boundary + receipts); base URL first;
  0.3.0 scope frozen; consult at Outfall layer.
- 2026-12-15: 0.3.0 published (MIT) then yanked; engine relicensed Apache-2.0
  for the next release.
- 2026-12-16: **vLLM rank 1** (`openai`, servers/cloud GPU), **llama.cpp rank
  2** (`completions`, laptops/local); Ollama stays `outfall init` compat host;
  worker probes carry `local.apiKey`.
- 2026-12-16: measured worker = `Qwen/Qwen4-35B-A3B-FP8` rev `96ea0a85…`, 1×
  H100 80 GB, image `63a160…`, vLLM `0.1.dev26393+gf247de72b`, `qwen4` parsers,
  `nvfp4` KV, served 262,144; Modal Proxy Token auth (ADR-002, supersedes
  ADR-001 model pin); llama.cpp is the laptop engine.
- 2026-12-16: `model: "local"` prose `DELEGATE` → one local-only nudge, then
  normal 200 completion + `fallback`; never 500 or crossing. Private/local `ASK`
  (prose) and failed-tool auto-ask never reach a teacher/sanitizer/ provider or
  write crossings/audit; fixed after QA P0/P1.
- 2026-12-16: normal auto-ask/relay guide report `crossed=True` + crossing
  summary when the teacher was actually called (P2 fix).
- 2026-12-16: demo tooling fixed — Markdown/JSON plan extraction; verifier only
  passes after a real test/assert executed.
- 2026-12-16: version **0.3.1** Apache-2.0; 0.3.0 yanked; release by `v0.3.1`
  tag + trusted publishing.

## Constraints

- No public worker port; Proxy Token auth only (never `--unauthenticated`); no
  shared GPU; rented host = trust boundary, synthetic/approved data only; public
  weights only in volumes; stop app, delete token, clean secrets.
- Pins: Qwen4 FP8 rev `96ea0a85…`; image `sha256:63a160…`; vLLM
  `0.1.dev26393+gf247de72b`; `qwen4` parser; `nvfp4`; `max_model_len` 262144 on
  80 GB (no 24 GB Qwen4 claim; laptops use llama.cpp smaller GGUF).
- Single operator/process/file state; no tuned adapter, MCP, multi-user, vision,
  hosted service, price/savings claim; guide invoked, not automatic.
- No secrets in repo/logs/evidence; never reuse 0.3.0; no worker number before
  QA. Repo stays private until founder review of internal docs/untracked notes;
  `outfall-site` is a separate repo.

## Changed

- 2026-12-16 (0.3.1 candidate): version 0.3.1 + Apache-2.0 metadata/README;
  `core/router.py` local-only prompt/nudge/200 fallback + private/local `ASK`
  and tool auto-ask guards + teacher crossing flag; gateway/router/ask/relay
  tests + `demo_tooling_test.py`; `tools/agent_loop.py` + `tools/pi_demo.sh`
  fixes; `score_worker.py` title; docs/runbook/ADR-002/contracts/STATUS/README/
  release notes/test-plan; Qwen4 scorecards + eval/recheck evidence; QA report.
- 2026-12-16 earlier: managed vLLM runner + engine placement + auth probes
  (`2cc4cbf`, `0c7ab90`, `4c34ac3`, `00d2a17`, docs `c476e0f`); Modal runbook +
  handoff; internal 0.3.0 build replaced by 0.3.1 candidate.

## Tests

- **1,131 pytest passed** (hermetic); ruff clean; mypy `--strict` clean (90
  files); `uv lock --check`; `twine check` PASS wheel/sdist; clean-venv wheel +
  sdist smoke pass; Apache-2.0 / 0.3.1; wheel `87c1d35b…`, sdist `ff6d0aa6…`.
- Qwen4 full scorecard baseline + `--required` (96 rows; 72 six-tools):
  `six_tool_call%` **87.5** (n=32; bar ≥80), `structured_call%` 100 (44),
  `no_tool_needed%` 100 (24), `tool_absent%` 100 (4), `overall%` 75.0 (96),
  `held_out_overall%` 100 (32); 155.3 tok/s; arms identical.
- 256k proof: **258,793 prompt tokens**, 13 completion, **8.95 s**, needle
  `ORANGE-7-DELTA-9421` found; served `max_model_len` 262,144.
- E2E turns 1–8 + dossier (200, 128.5 s, `**Worker's read**`) + Pi (both files,
  `1 passed`, PASS); crossings CLI = `/api/crossings`; forced-local recheck on
  earlier wheel `0542c3c2…` (non-stream/stream/private: 200 worker, crossed
  false, 0 crossings/audit/remote calls). Cleanup verified; metered $5.72,
  billed $0.00.
- QA: initial NO-SHIP (P0/P1 ASK paths) fixed + regression tests (`ask_test.py`,
  `gateway_test.py`, `relay_help_test.py`); re-review verdict in
  [`test-report.md`](test-report.md).

## Risks

- Pending: QA SHIP, commit/push, tag `v0.3.1`, workflow/PyPI verify, release,
  gate rows.
- Repo private; internal `product/` + `docs/team/` + untracked research notes
  need founder boundary review before public flip; `outfall-site` swap open.
- Rented worker trust boundary; retained Modal volumes (public weights only); no
  tuned adapter; Qwen4 FP8 needs 80 GB H100/H200; 256k = served 262,144, not 1M.
- 0.3.0 on PyPI yanked; no current installable release until 0.3.1 publishes.

## Next

- Lead/DevOps: commit candidate, push `release/0.3.0`, tag `v0.3.1`, watch
  `release.yml` green, verify clean PyPI install/metadata, create GitHub
  release, record publish evidence in state/release doc.
- Founder: flip repo visibility after internal-docs review; apply `outfall-site`
  swap once 0.3.1 is live; 0.4.0 (Pi package, context export, tuned adapter,
  MCP) follows.
- No product code changes pending; after QA SHIP: commit/push, tag `v0.3.1`,
  verify PyPI clean install, GitHub release, final gate/evidence rows.

## Approval

- Lead 2026-12-09/15: 0.3.0 scope/tag approvals (published then yanked).
- Lead 2026-12-16: directed Qwen4 Modal demo/evaluation; "yeah do this" to the
  pre-public plan (fix demo tooling, full Qwen4 eval/QA, bump/publish
  Apache-2.0, push).
- QA 2026-12-16: independent verdict in `test-report.md`; founder retains
  repo-visibility flip, site launch and final gate decisions.

## Gates
<!-- Four fixed rows. Update Decision, Date, and Evidence in place. Never add a row. -->

| Gate   | Decision | Date       | Evidence                                                          |
| ------ | -------- | ---------- | ----------------------------------------------------------------- |
| scope  | approved | 2026-12-09 | scope lock frozen: hybrid + proper worker; 0.4.0 out              |
| stack  | approved | 2026-12-16 | Python-only stack; ADR-002 Qwen4/vLLM pin; 1,131 tests            |
| deploy | pending  | 2026-12-16 | 0.3.1 wheel/sdist built; tag/PyPI publish + clean install pending |
| ship   | pending  | 2026-12-16 | initial QA NO-SHIP fixed; re-review pending; tag/publish pending  |

## History
<!-- Newest first. Keep the newest 20. Rewrite this section; never append a second one. -->

- 2026-12-16: initial QA NO-SHIP (private prose ASK crossed; local ASK/tool
  auto-ask crossed; crossed flag false) fixed + tests + docs, rebuilt; 1,131
  tests; QA re-review pending.
- 2026-12-16: Qwen4 H100 measured — scorecard 87.5 % six-tool (n=32; bar n=96),
  258,793-token/8.95 s 256k needle, E2E + dossier + Pi PASS; forced-local 500
  fixed + live-rechecked; 0.3.1 candidate built (Apache-2.0).
- 2026-12-16: pi_demo extraction/verifier fixed; vLLM rank 1 / llama.cpp rank 2
  - auth probes; Modal runbook prepared; internal 0.3.0 build.
- 2026-12-15: 0.3.0 published (PyPI + GitHub, MIT) then yanked; engine
  relicensed Apache-2.0 for next release; legal/license notes.
- 2026-12-14: escalation research — objective failure beats self-report; two
  models enough; measure task success; warm-up A/B only.
- 2026-12-09: 0.3.0 scope frozen; `outfall_consult` at Outfall layer; QA SHIP.
- 2026-12-09: Pi prompt overlay; free-model E2E evidence; proper worker gate.
- 2026-12-08: ADR-001 worker stack; remote-host threat model; worker runbook.
- 2026-12-08: 0.3.0 Hybrid Beta; Songe evaluation; roadmap 0.4/0.5.
- 2026-12-07: model/OS/runner brief (vLLM target, llama.cpp demo only).
