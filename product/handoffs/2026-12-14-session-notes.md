# Session notes — 0.3.0 Hybrid Beta

**Date:** 2026-12-14. **One-line state:** the hybrid works end to end on real
providers; the measured worker scorecard and the release mechanics are what
remain.

## What is proven

| Area | Evidence |
|---|---|
| The consult route: `model: guide` on Chat, Responses and Anthropic | QA SHIP; `d4a6a3e`, `9a70012` |
| Private mode is a 400 before SSE, stream and non-stream, marker or `defaultPrivate` | QA re-check; tests |
| A guide crossing is reported as `guide · crossed`, not `worker` | `e91ae37` |
| The production package: LICENSE in wheel/sdist, public URLs, `twine check` | `83ddcc7`; `packaging/REPORT-0.3.0.md` |
| The Pi reference: Outfall-owned prompt, plan/implement modes, `guide` selectable | `pi-outfall` `f883d07` |
| The SubQ frontier works: guide 4.0 s, prepared receipt | live run |
| 128k+ context on the TokenLab worker: 129,964 tokens, exact needle | live run |
| The hybrid on Pi: tool turn, guide, delegate with receipts | `/tmp/opencode/prod-task-2` |
| Six-tool worker scorecard | 100 % (n=32), 8/8 seeds after fixture fixes; `packaging/SCORECARD-NOTES-2026-12-13.md` |

## What is weak

- **Worker quality**: `tool_result%` 66.7, `tool_absent%` 75, and the worker
  rarely consults the frontier on its own (1 of 4 real tasks).
- **The exact release worker** (Qwen3-Coder-30B-A3B on vLLM at 256k) is
  unmeasured: no GPU box.
- **Free/API workers** are rate-limited or at capacity (Groq 429/413,
  OpenRouter 402, TokenLab 503/429).

## Decisions

1. 0.3.0 is the **Hybrid Beta**; the learning/context-export/Pi-package/managed
   runners are 0.4.0.
2. The **worker is configured in Outfall's `local` block**; `local` is the trust
   boundary, not the machine. Pi only points at Outfall.
3. Pi is the **reference harness for this phase**, customized by extension, not
   forked. The consult lives at the **Outfall layer**, not in Pi.
4. The **tag moves if the worker gate moves**; no boundary-only release and no
   demo worker under the hybrid name.
5. The roadmap: 0.3.0 hybrid → 0.4–0.5 training/dataset/knowledge box →
   **decision model last, local only**.

## Escalation research (the hybrid's core problem)

Report: `docs/team/research/reliable-frontier-escalation.md`.

- The frontier sits behind a door only the **weakest signal** opens: the
  worker's own `DELEGATE`, a failed tool, a nudge, or the user's `guide`.
- **Outcome signals beat self-report**; two-model cascades are enough; deeper
  chains rarely help (118/135).
- **Package the brief** (failing output, plan, edit sites), not the transcript.
- **Warm-up priming** is unproven: A/B only. **Mention-triggered frontier calls**
  are rejected: invisible spend and an injection surface. An explicit command
  stays.
- Measure task success (pass@k, cost per solved task, escalation precision and
  recall), not successful tool calls.

## Open items

- GPU worker: scorecard, 256k, live hybrid E2E (A1–A4, A8, A11).
- Clean wheel + `USER-JOURNEY` §6 #1–#5.
- PyPI trusted publisher; site waitlist → demo; tag `v0.3.0`.
- The optional `worker.examples` priming A/B.
- `outfall_consult` at the Outfall layer: done (`router` injects it last, intercepts it, never relays it; 1,080 tests).
- `~/.pi` provider: add `guide` with `outfall connect pi` (keeps the base URL).

## Commands that matter

```bash
cd python
uv run pytest -q                 # 1,055 tests
uv run ruff check src tests tools
uv run mypy src
uv build && uvx twine check dist/*
uv run python tools/score_worker.py --base-url <worker> --model <id> \
  --gpu <gpu> --vllm <ver> --revision <sha> --max-model-len <n> --parser <p>
```

Knowledge graph: `graphify-out/` refreshed (`graphify update .`, 6,093 nodes,
13,524 edges, 275 communities; gitignored).
