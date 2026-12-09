# 0.3.0 — architecture and implementation plan

**Date:** 2026-12-09. **Owner:** Architect. **Scope:** the frozen 0.3.0 Hybrid
Beta (`product/releases/2026-12-08-0.3.0-lock.md`). **Rule:** two code shots and
one independent verification; no new components, no new dependencies.

## 0. Inspection — what is actually here

| Item | State |
|---|---|
| Branch / HEAD | `release/0.3.0` / `097d4fe` |
| Version | `0.3.0`, Python >= 3.12 |
| Tests | 1,014 green (2026-12-08, 59.5 s); ruff + mypy strict clean |
| Wheel | builds; clean-venv install; `outfall --help`; version 0.3.0 |
| `guide` route | **missing**: `resolve.py` has no `ask` kind; `/v1/models` has no `guide`; `connect pi` writes `router`, `local` only |
| Private + guide | the router's ask dispatch already checks `private`, but returns a normal completion through `_stay`, not the contract's 400 |
| Eval adapter | **missing**: the evaluator has `completions`, `ollama`, `ollama-raw`; no `openai` |
| Worker | proper worker not measured; box not here; the scorecard is a release gate |
| Release | PyPI 404; no `v0.3.0` tag; site waitlist live |

The two code gaps are small and isolated. Everything else is release execution
or the worker box.

## 1. Target architecture (unchanged)

```
harness (Pi / opencode / any OpenAI or Anthropic client)
  → Outfall gateway: /v1/chat/completions, /v1/responses, /v1/messages
      → gateway/resolve.py: model id → target
          router / local / provider  (existing)
          guide → {mode: "ask"}      (Shot 1)
      → core/router.py
          worker-first: local worker, tools relayed
          delegate:  worker writes a brief → gate → ledger → frontier plan
          guide:     teacher procedure    → gate → ledger → frontier answer
      → privacy/: generalise → redact → rescan → block
      → privacy/crossing.py: prepared record BEFORE the call
  → worker host: vLLM + Qwen3-Coder-30B-A3B (config only, no product code)
```

The boundary and the ledger are already built. Shot 1 exposes the existing
teacher path to a harness; it does not build a new path. Shot 2 makes the worker
measurable; it does not touch the product runtime.

## 2. Shot 1 — BE-1: `guide` end to end

### 2.1 `gateway/resolve.py`

Add an `ask` kind, checked **after** the empty/`router` case and **before** the
local and provider checks:

```python
if lower in ("guide", "ask"):
    return TargetResolution(kind="ask")
```

Why before: neither a worker model id nor a provider named `guide` may shadow the
capability. `ask` is a hidden alias; the advertised id is `guide`.

In `to_target`:

```python
if r.kind == "ask":
    return {"mode": "ask"}
```

No header. `model: "guide"` is the single source of truth.

### 2.2 `gateway/gateway.py`

`model_catalog()` gains one entry after `router`:

```python
out.append({"id": "guide", "provider": "outfall", "local": False})
```

This is what `/v1/models` serves; a harness picker can select it.

### 2.3 `core/router.py`

The ask dispatch already checks `private`. Replace the `_stay(...)` return for
the **ask** branch with a 400 `ChatResult`:

```python
if private:
    return ChatResult(
        text="private mode forbids the teacher path",
        events=events,
        cost_tracker=self.cost_tracker,
        status=400,
        task_id=task_id,
        private=True,
    )
```

Do **not** change the delegate branch's `_stay`; a refused delegation is a
product outcome, a private guide request is an invalid request. No provider call,
no ledger row. The gateway already maps `result.status` to the HTTP status.

### 2.4 `cli/connect.py`

The Pi provider default becomes:

```python
models=models or ["router", "local", "guide"]
```

and the label map gains:

```python
"guide": "Outfall guide (frontier consult)",
```

Keep `provider_block`'s own default (`("router",)`) for callers that pass
nothing; only the CLI default changes. The existing explicit `--model` test is
unaffected.

### 2.5 Tests

**New `tests/hybrid_surface_test.py`** (hermetic, no network):

1. `resolve_model("guide", router)` → `kind == "ask"`; `to_target` →
   `{"mode": "ask"}`; same for `"ask"`.
2. `/v1/models` includes `guide`.
3. `model: "guide"` on `/v1/chat/completions` with a `FakeRemote` teacher →
   200; text starts with `[teacher …]`; one `ask` ledger row; an `ask_sent`
   event.
4. `x-outfall-private: true` + `model: "guide"` → **400**, no provider call, no
   ledger row. Test **both stream and non-stream**; a stream must return the 400
   as JSON before SSE starts, not a 200 with an error frame.
5. Same `guide` route on `/v1/messages` (Anthropic shape) **and**
   `/v1/responses` (OpenAI Responses shape; `input`, message item).
6. `model: "local"` still routes worker-only.
7. No teacher: `model: "guide"` with a provider but no teacher target →
   200 with the message as **normal completion content**, not an error-shaped
   body.

