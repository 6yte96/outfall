Runtime: gpu=H100 vllm=0.1.dev26393+gf247de72b revision=96ea0a8503cae69ab63ba4710bce595e50d2998e max_model_len=262144 kv_dtype=nvfp4 parser=qwen4

# Worker scorecard 0.3.0

- Model: `qwen4-35b-a3b`
- Base URL: `https://enigma-deb392--outfall-worker-server.us-east.modal.direct/v1`
- Date: 2026-12-16
- Constrained arm (`tool_choice: required` on tool_call rows): yes
- Each rate is over the n printed beside it; the views have different denominators.

## Bar — all chat rows

n = 96 rows

| Rate | Value | n |
|---|---|---|
| `six_tool_call%` | 87.5 | 32 |
| `tool_call%` | 63.6 | 44 |
| `tool_result%` | 66.7 | 24 |
| `no_tool_needed%` | 100.0 | 24 |
| `tool_absent%` | 100.0 | 4 |
| `structured_call%` | 100.0 | 44 |
| `exact_call%` | 63.6 | 44 |
| `overall%` | 75.0 | 96 |
| `held_out_overall%` | 100.0 | 32 |

## Six-tool fixture

n = 72 rows

| Rate | Value | n |
|---|---|---|
| `six_tool_call%` | 87.5 | 32 |
| `tool_call%` | 62.5 | 32 |
| `tool_result%` | 60.0 | 20 |
| `no_tool_needed%` | 100.0 | 20 |
| `structured_call%` | 100.0 | 32 |
| `exact_call%` | 62.5 | 32 |
| `overall%` | 72.2 | 72 |
| `held_out_overall%` | 100.0 | 24 |

## Per seed — six-tool tool calls

| Seed | Passed / total |
|---|---|
| `call-http-get` | 4 / 4 |
| `call-list-dir` | 4 / 4 |
| `call-read-file` | 4 / 4 |
| `call-read-other-file` | 4 / 4 |
| `call-run-command` | 4 / 4 |
| `call-search-other-pattern` | 4 / 4 |
| `call-search-pattern` | 4 / 4 |
| `call-write-small-config` | 0 / 4 |

Seeds at 100%: 7 / 8

## Timing

- Calls: 96
- Completion tokens: 8484
- Elapsed: 55.845 s
- Output: 151.9 tok/s
