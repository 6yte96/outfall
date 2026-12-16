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

- **0.3.1 tagged, QA SHIP, PyPI publish blocked.** Commit `58783a0` + tag
  `v0.3.1` pushed (repo private); Actions run `49868810277`: `verify` green,
  `publish` failed PyPI 403 (trusted publisher not accepted for `outfall`). PyPI
  has only yanked `0.3.0`. Founder fixes publisher/token, re-runs workflow,
  verifies install; repo visibility and `outfall-site` swap also founder-owned.

## Decisions

- 2026-12-06/09: owned agent (worker+boundary+receipts); base URL first; 0.3.0
  scope frozen; consult at Outfall layer.
- 2026-12-15: 0.3.0 published (MIT) then yanked; engine relicensed Apache-2.0
  for the next release.
- 2026-12-16: **vLLM rank 1** (`openai`, servers/cloud GPU), **llama.cpp rank
  2** (`completions`, laptops/local); Ollama stays `outfall init` compat host;
  probes carry `local.apiKey`.
- 2026-12-16: measured worker `Qwen/Qwen4-35B-A3B-FP8` rev `96ea0a85…`, 1× H100
  80 GB, image `63a160…`, vLLM `0.1.dev26393+gf247de72b`, `qwen4` parsers,
  `nvfp4` KV, served 262,144; Modal Proxy Token auth (ADR-002 supersedes ADR-001
  model pin); llama.cpp is the laptop engine.
- 2026-12-16: `model: "local"` prose `DELEGATE` → one local-only nudge, then
  normal 200 + `fallback`; never 500/crossing. Private/local `ASK` and failed-
  tool auto-ask never reach teacher/sanitizer/provider or write crossings/audit.
- 2026-12-16: auto-ask/relay guide report `crossed=True` + crossing summary on
  real teacher calls; private/local excluded (QA P0/P1/P2 fixes).
- 2026-12-16: demo tooling fixed (Markdown/JSON extraction; verifier counts real
  tests/asserts); version **0.3.1** Apache-2.0, tag `v0.3.1` pushed.

## Constraints

- No public worker port; Proxy Token auth only (never `--unauthenticated`); no
  shared GPU; rented host = trust boundary, synthetic/approved data only; public
  weights only in volumes; stop app, delete token, clean secrets.
- Pins: Qwen4 FP8 rev `96ea0a85…`; image `sha256:63a160…`; vLLM
  `0.1.dev26393+gf247de72b`; `qwen4`; `nvfp4`; `max_model_len` 262144 on 80 GB
  (no 24 GB Qwen4; laptops use llama.cpp smaller GGUF).
- Single operator/process/file state; no tuned adapter, MCP, multi-user, vision,
  hosted service, price/savings claim; guide invoked, bounded auto-ask only.
- No secrets in repo/logs/evidence; no worker number before QA; repo private
  until founder review of internal docs/untracked notes.

## Changed

- 2026-12-16 `58783a0` + tag `v0.3.1`: version 0.3.1 Apache-2.0;
  `core/router.py` local-only fallback + private/local `ASK` + tool auto-ask
  guards + teacher crossing flag; gateway/router/ask/relay tests +
  `demo_tooling_test.py`; `tools/agent_loop.py` + `pi_demo.sh`;
  `score_worker.py` versioned title/ defaults;
  docs/runbook/ADR-002/contracts/STATUS/README/WHAT-IS-OUTFALL/release
  notes/test-plan; Qwen4 scorecards + eval/recheck evidence; QA report +
  publish-blocked handoff.
- Earlier pre-tag 2026-12-16: managed vLLM runner + engine placement + auth
  probes (through `c476e0f`); Modal runbook + handoff.

## Tests

- **1,131 pytest passed**; ruff clean; mypy `--strict` clean (90 files);
  `uv lock --check`; `twine check` PASS; clean-venv wheel+sdist smoke pass;
  Apache-2.0/0.3.1; wheel `87c1d35b…`, sdist `ff6d0aa6…`.
- Qwen4 full scorecard baseline + `--required` (96 rows; 72 six-tools):
  `six_tool_call%` **87.5** (n=32; bar ≥80), `structured_call%` 100 (44),
  `no_tool_needed%` 100 (24), `tool_absent%` 100 (4), `overall%` 75.0 (96),
  `held_out_overall%` 100 (32); 155.3 tok/s; arms identical.
- 256k proof: **258,793 prompt tokens**, 13 completion, **8.95 s**, needle
  `ORANGE-7-DELTA-9421` found; served `max_model_len` 262,144.
