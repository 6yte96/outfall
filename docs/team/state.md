---
type: tracker
description: Current run state, phase, decisions, files, risks, and next role.
generated:
  by: agent:architect
  at: 2026-12-17T00:00:00Z
---

# Run State

## Goal

- **0.3.1 done** (Apache-2.0 + measured Qwen4 cloud worker) via GitHub release;
  PyPI channel residual. Build **0.4.0**: slice A base URL + harness conformance
  (ADR-004), slice B general Knowledge Box/own learning wheel (ADR-003; no
  Songe). Public launch within 24 h.

## Phase

- **0.3.1 released 2026-12-17 via GitHub release `v0.3.1`** (tag `58783a0`) with
  verified wheel/sdist assets; QA SHIP; PyPI fails 403 trusted publisher
  (founder fix). **0.4.0 started** on `release/0.4.0`: slice A base URL
  onboarding + harness conformance now; Knowledge Box slice B. Repo private;
  visibility/site swap founder-owned; default branch is release/0.3.0.

## Decisions

- 2026-12-06/09: owned agent (worker+boundary+receipts); base URL first; 0.3.0
  scope frozen; consult at Outfall layer.
- 2026-12-15: 0.3.0 published (MIT) then yanked; engine relicensed Apache-2.0.
- 2026-12-16: **vLLM rank 1** (`openai`, servers/cloud GPU); **llama.cpp rank
  2** (`completions`, laptops/local); Ollama stays init compat host; probes send
  `local.apiKey`.
- 2026-12-16: measured worker `Qwen/Qwen4-35B-A3B-FP8` rev `96ea0a85…`, 1× H100
  80 GB, image `63a160…`, vLLM `0.1.dev26393+gf247de72b`, `qwen4` parsers,
  `nvfp4`, served 262,144; Modal Proxy Token auth (ADR-002 supersedes ADR-001
  pin).
- 2026-12-16: `model: "local"` prose `DELEGATE` → one nudge then normal 200 +
  `fallback`, never 500/crossing; private/local `ASK` and tool auto-ask never
  reach teacher/sanitizer/provider or ledger; auto-ask/relay report
  `crossed=True` on real teacher calls; QA P0/P1/P2 closed.
- 2026-12-16: demo tooling fixed (Markdown/JSON extraction; verifier counts real
  tests); version **0.3.1** Apache-2.0; tag `v0.3.1`.
- 2026-12-17: own learning wheel + **Knowledge Box** (Facts/Procedures/Episodes/
  Packs/adapters; no Songe; ADR-003) after **base URL + harness conformance**
  (Pi optional; Certified/Recipe/Gap; ADR-004): 0.4.0 slice A base URL/harness,
  slice B Knowledge Box; 0.5.0 adapters.
- 2026-12-17: 0.3.1 released via GitHub release assets while PyPI trusted-
  publisher auth is repaired; no tag wait.

## Constraints

- No public worker port; Proxy Token auth only (never `--unauthenticated`); no
  shared GPU; hired host = trust boundary; synthetic/approved data; weights only
  in volumes; stop app/token/secrets. Pins: Qwen4 rev `96ea0a85…`, image
  `sha256:63a160…`, vLLM `0.1.dev26393+gf247de72b`, `qwen4`, `nvfp4`, 262,144 on
  80 GB.
- Single operator/process/file state; no tuned adapter, MCP, multi-user, vision,
  hosted service, price/savings claim; guide invoked, bounded auto-ask only.
- No secrets in repo/logs/evidence; repo private until founder review of
  internal docs/untracked notes.
- Base URL is the product surface; no harness forks/branches; no Pi requirement;
  no "works with X" before Certified (fixture + recipe + live evidence).

## Changed

- 2026-12-17 release close: GitHub release `v0.3.1` with tag-workflow assets
  (wheel `87c1d35b…`, sdist `ff6d0aa6…`); clean-venv install verified (0.3.1,
  Apache-2.0). Release notes/STATUS/README/release doc/handoff updated. 0.4.0
  branch: version bump + base URL onboarding helper/startup output + tests.
- 2026-12-17 direction: ADR-003/004 + task graphs; README base URL quickstart;
  HARNESS-ARCHITECTURE matrix Certified/Recipe/Gap; Songe evaluation superseded.
- 2026-12-16 `58783a0` + tag `v0.3.1`: router local/private ASK guards +
  crossing flag; regression tests + `demo_tooling_test.py`;
  `agent_loop.py`/`pi_demo.sh`;
  runbook/ADR-002/runbook/contracts/STATUS/README/WHAT-IS-OUTFALL; Qwen4
  scorecards + evidence; QA report.
- Earlier 2026-12-16 pre-tag: vLLM runner + engine placement + auth probes
  (through `c476e0f`); Modal runbook.

## Tests