Use the existing `_start` / `_post` pattern from `harness_surface_test.py` and
the `_teacher_cfg` pattern from `ask_test.py` (provider + `teacher.targets`).
Do not duplicate the router's teacher round-trip test; it already exists in
`ask_test.py::test_user_ask_round_trip_writes_knowledge`.

**`tests/connect_pi_test.py`**: add a test that calls `connect.main` with no
`--model` and asserts the provider lists `["router", "local", "guide"]`. Keep
the explicit-list test as is.

### 2.6 Acceptance

```bash
cd python
uv run pytest tests/hybrid_surface_test.py tests/connect_pi_test.py -q
uv run pytest -q
uv run ruff check src tests
uv run mypy src
```

Pass: new tests green; 1,014 + new green; ruff/mypy clean; no unrelated diff.

## 3. Shot 2 — BE-3: the OpenAI eval adapter

### 3.1 Row selection

The six-tool rows carry `messages`, `tools` **and** a rendered `prompt`; the
existing `_select_rows(rendered=False)` would exclude them. Add a chat selector
that keeps rows with `messages` and `tools`, regardless of `prompt`.

### 3.2 `run_openai`

```python
def run_openai(dataset, model, base_url, api_key, limit=None, kinds=None,
               required=False):
    rows = _select_chat_rows(dataset, kinds, limit)
    for row in rows:
        body = {
            "model": model,
            "messages": row["messages"],
            "tools": row["tools"],
            "tool_choice": "required" if required and row["kind"] == "tool_call" else "auto",
            "parallel_tool_calls": False,
            "temperature": 0.0,
            "max_tokens": 400,
        }
        resp = client.post(f"{base_url}/chat/completions", json=body,
                           headers={"Authorization": f"Bearer {api_key}"})
        msg = resp.json()["choices"][0]["message"]
        text = _tool_calls_as_text(msg) or (msg.get("content") or "")
        results.append(score_row(row, _extract(text)))
```

`_tool_calls_as_text` converts native calls to the protocol payload the scorer
parses:

```python
calls = msg.get("tool_calls") or []
if not calls:
    return ""
payload = [
    {"name": c["function"]["name"],
     "arguments": json.loads(c["function"]["arguments"] or "{}")}
    for c in calls
]
return json.dumps(payload, ensure_ascii=False)
```

The parser accepts a bare JSON array as the whole reply. Do not add tags.

### 3.3 CLI

`--provider` gains `openai`; `--api-key`; `--required` (constrained arm, applied
only to `tool_call` rows); `--out` already exists. The `openai` default base URL
is `http://127.0.0.1:8000/v1`. Record `usage.prompt_tokens`,
`usage.completion_tokens` and wall time in the row output; the scorecard uses
those for tok/s. TTFT is the separate probe in the worker runbook §7 — do not
add streaming to the evaluator for this shot.

### 3.4 Test

A fake HTTP server (`httpx.MockTransport` or `respx`) returns one native
`tool_calls` response and one prose response; assert the scorer sees the right
tool/arguments and prose stays prose. No network, no GPU.

### 3.5 Acceptance

```bash
cd python
uv run pytest tests/rewrite_dataset_test.py -q   # or the new test file
uv run pytest -q
uv run ruff check tools tests
uv run mypy src
```

Pass: the adapter unit test green; the full suite green; no product runtime diff.

## 4. Shot 3 — independent verification

A fresh **QA** child, not the implementer:

- read the scope lock, this plan, `contracts.md`, `test-plan.md`;
- run the hermetic suite, ruff, mypy;
- inspect the diff for scope creep;
- run the Pi config and assert `guide`;
- verify the 400 private path, the ledger row, the `/v1/models` entry;
- verify the evaluator adapter with the fake server;
- report **SHIP / NO-SHIP** per gate, with commands and outputs. No builder
  summary is trusted.

## 5. Out of scope for the code shots

The worker box, the scorecard live run, PyPI, the site, the release notes. Those
are release execution, not code. They gate the tag; they do not change this plan.

## 6. Verification matrix

| Gate | Command | Pass |
|---|---|---|
| `guide` resolves | `pytest tests/hybrid_surface_test.py` | `ask` kind; models entry |
| private + guide | same | 400; no provider call |
| Pi lists guide | `pytest tests/connect_pi_test.py` | `router, local, guide` |
| full suite | `pytest -q` | 1,014 + new green |
| types/lint | `ruff`, `mypy` | clean |
| adapter | adapter test + fake server | native call scored; prose prose |
| live worker | runbook | scorecard, hybrid E2E (box) |

## 7. Risks and mitigations

- **Private 400 vs 200:** the existing ask branch returns `_stay` (200). The
  contract says 400. Change only the ask branch; keep the delegate branch.
  Test non-stream and stream if the gateway supports it.
- **Provider named `guide`:** the new check comes first, intentionally. Add a
  test with a provider named `guide` if cheap.
