# Freehand evaluation — license, security, fit

**Date:** 2026-12-07. **For:** the lead and the Solution Architect.
**Repo:** <https://github.com/microsoft/FreeHand> · **License:** MIT.

## Verdict

**Freehand is a strong external harness and a benchmark competitor, not the
reference client.** Use it in the G3 base-URL acceptance, in a container, with
the 30B worker. Keep Pi as the reference client for the full control surface.

The license is not the problem. The problems are the security model, the
maturity, and the fact that its benchmark win is with frontier models — not the
local worker.

## License and packaging

- **MIT**, `LICENSE` + `THIRD_PARTY_NOTICES.md`; Microsoft organization; Python.
- `requires-python >= 3.10`; stdlib-only runtime; installs via `uv`/PyPI
  (`freehand-ai`) or the shell installer.
- macOS and Linux; native Windows "coming soon"; WSL2 works.
- Python is a real advantage for the Outfall core: no second language for the
  harness, and it can point at the base URL with `--provider openai-chat
  --api-base`.

## What it is

- A harness built on one rule: a ~200-word runtime prompt, **one `bash` tool**,
  and the model manages its own context; a meter for context, cost and time.
- Interfaces: terminal, `freehand web`, desktop app (beta), ACP v1 for editors;
  sessions/resume, undo, model switching, cost/context display, HTML export.
- Providers: OpenAI, Anthropic, Copilot, Bedrock, Azure, Vertex, **any
  OpenAI-compatible Chat Completions** endpoint; Ollama/LM Studio/local servers.
- MCP servers supported, reached through the bash tool; no plugin/extension API
  beyond MCP and config/hooks.
- Alpha; created 2026-11-17; **4,088 stars**, 295 forks, 107 open issues, active;
  Microsoft Research/AgentOpt; paper arXiv:2612.02442.

## The performance claim — and its catch

Freehand reports the highest score and lowest cost across 11 settings (five
benchmarks, GPT-6-astra / Claude Opus 5.5 / Gemini 4 Carbon), beating Codex,
Claude Code, Gemini CLI, OpenCode, Pi, DeepSeek Harness and mini-swe-agent. The
paper and benchmark docs are in the repo.

**The catch is disclosed in the README:** with lower-tier models the order
reverses. On Terminal-Bench 4, Codex beats Freehand with GPT-6 Sol (34.9 vs
29.2), Claude Code with Sonnet 5.5 (41.6 vs 34.9), and DeepSeek Harness with
V4.1 Flash (28.9 vs 23.8). Freehand is built for frontier models; its approach
relies on the model making good decisions and managing its own context.

Outfall’s worker is a local 30B-class model, not a frontier model. The
benchmarks do not prove Freehand with the local worker, and the harness’s
model-managed context may conflict with the runtime’s worker prompt/memory
assembly. This must be tested, not assumed.

## Security — the main blocker for the reference role

- **No sandbox, no approval prompt.** The model’s commands run with the user’s
  permissions; nothing asks first. The README and `docs/security.md` say to use a
  container or VM for code you do not trust.
- Prompt injection from a repo/web page can steer the model; without a sandbox,
  the model can do anything the user’s shell can.
- Credentials are in `~/.freehand/auth.json` (0600); the trajectory and MCP
  results can contain secrets.
- ACP clients are trusted; MCP servers run as the user; no client approval is a
  boundary.
- No telemetry.

For Outfall, the remote crossing is still gated by the base URL/constitution/
ledger. But **local tool execution** — which is exactly where Freehand lives —
has no policy, no approval, no sandbox. The Pi reference client adds the
`tool_call` policy; Freehand does not. That is a direct conflict with the
“control what leaves the machine” bet, even though the remote calls are gated.

## Extensibility

- One bash tool; model-managed context; MCP; config/hooks.
- **No extension/plugin API** comparable to Pi’s; adding Outfall’s capability
  tools, approval UI and memory/receipt views would be a fork (or a wrapper via
  ACP), not a package.
- The web/desktop/ACP surfaces are complete, but they are Freehand’s UX, not
  Outfall’s control surface.

## How it fits Outfall

**As the G3 external harness (recommended).**

```
freehand --provider openai-chat \
  --api-base http://127.0.0.1:8787/v1 \
  --model router
```

- Freehand is a client of the base URL; the runtime runs the worker/hybrid, the
  gate/ledger, and the receipt. The one-bash loop is a good stress test for the
  universal path.
- Run it in a container/VM; the no-sandbox model is acceptable there.
- Compare it with OpenCode/Cline on the same task; the best external harness
  becomes the G3 acceptance.

**As the reference client (not recommended now).**

- It would need a fork for the capability tools/approval/memory views, on a
  three-week-old alpha, with no extension API.
- Its security defaults conflict with the control story; a container is a
  workaround, not the product.
- Pi remains the reference because its extension API lets us add the control
  surface without forking, and its package can be pinned.

**As a benchmark competitor.** Use Freehand as one arm in the model/runner
bake-off. Its paper and harness are useful evidence for the “model-managed
context” approach; compare it with Pi on the same local worker.

## The test that decides

1. Run Freehand in a container against the Outfall base URL with the 30B worker,
   model `router`, on one real coding task.
2. Run Pi against the same base URL/worker/task.
3. Compare: task success, tool choice, brief authorship, crossings, tokens,
   latency, and whether the worker can follow Freehand’s context-managed loop.
4. If Freehand wins with the local worker and the control layer can be added
   without a fork, revisit. Until then, it is the external harness, not the
   reference.

## Bottom line

- **License:** MIT, clean; no blocker.
- **Maturity:** alpha, three weeks old, Microsoft Research, 4k stars; not a base
  to fork for the product.
- **Security:** no sandbox/no approvals; must run in a container; conflicts with
  the control bet as a reference client.
- **Model fit:** frontier-model benchmarks; local 30B untested; the lower-tier
  reversal is disclosed.
- **Integration:** excellent base-URL client; Python; OpenAI-compatible; use it
  for G3 and the bake-off, not as the reference.

## Sources

- Repo: <https://github.com/microsoft/FreeHand>
- README, `docs/security.md`, `docs/usage.md`, `docs/config.md`, `pyproject.toml`
- Paper: <https://arxiv.org/abs/2612.02442>
- GitHub API: MIT, Python, 4,088 stars, created 2026-11-17, pushed 2026-12-06.