- **1,136 pytest passed**; ruff/mypy strict clean; `uv lock --check`;
  `twine check` PASS; clean-venv wheel+sdist smoke pass; Apache-2.0/0.3.1;
  GitHub release asset download + clean-venv install verified 2026-12-17.
- Qwen4 scorecard baseline=`--required` (96 rows; 72 six-tools):
  `six_tool_call%` **87.5** (n=32; bar ≥80), `structured_call%` 100 (44),
  `no_tool_needed%` 100 (24), `tool_absent%` 100 (4), `overall%` 75.0 (96),
  `held_out_overall%` 100 (32); 155.3 tok/s.
- 256k proof: **258,793 prompt tokens**, 13 completion, **8.95 s**, needle
  `ORANGE-7-DELTA-9421`; served `max_model_len` 262,144.
- E2E 8 turns (turn 4 forced-local 500 fixed; live recheck earlier wheel
  `0542c3c2…`: 200 non-stream/stream/private, crossed false, 0 crossings/audit/
  remote calls) + dossier 200/128.5 s/`**Worker's read**` + Pi 1 passed;
  crossings CLI=API; cleanup verified; metered $5.72, billed $0.00.
- QA follow-up 2026-12-16 **SHIP**; no open P0/P1/P2. Workflow `49868810277`
  verify green, PyPI publish 403 twice; GitHub release is working channel.

## Risks

- PyPI blocked until founder restores trusted publisher (owner `6yte96`, repo
  `outfall`, workflow `release.yml`, environment `pypi`) or token; rerun
  `49868810277 --failed`; verify clean install. GitHub release assets work once
  repo is public.
- Repo private; internal `product/` + `docs/team/` + untracked notes need review
  before public flip; `outfall-site` swap open; default branch is still `master`
  — point at release/0.3.0 before launch.
- Rented worker trust boundary; retained Modal volumes (public weights only); no
  tuned adapter; Qwen4 FP8 needs 80 GB H100/H200; 256k = served 262,144, not 1M.
- 0.3.0 yanked; no non-yanked PyPI release until 0.3.1 publishes. 0.4.0 must
  keep boundary/private/local invariants and base URL/harness scope first.

## Next

- Founder (24 h): restore PyPI publisher/token + rerun publish; review internal
  docs; flip repo visibility; set default branch to release line; apply site
  swap.
- Lead/DevOps: verify `pip install outfall==0.3.1` after PyPI green; GitHub
  release `v0.3.1` already live with assets.
- 0.4.0 now (branch `release/0.4.0`): version **0.4.0**; BE-H1 started — base
  URL onboarding helper `gateway/onboarding.py` + startup output (OpenAI Chat/
  Responses, Anthropic, models, capabilities, matrix; Pi optional) + tests;
  1,136 tests. Next: dashboard Connect-a-harness panel, conformance fixtures/
  Certified rows, then slice B Knowledge Box. No Songe dependency.

## Approval

- Lead 2026-12-09/15: 0.3.0 scope/tag approvals (published then yanked).
- Lead 2026-12-16: directed Qwen4 eval; "yeah do this" to pre-public plan.
- QA 2026-12-16: follow-up **SHIP** (`test-report.md`).
- Lead 2026-12-17: "put 0.3.1 ready to done and start working on next version;
  going public in next 24 h"; ADR-004/003 directions. Founder retains PyPI fix,
  visibility/site.

## Gates
<!-- Four fixed rows. Update Decision, Date, and Evidence in place. Never add a row. -->

| Gate   | Decision | Date       | Evidence                                                           |
| ------ | -------- | ---------- | ------------------------------------------------------------------ |
| scope  | approved | 2026-12-09 | scope lock frozen: hybrid + proper worker; 0.4.0 out               |
| stack  | approved | 2026-12-16 | Python-only stack; ADR-002 Qwen4/vLLM pin; ADR-003/004 direction   |
| deploy | approved | 2026-12-17 | GitHub release v0.3.1 assets; clean install verified; PyPI pending |
| ship   | approved | 2026-12-17 | QA SHIP; lead launch direction; release v0.3.1 live on GitHub      |

## History
<!-- Newest first. Keep the newest 20. Rewrite this section; never append a second one. -->

- 2026-12-17: **0.3.1 done** — GitHub release `v0.3.1` assets (wheel/sdist)
  clean-install verified; PyPI 403 pending. Started **0.4.0** (base URL/harness
  slice A, Knowledge Box slice B; no Songe); public launch in 24 h.
- 2026-12-17: ADR-004 base URL first/harness matrix; ADR-003 own wheel/
  Knowledge Box; README base URL quickstart.
- 2026-12-16: initial QA NO-SHIP (private/local ASK/auto-ask crossed) fixed +
  tests; 1,136 tests; Qwen4 87.5 %/256k 258,793-token/8.95 s evidence; 0.3.1
  candidate built.