- **Pi default list:** the explicit `--model` test must still pass; add a
  separate default test.
- **Adapter row selection:** do not use `_select_rows(rendered=False)`; the
  six-tool rows carry a rendered prompt. Select on `messages` + `tools`.
- **Native call shape:** the scorer wants the protocol payload
  `[{"name":…,"arguments":…}]`; convert arguments to objects, not strings.
- **No GPU:** Shot 2 is verified with a fake server. The live scorecard waits
  for the box.

## 8. Model protocol for the shots

- **Shot 1:** `opencode-go/subq-savant-1.4-free` (standard offering). Evaluate on
  the acceptance bar: tests green, no unrelated diff, contract met.
- **Shot 2:** same model if Shot 1 holds; otherwise the default builder model.
- **Shot 3:** the QA agent in a fresh context; do not set the free model for
  judgment.

## 9. Rollback

Both shots are isolated: `resolve.py`, `gateway.py`, `router.py` (one branch),
`connect.py`, `evaluate.py`, plus tests. Revert the files; no migration, no
state, no config change. The release branch stays releasable at `097d4fe`.

## 10. Done

`guide` is selectable from `/v1/models` and Pi; private + guide is 400; the
evaluator can score a vLLM worker; the full suite, ruff and mypy are green; an
independent QA verdict names each gate. The worker scorecard and the tag are
separate release gates.

## 11. Implementation status — 2026-12-09

- **Shot 1 (BE-1) complete.** Files: `gateway/resolve.py`, `gateway/gateway.py`,
  `core/router.py`, `cli/connect.py`, `tests/connect_pi_test.py`,
  `tests/hybrid_surface_test.py` (new). Architect rerun: 22 targeted, **1,021**
  full, ruff clean, mypy clean.
- **Shot 2 (BE-3) complete.** Files: `tools/rewrite_dataset/evaluate.py`,
  `tests/evaluate_openai_test.py` (new), `tests/hybrid_surface_test.py`
  (Responses case). Architect rerun: 26 targeted, **1,025** full, ruff clean,
  mypy clean.
- **Shot 3 (QA) returned SHIP** with no P0/P1 and two P2s / two P3s. The
  follow-up closed them: marker **and** `privacy.defaultPrivate`, stream and
  non-stream, are 400 before SSE; no-teacher is a normal 200 completion; the
  catalog dedupes; malformed native arguments score as a miss. Architect rerun:
  **1,037** full, ruff clean, mypy clean. QA re-check is the open item.
- The code scope is the gateway/router/CLI/evaluator files and their tests. The
  docs changes in the working tree predate the shots and are not part of the
  code verdict.

## 12. QA follow-up — the P2s before the tag

QA returned **SHIP** on the code shots with no P0/P1, and four non-blocking
findings. The two P2s are contract mismatches; fix them before the tag, not
after.

### P2-1 — streaming private + guide must be 400

The non-stream path is 400; a `stream: true` request currently gets 200 with an
SSE error frame. Fix: after the gateway has resolved `target` and parsed
`private`, and **before** the non-stream branch or the SSE generator, return the
surface's JSON 400 when `private and target.get("mode") == "ask"`. Do it on
Chat, Responses and Anthropic. Include the config-level
`privacy.defaultPrivate`: the effective private is `requested or
router.default_private`, the same rule the router applies. A small shared helper in `gateway/util.py` keeps
the message in one place. The router's own 400 stays for direct
`chat_messages` calls.

Tests: `stream: true` + the private marker + `model: "guide"` on all three
surfaces → 400 JSON, no provider call, no ledger row. Keep the non-stream tests.

### P2-2 — no-teacher guide is a normal 200 completion

The no-teacher path returns HTTP 200 with an error-shaped body because it emits
an `error` event. Fix: when no teacher chain exists, emit a **`fallback`** event
and return the message as normal completion text with `status=200`. A teacher
chain that was tried and failed keeps the `error` event and the 500 shape.

Tests: `model: "guide"` with a provider but no teacher target → 200, the message
is in `choices[0].message.content`, no error body, 0 provider calls, 0 ledger
rows. The existing `ask_test` no-teacher case still passes.

### P3s (cheap, do them in the same shot)

- Dedupe `model_catalog` by id, first occurrence wins, so a worker/provider
  literally named `guide` cannot duplicate the capability in `/v1/models`.
- `_tool_calls_as_text`: a malformed native `arguments` string is a scored miss,
  not an aborted eval. Catch the JSON error and return an invalid-call text; add
  a test.

### Acceptance for the follow-up

```bash
cd python
uv run pytest tests/hybrid_surface_test.py tests/connect_pi_test.py tests/evaluate_openai_test.py -q
uv run pytest -q
uv run ruff check src tests tools
uv run mypy src
```

Then a QA re-check of the two P2s and the full suite; update
`docs/team/test-report.md` with the follow-up status.
