---
type: runbook
status: planned
created: 2026-12-08
description: Bring up the 0.3.0 proper worker on vLLM/Qwen3-Coder-30B-A3B, wire it to Outfall, and score it.
tags:
- worker
- vllm
- qwen
- gpu
- 0.3.0
- runbook
generated:
  by: agent:architect
  at: 2026-12-08T00:00:00Z
---

# Runbook — the 0.3.0 worker host

**Owner:** Architect (plan), DevOps (execution), Backend Builder (wiring).
**Rule:** the box is the lead's; this runbook is written so the day it lands is
execution, not discovery. Pin every version; record every number with its
runtime.

## 0. The spec to hand to the provider

| Item      | Target (256k)                                          | Fallback (32k)               |
| --------- | ------------------------------------------------------ | ---------------------------- |
| GPU       | **1× H100 80 GB SXM** (or A100 80 GB)                  | 1× RTX 4090 / L4 24 GB (Ada) |
| VRAM      | 80 GB                                                  | 24 GB                        |
| CPU / RAM | 32 vCPU / 128 GB                                       | 16 vCPU / 64 GB              |
| Disk      | 500 GB NVMe                                            | 200 GB NVMe                  |
| Network   | 1 Gbps+, no metered egress surprises                   | 500 Mbps+                    |
| OS        | Ubuntu 22.04/24.04                                     | same                         |
| Driver    | NVIDIA 570+                                            | same                         |
| Runtime   | Docker 27+ + nvidia-container-toolkit                  | same                         |
| Tenancy   | **dedicated**, not shared                              | dedicated                    |
| Network   | private IP / SSH only; **no public 8000**              | same                         |
| Lifecycle | stop/start allowed; persistent volume for the HF cache | same                         |
| Data      | no real user data unless owned/DPA; wipe on release    | same                         |

Not acceptable: T4 16 GB (cannot hold 30B), a shared GPU, a spot instance for
the first 60 GB download, or an unauthenticated public endpoint.

Cost, order of magnitude: H100 $2–3/hr; two 4-hour blocks ≈ $30–60. 4090
$0.30–0.50/hr; five days ≈ $40–60. Stop the box between blocks.

## 1. What to send back before the box

- GPU model, VRAM, driver; CPU/RAM/disk; OS; Docker allowed?
- Public or private IP; SSH user/key; is 8000 closed by default?
- Dedicated or shared; data-retention policy; can the disk be destroyed?
- The date/time the box is live, and the region (latency to the user).

## 2. Pre-box checklist (D0)

- [ ] ADR-001 accepted; this runbook linked in `state.md`.
- [ ] `guide` route + surface tests merged (`BE-1`).
- [ ] Eval adapter merged (`BE-3`); fake-server test green.
- [ ] Baseline recorded: 37.5 % six-tool, 2 tok/s, phi4-mini/llama.cpp/16 GB.
- [ ] Pi recipe written (`outfall connect pi`); opencode second harness noted.
- [ ] Site handoff ready with the "host you control" wording.
- [ ] HF + vLLM pins recorded: model `dcaee4d4…`, image `v0.35.0` digest.

## 3. Arrival checks (T0, 15 min)

``` bash
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
nproc; free -g; df -h /data
curl -sI https://huggingface.co | head -1
docker --version
docker run --rm --gpus all nvidia/cuda:12.8.0-base-ubuntu22.04 nvidia-smi
```

If Docker is absent, install Docker + `nvidia-container-toolkit`, then re-run
the last line. If the driver is older than 570, stop and fix it before the
download.

## 4. Model + server

``` bash
export HF_HOME=/data/hf
export VLLM_API_KEY="$(openssl rand -hex 24)"   # store it, never commit it
mkdir -p /data/hf
```

Start vLLM. The container binds `0.0.0.0` internally; the **host** publishes
only loopback, so the port is not public. Reach it over SSH or Tailscale.

``` bash
docker run -d --name outfall-worker --restart unless-stopped \
  --gpus all --ipc=host \
  -p 127.0.0.1:8000:8000 \
  -e HF_HOME=/data/hf \
  -v /data/hf:/data/hf \
  vllm/vllm-openai:v0.35.0 \
  --model Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8 \
  --revision dcaee4d4dfc5ee71ad501f01f530e5652438fde0 \
  --served-model-name qwen3-coder-30b \
  --download-dir /data/hf \
  --enable-auto-tool-choice --tool-call-parser qwen3_xml \
  --max-model-len 262144 --kv-cache-dtype fp8 \
  --gpu-memory-utilization 0.90 \
  --max-num-seqs 4 --max-num-batched-tokens 8192 \
  --api-key "$VLLM_API_KEY" \
  --host 0.0.0.0 --port 8000
```

Variants:

- **A100 80 GB (no FP8 KV):** `--kv-cache-dtype auto`; 256k FP16 KV is ~24 GB,
  total ~60 GB, so 0.90 fits. If it OOMs, drop to `--max-model-len 131072`.
