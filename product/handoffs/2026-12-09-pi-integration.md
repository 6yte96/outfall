# Pi integration — the reference harness, customized

**Date:** 2026-12-09. **Owner:** Architect. **Decision:** Pi's **coding-agent CLI
is the harness**. Use it as the reference client and customize it with a Pi
extension plus the `models.json` provider Outfall already writes. Do not fork Pi
and do not rebuild its loop.

## Source

| | |
|---|---|
| Repository | `github.com/badlogic/pi-mono` (redirects to `earendil-works/pi`) |
| Commit | `10724db` |
| Coding-agent version | `1.8.0` in the source; `1.6.0` installed as `pi` |
| License | **MIT** |
| Clone | `/home/byte/Area_51/out-fall/pi-src` (outside the Outfall repo) |
| Extension | `/home/byte/Area_51/out-fall/pi-outfall` (MIT, external) |

The clone is not vendored into the product. Outfall stays pure Python; Pi stays
a separate Node program the user installs.

## What Pi actually is

- **`pi-ai`** — unified provider API, auth, models, streaming.
- **`pi-agent-core`** — the stateful agent loop, tool execution, event stream.
- **`pi-coding-agent`** — the CLI/TUI, built-in tools, sessions, extensions,
  RPC, and TypeScript SDK. It embeds `pi-agent-core`.

The CLI is not a thin front-end over a separate harness; it **is** the harness.
Building a new loop on `pi-agent-core` would duplicate the tools, sessions,
compaction and TUI that already work. Forking the CLI would carry all of that to
add four commands.

## The decision

| Option | Verdict |
|---|---|
| **Pi coding-agent CLI + extension + `models.json`** | **Chosen.** The harness is Pi; the Outfall surface is an extension; the provider is a config block. |
| Build a harness on `pi-agent-core` | Rejected: duplicates Pi's loop, tools, sessions and UI. |
| Fork the CLI | Rejected: maintenance and version drift for a surface the extension API covers. |
| A print-only wrapper | Rejected: loses the TUI, tool loop and session model that make Pi the reference. |

## The extension

`pi-outfall/index.ts` (single TypeScript file, no build; Pi loads it with jiti).

| Command | Behaviour |
|---|---|
| `/outfall` / `/outfall status` | `/api/status`: worker, gate, frontier, active model, private state |
| `/outfall-mode router\|local\|guide` | `pi.setModel()` on the Outfall model; refuses `guide` while private |
| `/outfall-private [on\|off]` | Toggles `x-outfall-private` on Outfall requests |
| `/outfall-crossings [limit]` | `/api/crossings`: prepared/result receipts, no payloads |
| `/outfall doctor` | Reachability and auth check |
| `/outfall dashboard` | The dashboard URL; never the token |
| **System prompt** | When the provider is Outfall, adds an `outfall` section + guidelines. It keeps Pi's `tools`/`rules`/`docs`; it does not set `customPrompt`, which would drop them. |

It reads the token from Pi's resolved provider auth, then
`OUTFALL_API_KEY`; it never prints it. It adds the private header only when the
active provider is `outfall`. It does not execute tools, rewrite the
conversation, or change Pi's core.

## Test evidence — 2026-12-09

1. **Load on the installed Pi 1.6.0:**
   ```
   pi --mode rpc --no-session -e ./index.ts
   {"type":"get_commands"}
   ```
   The response lists `outfall`, `outfall-mode`, `outfall-private`,
   `outfall-crossings`, all `source: "extension"`.
2. **Live gateway** (a temp config on `127.0.0.1:8787`, a temp
   `PI_CODING_AGENT_DIR`, `outfall connect pi` writing `router`, `local`,
   `guide`):
   - `/outfall-mode router` → `pi.setModel` succeeds; the footer becomes
     `outfall · router`.
   - `/outfall status` → the widget shows `Outfall · http://127.0.0.1:8787`,
     the worker (`test.gguf · error` because no worker was running), `gate: on`,
     `frontier: none`; the request was authenticated with the provider token.
   - `/outfall-crossings 5` → `no crossings recorded` (empty ledger, real fetch).
   - `/outfall-private on` → footer `outfall · router · private`.
   - `/outfall-mode guide` while private → the extension refuses with
     "guide is refused in private mode (400)"; no provider call.
   - `/outfall-private off` → normal.
   - With the gateway stopped, `/outfall status` reports
     `Outfall is not reachable at http://127.0.0.1:8787` — a clean error, no
     traceback.
3. **The temp provider** had `router`, `local`, `guide`; the user's current
   `~/.pi/agent/models.json` still has only `router`, `local` from an earlier
   connect. `/outfall-mode guide` will fail there until the provider is updated.
4. **System prompt overlay** (2026-12-09): on Pi 1.6.0 the system sections are
   `preamble, tools, rules, docs, skills, cwd, outfall`. The first attempt set
   `customPrompt` and dropped `tools`/`rules`/`docs`; the fix adds the section
   instead. See `product/handoffs/2026-12-09-groq-qwen3.8-27b.md`.

## Install

```bash
# 1. Register the extension (auto-discovery)
mkdir -p ~/.pi/agent/extensions
ln -sfn /home/byte/Area_51/out-fall/pi-outfall ~/.pi/agent/extensions/pi-outfall

# 2. Add/refresh the provider with the base URL you already use
outfall connect pi --url <your-gateway-base> --context 262144 \
  --pi-window 200000 --max-tokens 16384
```

`outfall connect pi` merges the provider block and preserves other providers.
It now writes `router`, `local`, **`guide`**. If the user's base URL is the
instabox tunnel, pass that URL; do not silently replace it with localhost.

## What Pi 1.6 vs 1.8 means

The extension uses APIs present in the installed 1.6.0: `registerCommand`,
`on("before_provider_headers")`, `on("model_select")`, `modelRegistry.find`,
`getProviderAuth`, `setModel`, `ui.setStatus`, `ui.setWidget`, `ui.notify`.
The source docs are 1.8.0. If an upstream release changes one of these, the
extension is a single file to update; no fork.

## Next

- Install the extension into `~/.pi/agent/extensions` and refresh the provider
  with the current base URL so `guide` is selectable.
- When the GPU worker is ready: one real tool turn, one `guide` consult, one
  `delegate`, and the receipt visible in `/outfall-crossings`.
- If Outfall needs a Pi core change later, upstream it; do not fork.
