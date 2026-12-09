# What we found and what improved — 0.3.0 Hybrid Beta

**Date:** 2026-12-09. **Scope:** code, package, Pi, remote workers, free-model
E2E, FreeHand prompt study. **One line:** the product path is proven end to end;
the worker quality and 128k scale are the remaining gate, and the GPU is the
right next step.

## What we actually found

| # | Finding | Why it mattered |
|---|---|---|
| 1 | `guide` was not reachable from the base URL or Pi | The hybrid had only the delegate half in practice; `connect pi` listed `router, local`, not `guide` |
| 2 | Private + guide was inconsistent | Non-stream 400, stream 200 + SSE error frame, no-teacher 200 with an error-shaped body, and `privacy.defaultPrivate` bypassed the pre-check |
| 3 | The wheel was not production-grade | No `LICENSE` in the wheel or sdist, metadata linked the private GitHub repo and a missing changelog, the PyPI README said 1,014 tests and no `guide` |
| 4 | The Pi prompt rewrite had a trap | Setting `customPrompt` replaces Pi's whole prefix and drops `tools`, `rules`, `docs`; the first overlay lost the tool contract |
| 5 | The "remote worker" was already supported | It lives in Outfall's `local` block; `local` is the trust boundary, not the machine. Pi only points at Outfall |
| 6 | Groq was blocked by Cloudflare 1010 | The key was valid; the default httpx signature was rejected. A product UA fixed it |
| 7 | Free APIs cannot stand in for the GPU | OpenRouter/Groq free pools rate-limit; the exact Qwen target is paid (402); Groq rejects a 128k body (413); the tool-turn delegate fell back because the worker could not apply the borrowed plan |
| 8 | FreeHand's concision is a runtime description, not a rulebook | 202-word prompt, one `bash` tool, required human description, editable transcript, termination rule. The lesson is prompt discipline, not one-bash for Pi |

## What improved

| Area | Before | After | Evidence |
|---|---|---|---|
| **Hybrid code** | guide missing; private stream/body mismatches | guide on Chat/Responses/Anthropic; 400 before SSE for marker **and** `defaultPrivate`; no-teacher normal 200; catalog dedupe; adapter scores malformed args as a miss | QA SHIP; 1,037 code tests; `d4a6a3e` |
| **Package** | no license, private URLs, stale README | LICENSE in wheel/sdist (PEP 639), public URLs, README 1,040 + `guide`, `twine check` PASS, clean wheel and sdist, server smoke | `packaging/REPORT-0.3.0.md`; `83ddcc7` |
| **Pi** | guide not selectable; naive overlay dropped tools | 4 commands (`outfall`, `mode`, `private`, `crossings`); 140-word Outfall section; Pi sections `preamble, tools, rules, docs, skills, cwd, outfall` | extension `4e62620`; `f7fabac` |
| **Remote worker** | unclear where to configure; Groq 1010 | documented under `local`; native `openai` and protocol `completions` paths; UA fix; Groq simple/guide pass | `1c1cec0`; `78283dc` |
| **Evidence** | claims only | free E2E: tool turn, guide `ask` 168/168, delegate `delegation` 553/553 (~130 s); Pi prompt overlay; Groq Qwen3.8-27B simple 2.2 s, guide pass | `5655c13`; `6f8a97f`; `865b624` |
| **Prompt discipline** | Pi overlay 204 words (as long as FreeHand's whole prompt) | 140 words (142 rendered), tools preserved; worker prompt 235→169 sketch not applied | report + `4e62620` |

**Tests:** 1,014 → **1,041** passed; ruff and mypy strict clean.
**Artifacts:** wheel 410,742 B, sdist 359,164 B, `twine check` PASS.
**State:** `STATE OK`; `CONTRACT OK` (arch 6/6, attack 3/3).

## What did not improve — and why

- **The measured worker.** No GPU box, so no 30-row scorecard, no 256k proof,
  no real `qwen3_xml` tool calls, no live Pi hybrid E2E with the target.
- **128k.** Groq advertises 131k but rejects the request body with 413; the
  free pools rate-limit; the exact Qwen3.8-27B is paid. The Outfall side is
  configured for 131,072; the provider is the cap.
- **Tool-turn delegation.** The free worker could emit `DELEGATE` and the plan
  crossed with a receipt, but could not apply it as a tool call. That is the
  worker-quality gap the proper model/fine-tune exists to close.
- **Release mechanics.** PyPI is still 404, no `v0.3.0` tag, the site still
  has a waitlist. Those are human/publishing steps.
- **The user's Pi provider.** `~/.pi` still lists `router, local`; `guide`
  needs `outfall connect pi` with the current base URL.

## The commits

`d4a6a3e` hybrid code · `83ddcc7` package · `1284ba6` docs/Pi · `5655c13`
free E2E · `1c1cec0` UA fix · `6f8a97f` Groq/Pi docs · `78283dc` remote worker ·
`4e62620` concise Pi overlay · `865b624` FreeHand analysis.

## Bottom line

The **product path** — Pi → Outfall → worker, tools relayed, guide and delegate
through the gate with a prepared receipt, installable package — is proven.
The **worker** — the exact model, 128k, and applying a borrowed plan as a tool
call — is the last gate. Go GPU for the measured scorecard and the 128k E2E;
do not buy a second round of free-API tests to answer a question only the GPU
can answer.
