---
type: plan
stage: approved
created: 2026-12-08
description: Task graph for the 0.3.0 Hybrid Beta — the guide route, the proper worker, the scorecard, the hybrid E2E, and the release.
tags:
- 0.3.0
- hybrid
- worker
- vllm
- release
generated:
  by: agent:architect
  at: 2026-12-08T00:00:00Z
---

# Plan — 0.3.0 Hybrid Beta

**Target:** Dec 12. **Go/no-go:** Dec 11. **Freeze:** no component outside this
graph. The box is the lead's; the code and the measurement are ours.

## Critical path

`GPU host arrives → vLLM bring-up → scorecard → hybrid E2E → QA → tag`

The guide route, the eval adapter and the site handoff run in parallel; they do
not wait for the box.

## Backend half (`python/src/outfall/`, `python/tools/`)

| ID       | Task                                                                                                                                                                   | Files                                                                                                                    | Depends    | Exit                                                                                                        |
| -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------ | ---------- | ----------------------------------------------------------------------------------------------------------- |
| **BE-1** | `guide` as a model id: one `TargetResolution(kind="ask")`, one `to_target` arm, one `/v1/models` entry, `connect pi` includes `guide`, one surface test per wire shape | `gateway/resolve.py`, `gateway/gateway.py`, `cli/connect.py`, `tests/hybrid_surface_test.py`, `tests/connect_pi_test.py` | —          | `model: guide` reaches the teacher on Chat/Responses/Anthropic; Pi lists/selects `guide`; private+guide 400 |
| **BE-2** | Proper-worker config + reference recipe: `local.provider: "openai"`, `modelPath`, `nCtx`, `baseUrl`, `apiKey`; verify a native tool call and a delegate turn           | config + runbook; no product code                                                                                        | box        | worker answers with a native call; `outfall status` shows it ready                                          |
| **BE-3** | Eval adapter: `openai` provider in the evaluator, native `tool_calls` → the scorer's protocol text, latency/tokens captured                                            | `tools/rewrite_dataset/evaluate.py`                                                                                      | —          | 30-row arm runs against vLLM; fake-server unit test green                                                   |
| **BE-4** | Hybrid E2E + failure paths: delegate and guide on one harness; ledger; private; no provider; killed vLLM                                                               | router/gateway only if a bug blocks                                                                                      | BE-1, BE-2 | one delegate crossing + one guide crossing; receipt; no 500                                                 |

## Frontend half (dashboard + site handoff)

| ID       | Task                                                                                                                        | Files                                             | Depends   | Exit                                                               |
| -------- | --------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- | --------- | ------------------------------------------------------------------ |
| **FE-1** | Worker card tells the truth: served model id, `nCtx` (262144 or the 24 GB value), route summary; no new view, no build step | `gateway/site/app.js`, `index.html`, `styles.css` | BE-2      | dashboard matches `/api/status` and the scorecard                  |
| **FE-2** | Site swap: waitlist down, the measured worker number with its runtime, "a host you control" wording, the three non-promises | `outfall-site` (separate repo)                    | scorecard | staging page green; no 37.5 claim unless it is the measured number |

## QA / DevOps

| ID        | Task                                                                         | Depends        | Exit                                  |
| --------- | ---------------------------------------------------------------------------- | -------------- | ------------------------------------- |
| **QA-1**  | Hermetic: 1,014 + guide surface + adapter unit; ruff/mypy                    | BE-1, BE-3     | green on the release commit           |
| **QA-2**  | Live: scorecard, 200k needle, hybrid E2E, private/no-provider, §6            | box, BE-2      | verdict with runtime and raw JSON     |
| **OPS-1** | Worker runbook: provider spec, checks, Docker, model pin, teardown           | —              | the box lands and is serving in < 2 h |
| **OPS-2** | Release: PyPI publisher, wheel, tag, GitHub release, site, Homebrew if ready | QA-2, go/no-go | 0.3.0 public                          |

## Day exits

| Day    | Exit                                                                                  |
| ------ | ------------------------------------------------------------------------------------- |
| **D0** | BE-1 and BE-3 merged; runbook and provider spec ready; baseline recorded; box ordered |
| **D1** | Box serving; BE-2 green; arm 2 scored                                                 |
| **D2** | Arm 3 + 256k/32k context; scorecard green or the gap named                            |
| **D3** | BE-4: hybrid E2E on Pi/opencode; receipt                                              |
| **D4** | QA-1/QA-2; FE-1/FE-2; go/no-go                                                        |
| **D5** | OPS-2: tag, PyPI, page, post                                                          |

## Explicitly out

Pi package, Songe, context export, managed runner UI, Logits, a fine-tuned
adapter, MCP, vision, multi-user, hosted. They are 0.4.0, not a reason to move
this tag.
