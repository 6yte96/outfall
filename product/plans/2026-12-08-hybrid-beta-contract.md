# 0.3.0 Hybrid Beta — capability contract

**Date:** 2026-12-08. **Owner:** Architect. **Status:** build contract for the
five-day sprint. One page; the builders do not guess.

## The decision

The first beta ships the **capability hybrid**, not the boundary alone:

- the worker answers first, with tools relayed to the harness;
- the frontier is reached two ways: **delegate** (the worker writes a brief, the
  frontier returns a plan/result) and **guide** (a harness asks for a procedure);
- both crossings go through the deterministic gate and write the prepared
  crossing record before the provider call;
- one base URL serves all three wire surfaces.

The Pi package, Songe, the context export and the managed mistral.rs/vLLM
runners are 0.4.0. They are not conditions of this tag.

## What already exists (do not rebuild)

| Piece | Where | State |
|---|---|---|
| delegate path | `core/router.py` `DELEGATE` handling | works, tested |
| teacher/guide path | `core/router.py` `_user_ask` → `_ask_help` | works via CLI `?ask` / `target {mode:"ask"}` |
| ask ledger record | `core/router.py` `kind="ask"` crossing | works |
| private mode | `gateway/openai.py` header + body marker | works |
| tool relay | `core/router.py` `_is_agentic` | works |
| three surfaces | `gateway/openai.py`, `responses.py`, `anthropic.py` | all call `resolve_model` |

## The one code change: `guide` as a model id

**Files:** `gateway/resolve.py`, `gateway/gateway.py`, one surface test.

1. `resolve_model`: before the provider loop, add
   `if lower in ("guide", "ask"): return TargetResolution(kind="ask")`.
   - Before the local and provider checks on purpose: neither a worker model id
     nor a provider named `guide` may shadow the capability.
   - `ask` is a hidden alias; the advertised id is `guide`.
2. `to_target`: `if r.kind == "ask": return {"mode": "ask"}`.
3. `/v1/models`: append `{"id": "guide", "provider": "outfall", "local": False}`
   so a harness picker can select it.
4. `cli/connect.py`: the Pi provider default becomes
   `["router", "local", "guide"]` and the label map gains
   `"guide": "Outfall guide (frontier consult)"`; update the test that pins the
   list.
5. No new header. `model: "guide"` is the single source of truth; a second
   header path would be a second contract. Header spelling is 0.4.0 if needed.

`_user_ask` already takes no tools (`_ask_help(task, [], ...)`) and returns the
teacher text with a `[teacher provider/model]` prefix; the OpenAI response
already carries the `outfall` route summary. Keep both: they are the receipt at
the edge.

## Precedence (pinned)

| `model` | Route |
|---|---|
| `router` / empty | worker first, auto-delegate |
| `local` / the worker's model id | worker only |
| `guide` / `ask` | teacher path, no tools, knowledge cache first |
| a provider name or `provider/model` | direct remote (gate still applies) |
| anything else | worker first (auto) |

## Failure paths (deny by default)

- **private + guide:** return **400**, message names the conflict
  (`private mode forbids the teacher path`). Do not silently serve knowledge;
  the user asked for no crossing.
- **guide + no provider:** existing behaviour stands — knowledge cache is
  consulted, then the text says no teacher is available. 200, `error` event.
  Listed as a limit on the release page, not hidden.
- **teacher timeout / provider error:** existing provider failover; the turn
  returns the router's error shape. The crossing record is already written;
  the audit shows the attempt.
- **ledger unwritable:** existing rule — the crossing is blocked. Do not add a
  bypass for guide.

## The worker gate (a release condition, not code)

The beta runs a real worker: **Qwen3-Coder-30B-A3B on vLLM**, configured through
the existing `local.provider: "openai"` host. No product code change; the
reference recipe and the scorecard are
`product/handoffs/2026-12-08-proper-worker-scorecard.md`.

- fixture: the 30 `six-tools` rows in `python/tools/data/worker_identity.jsonl`;
- adapter: add an `openai` provider to `tools/rewrite_dataset/evaluate.py` so the
  same rows score a vLLM worker's native tool calls (measurement only);
- bar: `six_tool_call%` **≥ 80**, `no_tool_needed%` / `tool_absent%`
  unregressed, decode tok/s **≥ 20×** the CPU baseline, 32k context on 24 GB
  (256k on 80 GB as a server capability);
- the number is published with its runtime (R29).

If the bar is missed, the hybrid still ships; the page carries the measured
number and the gap, never an invented multiplier.

## Acceptance (the release gate)

One test file, `tests/hybrid_surface_test.py`, plus one end-to-end run:

1. `POST /v1/chat/completions` `model: guide` with a fake teacher → 200, text
   carries `[teacher …]`, one `crossing_recorded` event, one `ask` row in the
   crossing ledger.
2. Same on `/v1/messages` (Anthropic shape) → identical route and ledger row.
3. `model: local` → worker only, no crossing record.
4. `model: guide` + `x-outfall-private: true` → 400, no provider call.
5. `model: guide` + no providers → knowledge path or the no-teacher message, no
   exception, 200.
6. `/v1/models` lists `guide`.
7. **E2E on the clean host:** Pi or opencode pointed at the base URL, on the
   proper worker; one real task; one delegate crossing and one guide crossing;
   `outfall crossings` shows both; dashboard agrees.

Tests 1–6 are hermetic (fake provider, respx). Test 7 needs the worker host and
is the D3 exit.

## What this contract does not license

- no memory layer in 0.3.0 (knowledge notes stay a cache; personalization is
  Songe, 0.4.0);
- no context export, AGENTS.md/skills loading, Pi package, Logits, or new
  runners;
- no new provider branch, no remote tool relay, no second learner;
- no scope beyond the one arm above. A failure fixes only what blocks the gate.

## One line

**`model: guide` on the existing base URL is the whole hybrid code gap; delegate
already ships. The bet is in the beta when both crossings work on one harness,
on a real worker, with one ledger.**