- **24 GB (4090/L4):** a 4-bit AWQ/GPTQ checkpoint of the same model,
  `--max-model-len 32768`, `--kv-cache-dtype fp8` on Ada,
  `--gpu-memory-utilization 0.95`, `--max-num-seqs 2`. Do not claim 256k here;
  16k is the safe floor.
- **L40S 48 GB:** FP8 at `--max-model-len 65536`–`131072`; not 256k.
- **512k:** YaRN only; a server option after the beta, not a release claim.

Watch the first start; the 31.2 GB download is the long pole.

``` bash
docker logs -f outfall-worker
```

## 5. Health + the first native tool call

``` bash
curl -s http://127.0.0.1:8000/health
curl -s -H "Authorization: Bearer $VLLM_API_KEY" \
  http://127.0.0.1:8000/v1/models | jq
```

A tool call must come back as `tool_calls`, not prose:

``` bash
curl -s http://127.0.0.1:8000/v1/chat/completions \
  -H "Authorization: Bearer $VLLM_API_KEY" -H 'content-type: application/json' \
  -d '{"model":"qwen3-coder-30b","messages":[{"role":"user","content":"Read src/queue/worker.py using the read_file tool."}],"tools":[{"type":"function","function":{"name":"read_file","description":"Read a file","parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}}}],"tool_choice":"auto","max_tokens":128}' \
  | jq '.choices[0].message.tool_calls, .choices[0].finish_reason'
```

Pass: `function.name == "read_file"`, `path == "src/queue/worker.py"`,
`finish_reason == "tool_calls"`. If it is prose or XML in `content`, the parser
or the chat template is wrong — see §12.

## 6. The 256k proof

Build a prompt of ~200k tokens with a unique code at the end; ask for the code.
Use the model's tokenizer so the count is real, not a character estimate.

``` python
# /tmp/needle.py — run on the host, with the vLLM API key in the env
import os, time, httpx
code = "ORANGE-7-DELTA"
filler = ("The queue worker retries a failed job with exponential backoff. " * 24000)
messages = [{"role": "user", "content": filler + f"\n\nThe access code is {code}. Reply with the code only."}]
t0 = time.perf_counter()
r = httpx.post("http://127.0.0.1:8000/v1/chat/completions",
    headers={"Authorization": f"Bearer {os.environ['VLLM_API_KEY']}"},
    json={"model": "qwen3-coder-30b", "messages": messages, "max_tokens": 32, "temperature": 0},
    timeout=600)
r.raise_for_status()
j = r.json()
print("prompt_tokens", j["usage"]["prompt_tokens"], "ttft_s", round(time.perf_counter()-t0, 2))
print("answer", j["choices"][0]["message"]["content"])
```

Pass: 200 ± 5k prompt tokens, the code in the answer, no OOM. On 24 GB, run the
same at 16k/32k and record the ceiling.

## 7. Speed, measured not guessed

Same prompt on both runtimes, 3 runs, median, `max_tokens=256`, temperature 0.
Record: decode tok/s, TTFT, GPU, driver, image digest, model revision,
`max-model-len`, KV dtype, parser. The demo baseline is 2 tok/s
(WORKER-CONTRACT); the 20–40× target is a floor. If the number is 50×, publish
50×.

## 8. Wire Outfall

`local` is the worker and the trust boundary, not the physical machine: a GPU
host on the network is configured here. Pi only points at Outfall.

`~/.outfall/config.json` — the fields are the existing `LocalModelConfig`; no
product code:

``` json
{
  "local": {
    "provider": "openai",
    "modelPath": "qwen3-coder-30b",
    "nCtx": 262144,
    "baseUrl": "http://127.0.0.1:8000/v1",
    "apiKey": "<VLLM_API_KEY>"
  },
  "providers": [
    { "name": "frontier", "kind": "openai", "baseUrl": "https://api.example.com/v1",
      "apiKey": "<FRONTIER_KEY>", "models": ["frontier-model"] }
  ],
  "privacy": { "enabled": true, "mode": "redact" }
}
```

- `modelPath` **must equal** `--served-model-name`.
- `nCtx` **must equal** the real window; a larger number makes the router accept
  a turn the server cannot hold, a smaller one compacts too early.
- `apiKey` is the vLLM key; never commit the file (`0600`).

If Outfall runs on the laptop and the worker is remote:

``` bash
ssh -N -L 8000:127.0.0.1:8000 user@worker-host
```

Then `baseUrl` stays `http://127.0.0.1:8000/v1`. Do not expose 8000 publicly.

``` bash
cd python
uv run outfall serve --config ~/.outfall/config.json --port 8787 --api-key "$OUTFALL_TOKEN"
curl -s -H "Authorization: Bearer $OUTFALL_TOKEN" http://127.0.0.1:8787/api/status | jq '.worker'
```

Pass: worker ready, model id `qwen3-coder-30b`, `nCtx` 262144 (or the 24 GB
value), no probe error.

## 9. Pi / opencode

