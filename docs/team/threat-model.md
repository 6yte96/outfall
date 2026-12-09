# Threat model — 0.3.0 Hybrid Beta

**Date:** 2026-12-08. **Owner:** Architect. **Scope:** the hybrid worker, the
frontier crossing, the gateway and the dashboard. **Change note:** the beta runs
a 30B worker on a GPU host. If that host is rented, the worker's private context
leaves the operator's machine. That is a new trust boundary and it is stated
before the build, not discovered after.

## Assets

| Asset                                              | Why it matters                                                         |
| -------------------------------------------------- | ---------------------------------------------------------------------- |
| The conversation and tool history                  | The private task; the thing the gate exists to keep local.             |
| The worker's memory / lessons (0.4.0)              | The personalization layer; the user's context.                         |
| The delegation brief and guide request             | The only text that may cross; must be the worker's, not the harness's. |
| The crossing ledger and audit log                  | The receipt; a privacy claim without it is marketing.                  |
| Provider keys, the gateway token, the vLLM API key | A leaked key is an open door to the frontier or the worker host.       |
| The model and its revision                         | A swapped model changes behaviour and claims.                          |

## Trust boundaries

```
harness (Pi/opencode)  --1-->  Outfall gateway  --2-->  worker host (GPU)
                                      |
                                      +----3---->  frontier provider
```

1. **Harness → gateway.** The harness is trusted to send the task; it is not
   trusted to choose what crosses. Tools relay, never execute server-side.
2. **Gateway → worker host.** The worker sees the private task. If the host is
   remote, the host operator and the cloud are inside the boundary. This is the
   new boundary in 0.3.0.
3. **Gateway → frontier.** Only the brief/procedure, after generalise → redact →
   rescan → block, with a prepared ledger record written first.

## Deployment profiles

| Profile                      | Worker host                                                | Claim                                                              | Allowed                                                            |
| ---------------------------- | ---------------------------------------------------------- | ------------------------------------------------------------------ | ------------------------------------------------------------------ |
| **Owned**                    | A GPU box the operator owns (4090/5090/L40S)               | The worker and the task stay on the operator's machine.            | Real user data; the full local claim.                              |
| **Controlled rented**        | A dedicated 80 GB instance, single tenant, private network | The worker runs on a host the operator controls, not a vendor API. | Approved/synthetic data; destroy the disk after; DPA if real data. |
| **Shared / public endpoint** | A shared GPU or an unauthenticated vLLM port               | None.                                                              | **Not allowed.**                                                   |

## Threats and mitigations

| #   | Threat                                                                                 | Mitigation                                                                                                                                                          |
| --- | -------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| T1  | The rented worker host or cloud reads the conversation, tool results or memory.        | Dedicated host, no swap, encrypted ephemeral disk, private network, destroy after; real data only with a DPA; the page says "a host you control".                   |
| T2  | vLLM is exposed on a public port; anyone can use the model and read prompts.           | Bind `127.0.0.1`; reach it over SSH tunnel or Tailscale; `--api-key`; firewall deny 8000; never `0.0.0.0` on a public interface.                                    |
| T3  | A provider key or the gateway token leaks through logs, a URL or a screenshot.         | Keys only in env/config with `0600`; no `?token=`; vLLM `--disable-log-requests` after bring-up; masked dashboard responses.                                        |
| T4  | The frontier gets more than the brief: a harness turn, tool history or the whole task. | The worker authors the brief; `core/handover.py` refuses empty/whole-task/oversized handovers; the gate rescans; `model: local` and private mode disable crossings. |
| T5  | The ledger is unwritable, so a crossing happens without a receipt.                     | The prepared record is written before the provider call; an unwritable ledger blocks the crossing; the failure is an error event, not a silent pass.                |
| T6  | Prompt injection in a tool result or a document tells the worker to exfiltrate.        | The gate is deterministic and model-independent; tool schemas and arguments are scanned (0/4 leaks); the brief check is a floor, not a model judgement.             |
| T7  | The worker host logs the prompt (vLLM access logs, shell history, HF cache).           | `--disable-log-requests`, no shell echo of prompts, ephemeral disk, no core dumps, log retention zero.                                                              |
| T8  | A different model revision is served than the one measured.                            | Pin the HF revision `dcaee4d4...` and the vLLM image digest; the scorecard names both (R29).                                                                        |
| T9  | A tunnel or DNS path sends the worker traffic somewhere else.                          | SSH host-key pinning or Tailscale ACLs; verify the endpoint's `/v1/models` id; no public DNS name for the worker.                                                   |
| T10 | A shared GPU side channel leaks another tenant's data.                                 | Dedicated GPU, not shared; confidential-computing instances where available; otherwise synthetic data only.                                                         |

## What the gate covers — and what it does not

- **Covers:** the frontier crossing. The brief is generalised, redacted,
  rescanned and blocked if critical; the prepared record is written first; the
  provider sees only the brief.
- **Does not cover:** the worker host. A 30B worker on a rented GPU is not "on
  your laptop". The local-first claim is about *control*, not physical location.
- **Does not cover:** a compromised harness. The harness can send a task it
  should not; the gate limits what leaves, not what the worker is asked.

## Release-page wording (binding)

> The frontier gets the brief, never the conversation. The worker runs on a host
> you control — your own GPU, or a dedicated instance you rent. The privacy gate
> covers what leaves for the frontier; it does not make a shared or public
> worker host private.

## Residual risks

- A rented host is still someone else's hardware; a DPA and disk destruction are
  controls, not physics.
- A 24 GB fallback cannot hold 256k; the page must say 16–32k there.
- The 30-row fixture is small; report the 72-row and 18-seed numbers beside the
  bar so the claim is not a single lucky sample.
- The beta is single-operator; multi-user approval and policy are later.