- E2E turns 1–8 (turn 4 forced-local 500 fixed; live recheck on earlier wheel
  `0542c3c2…`: 200 non-stream/stream/private, crossed false, 0 crossings/audit/
  remote calls) + dossier (200, 128.5 s, `**Worker's read**`) + Pi (`1 passed`);
  crossings CLI = API; cleanup verified; metered $5.72, billed $0.00.
- QA follow-up 2026-12-16: **SHIP** — independent probes closed P0/P1/P2; no
  open P0/P1/P2; see [`test-report.md`](test-report.md).
- Release workflow `49868810277`: `verify` green; `publish` failed 403 PyPI
  trusted publisher; no `0.3.1` on PyPI yet.

## Risks

- PyPI blocked until founder restores trusted publisher (owner `6yte96`, repo
  `outfall`, workflow `release.yml`, environment `pypi`) or supplies a token;
  re-run `49868810277 --failed`, verify clean install, create GitHub release,
  record deploy gate.
- Repo private; internal `product/` + `docs/team/` + untracked research notes
  need boundary review before public; `outfall-site` swap open.
- Trust boundary/retained Modal volumes (public weights only); no tuned adapter;
  Qwen4 FP8 needs 80 GB H100/H200; 256k = served 262,144, not 1M; 0.3.0 yanked
  so no non-yanked PyPI release until 0.3.1 publishes.

## Next

- Founder: restore PyPI trusted publisher/token;
  `gh run rerun 49868810277 --failed`; verify PyPI `0.3.1` Apache-2.0 + clean
  `pip install outfall==0.3.1` / `outfall --help`.
- Lead/DevOps: after green publish create GitHub release from
  `product/releases/2026-12-16-release-notes-0.3.1.md`, update release doc/state
  deploy gate, record PyPI evidence.
- Founder: visibility flip after internal-docs review; `outfall-site` swap once
  live; 0.4.0 (Pi package, context export, tuned adapter, MCP) follows. No code
  changes pending; QA P0/P1/P2 closed.

## Approval

- Lead 2026-12-09/15: 0.3.0 scope/tag approvals (published then yanked).
- Lead 2026-12-16: directed Qwen4 eval; "yeah do this" to pre-public plan
  (tooling fixes, full eval/QA, bump/publish Apache-2.0, push).
- QA 2026-12-16: follow-up **SHIP** (`test-report.md`). Founder retains PyPI
  account/publisher fix, visibility flip, site launch, deploy verification.

## Gates
<!-- Four fixed rows. Update Decision, Date, and Evidence in place. Never add a row. -->

| Gate   | Decision | Date       | Evidence                                                            |
| ------ | -------- | ---------- | ------------------------------------------------------------------- |
| scope  | approved | 2026-12-09 | scope lock frozen: hybrid + proper worker; 0.4.0 out                |
| stack  | approved | 2026-12-16 | Python-only stack; ADR-002 Qwen4/vLLM pin; 1,131 tests              |
| deploy | pending  | 2026-12-16 | tag v0.3.1 pushed; verify green; PyPI publish 403 auth blocked      |
| ship   | approved | 2026-12-16 | QA follow-up SHIP; lead approved plan; commit 58783a0 tagged v0.3.1 |

## History
<!-- Newest first. Keep the newest 20. Rewrite this section; never append a second one. -->

- 2026-12-16: QA follow-up **SHIP**; commit `58783a0` + tag `v0.3.1` pushed;
  Actions verify green; PyPI publish 403 trusted publisher → founder handoff.
- 2026-12-16: initial QA NO-SHIP (private/local ASK + tool auto-ask crossed;
  crossed flag false) fixed + tests + docs; 1,131 tests.
- 2026-12-16: Qwen4 H100 measured — scorecard 87.5 % six-tool (n=32; bar n=96),
  258,793-token/8.95 s 256k needle, E2E + dossier + Pi PASS; forced-local 500
  fixed + live-rechecked; 0.3.1 candidate built.
- 2026-12-16: pi_demo extraction/verifier fixed; vLLM rank 1 / llama.cpp rank 2
  - auth probes; Modal runbook prepared; internal 0.3.0 build.
- 2026-12-15: 0.3.0 published (PyPI + GitHub, MIT) then yanked; engine
  relicensed Apache-2.0 for next release.
- 2026-12-14: escalation research — objective failure beats self-report; measure
  task success; warm-up A/B only.
- 2026-12-09: 0.3.0 scope frozen; `outfall_consult` at Outfall layer; QA SHIP.
- 2026-12-09: Pi prompt overlay; free-model E2E evidence; proper worker gate.
- 2026-12-08: ADR-001 worker stack; threat model; worker runbook; 0.3.0 Hybrid
  Beta; Songe evaluation; roadmap 0.4/0.5.