``` bash
uv run outfall connect pi --context 262144 --pi-window 200000 --max-tokens 16384
```

After BE-1 the provider lists **`router`, `local`, `guide`**. `--pi-window` is
the budgeting hint; a 262k window makes Pi send very large turns. 200k is enough
for the demo and keeps latency sane. The worker still accepts a direct 256k
request. For opencode, point its OpenAI-compatible provider at
`http://127.0.0.1:8787/v1` with the gateway token and model `router`; use
`guide` for a consult turn.

## 10. The scorecard

Three arms, same 30 `six-tools` rows (72 rows and 18 unique seeds reported
beside the bar):

| Arm         | Model / runtime                            | Command                   |
| ----------- | ------------------------------------------ | ------------------------- |
| baseline    | phi4-mini Q4, llama.cpp, 16 GB             | recorded: 37.5 %, 2 tok/s |
| proper      | Qwen3-Coder-30B-A3B-FP8, vLLM, 80 GB       | adapter + native tools    |
| constrained | same, `tool_choice: required` on tool rows | adapter + `--required`    |

The adapter (`tools/rewrite_dataset/evaluate.py`) adds an `openai` provider:

- select rows with `messages` + `tools`;
- POST `/chat/completions` with `model`, `messages`, `tools`,
  `tool_choice: "auto"`, `temperature: 0`, `max_tokens: 400`,
  `parallel_tool_calls: false`;
- if `tool_calls`, build the scorer's text
  `"<|tool_call|>" + json.dumps([{"name": …, "arguments": json.loads(…)}]) + "<|/tool_call|>"`;
  else use `content`;
- record `usage.prompt_tokens`, `usage.completion_tokens`, wall time;
- `--provider openai --base-url http://127.0.0.1:8000/v1 --api-key …`.

Pass: `six_tool_call%` ≥ 80; `no_tool_needed%` and `tool_absent%` unregressed;
`structured_call%` / `exact_call%` reported; 72-row and 18-seed numbers beside
the 30-row bar. A model that calls on every turn is not better.

## 11. Hybrid E2E + failure paths

1. `model: router`, a trivial task → local answer, no crossing.
2. a hard task → `DELEGATE`; one prepared + one result record; the frontier text
   back; `outfall crossings` shows it.
3. `model: guide` → `[teacher …]`; one `ask` record.
4. `model: local` → no crossing, even if the worker says `DELEGATE`.
5. `x-outfall-private: true` → no crossing, no teacher.
6. `model: guide` + private → **400**, no provider call.
7. remove the frontier key → local-only; no 500.
8. kill vLLM mid-turn → a clean error, no crash; restart and retry.
9. dashboard and `outfall crossings` agree.

## 12. Failure playbook

| Symptom                | Likely cause                    | Fix                                                                                               |
| ---------------------- | ------------------------------- | ------------------------------------------------------------------------------------------------- |
| OOM at start           | 256k KV + weights over the card | lower `--max-model-len`, `--gpu-memory-utilization 0.85`, check the KV dtype                      |
| OOM on a 256k prefill  | activation spike                | `--max-num-batched-tokens 4096`; `--max-model-len 131072`; retry                                  |
| tool call is prose/XML | wrong parser or template        | `--tool-call-parser qwen3_xml`, `--enable-auto-tool-choice`, correct revision; inspect raw output |
| 401                    | key mismatch                    | same `--api-key` in vLLM and `local.apiKey`                                                       |
| connection refused     | container/tunnel                | `docker logs`, `ss -lntp`, `-p 127.0.0.1:8000:8000`, SSH `-L`                                     |
| slow                   | power/PCIe/batching             | `nvidia-smi`, `--max-num-seqs`, power limit, prefix caching                                       |
| download fails         | disk/network                    | `df -h /data`, retry with `--download-dir`; the model is not gated                                |
| wrong revision served  | cache                           | `docker exec … ls /data/hf`, pin `--revision`, clear the cache                                    |
| 8000 is public         | bind mistake                    | stop, rebind to 127.0.0.1, firewall, rotate the key                                               |

## 13. Teardown

``` bash
docker stop outfall-worker && docker rm outfall-worker
```

If the host held real data: destroy the instance/disk; do not reuse the volume;
rotate the vLLM and frontier keys. The model is public; the prompts are not.
`--disable-log-requests` after bring-up; no shell echo of prompts.

## 14. The five days

D0 pre-box: guide route, adapter, baseline, pins, site handoff. D1: bring-up,
arm 2. D2: arm 3, 256k/32k, scorecard. D3: hybrid E2E. D4: QA, release notes,
go/no-go. D5: tag, PyPI, page. See `docs/team/plans/2026-12-08-hybrid-beta.md`.

## 15. Go / no-go

The worker scorecard green, the hybrid E2E green, the clean wheel + §6 green,
the site staging green, no P0/P1. If the box arrives after D2, the date moves; a
boundary-only beta is not the fallback — the lead rejected it. See
`docs/team/test-plan.md`.
