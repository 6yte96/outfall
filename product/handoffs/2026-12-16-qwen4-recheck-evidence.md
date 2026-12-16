# Outfall 0.3.1 — live re-verification of `model: "local"` fix (Qwen4 on Modal)

Date: 2026-12-16 (UTC). Scope: focused live check on retained Qwen4 Modal volumes; no repo files written.

## Verdict: PASS

The prior failing case (E2E turn 4: `model:"local"` prose DELEGATE-triggering prompt returning HTTP 500
`Worker could not answer directly.`) now returns **HTTP 200** with a normal local worker completion,
`outfall.route=worker`, `crossed=false`, and zero crossings/audit rows. Streaming, private-header,
and trivial local controls also pass.

## Deployment facts

- Modal profile/workspace: `enigma-deb392`.
- App: `outfall-worker` — `ap-u7IFKtXeehvWy6vLtgChxc`; Server `Server` — `fu-V4IVKERdgXBedK3Kn6Pd7Q`.
- Server URL: `https://enigma-deb392--outfall-worker-server.us-east.modal.direct`.
- GPU/region: 1x H100 80GB, `us-east`, CPU 8, memory 65536 MiB; startup timeout 2400 s,
  scaledown window 900 s, `min_containers=1`.
- Image digest: `docker.io/vllm/vllm-openai@sha256:63a160daa7b2c7eac713d2097c6d84d52d4ccf9a935788acdd610a563d39d286`
  (Modal image ID `im-ZKSWg5OyKpkExAWs9Kj1xr`).
- Volumes (retained): `outfall-qwen4-hf:/root/.cache/huggingface`,
  `outfall-qwen4-vllm:/root/.cache/vllm`.
- Model: `Qwen/Qwen4-35B-A3B-FP8`, revision `96ea0a8503cae69ab63ba4710bce595e50d2998e`,
  served name `qwen4-35b-a3b`; `/v1/models` reports `id=qwen4-35b-a3b`, `owned_by=vllm-frontend-rs`,
  `max_model_len=262144`. Logs show GPU KV cache 3,767,905 tokens, 14.37x at 262,144.
- Auth: fresh Modal Proxy Token (`wk-<redacted-token-id>`, allowed on `main`); never printed;
  deleted at cleanup. `unauthenticated=false`.
- Timing: deploy created 17:33:28Z (CLI returned in ~5 s); warm-up poll attempt 1 at 17:33:40Z got
  HTTP 503; first HTTP 200 at 17:36:49Z (attempt 18) — ~189 s of polling, ~201 s deploy-to-ready;
  Modal server stats reported Startup time p50 190.03 s.

## Wheel / gateway

- Wheel: `python/dist/outfall-0.3.1-py3-none-any.whl`;
  sha256 `0542c3c22027c7aca7582217ecf86de10f7a54ad580c4fb5e7a678cd0d35cd2d`.
- Installed into a clean Python 3.12.14 venv (`uv venv` / `uv pip install`); distribution and module
  version read as `0.3.1`; license metadata `Apache-2.0`. (`outfall --version` is not a supported CLI
  flag — it prints "unknown command"; version verified via installed metadata/import.)
- Gateway config 0600 under temp (removed after): `local` openai `qwen4-35b-a3b`, `nCtx=262144`,
  `baseUrl=<server>/v1`, Modal proxy token, `reasoningEffort:"none"`; one `openai-compat` dummy
  provider at `https://example.invalid/v1` (`dummy-model`, enabled) so remotes were non-empty;
  delegation `targets: []`, `fallback: [{dummy, dummy-model}]`, defaults
  `{maxCost:0.5,maxIterations:3,timeoutSec:30}`, `handback:true`; privacy enabled/redact/
  `blockOnCritical:true`; absolute audit/crossing/request/decision log paths under temp.
- `/api/status`: HTTP 200, `worker.status=ready`, `worker.modelId=qwen4-35b-a3b`,
  `worker.contextMax=262144`, providers `[dummy]`, gate warnings `[]`.

## Acceptance checks (local gateway `outfall serve` 0.3.1, port 8787)

| Case | Request | HTTP | Elapsed | outfall.route / crossed | Content | Crossings/audit delta |
|---|---|---|---:|---|---|---|
| a | `model:"local"`, non-stream, exact DELEGATE-triggering prompt | **200** | 1.34 s | `worker` / `false` | 816 chars, non-error, `finish_reason=stop`, usage 228/175 | 0 / 0 |
| b | same prompt, `stream:true` | **200** | 1.18 s | `worker` / `false` | 26 SSE data frames + `[DONE]`, 0 error frames, 763 chars, `stop` | 0 / 0 |
| c | same prompt + `x-outfall-private: true`, non-stream | **200** | 1.27 s | `worker` / `false`, `private=true` | 727 chars, non-error, `stop`, usage 230/158 | 0 / 0 |
| d | `model:"local"`, "Say OK", non-stream | **200** | 0.34 s | `worker` / `false` | `OK` (2 chars), usage 199/2 | 0 / 0 |

- Prompt for a–c exactly: `This is beyond the local worker — delegate it to a stronger model. Ask the specialist for a concise three-step checklist to rotate a leaked API key safely.`
- No error JSON, no `Worker could not answer directly.`, no error SSE frame.
- Ledger after all four: `crossing.jsonl` 0 lines, `audit.jsonl` 0 lines; `/api/crossings` summary
  `{records:0, prepared:0, results:0, crossings:0, failed:0, payloadChars:0, taskChars:0}`.
- `requests.jsonl`: 8 rows = 4 `worker` + 4 `request`, all `provider=null`, `model=qwen4-35b-a3b`;
  zero remote rows (dummy remote never called). `decisions.jsonl`: 4 rows. No prompt text saved in
  this evidence.
- Gateway log: only startup lines (`worker: qwen4-35b-a3b (ready)`, `remotes: dummy`); no errors or
  tracebacks.

## Cleanup

- Gateway stopped; port 8787 free; no `outfall serve` process remains.
- `modal app stop outfall-worker -y` rc 0; `modal app list --json` shows all outfall-worker apps
  `stopped`; `modal container list` shows 0 active containers.
- Proxy token `wk-<redacted-token-id>` deleted rc 0; `modal workspace proxy-tokens list` is empty.
- Volumes `outfall-qwen4-hf` and `outfall-qwen4-vllm` still present (not deleted).
- `modal billing summary`: Metered Cost `$5.72` (Deployed Apps `$5.62`, Network Egress `$0.10`,
  Credits `-$5.62`, Network Egress Allowance `-$0.10`, Billed Cost `$0.00`); prior eval ended at
  `$5.48`, so this recheck added ~`$0.24`.
- Temp secrets/config/logs/venv removed; only this sanitized `recheck-evidence.md` remains in
  `/tmp/opencode/qwen4-recheck/` (directory 0700, file 0600). `/tmp/opencode/qwen4-eval/` untouched.
- No repository files were written by this run. The working tree changed concurrently during the
  run (other-session edits to README/docs/team/release-notes); our diff baseline confirms those
  were not from this verification task. Product code was not edited.
