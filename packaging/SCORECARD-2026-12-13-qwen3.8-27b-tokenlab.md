Runtime: gpu=TokenLab hosted (AMD) vllm=n/a (sglang-router) revision=Qwen3.8-27B (API) max_model_len=262144 kv_dtype=n/a parser=native tool_calls

# Worker scorecard 0.3.0

- Model: `Qwen3.8-27B`
- Base URL: `https://api.tokenlab.amd.com/v1`
- Date: 2026-12-13
- Constrained arm (`tool_choice: required` on tool_call rows): no
- Each rate is over the n printed beside it; the views have different denominators.

## Bar — all chat rows

n = 96 rows

| Rate | Value | n |
|---|---|---|
| `six_tool_call%` | 100.0 | 32 |
| `tool_call%` | 81.8 | 44 |
| `tool_result%` | 66.7 | 24 |
| `no_tool_needed%` | 87.5 | 24 |
| `tool_absent%` | 75.0 | 4 |
| `structured_call%` | 100.0 | 44 |
| `exact_call%` | 81.8 | 44 |
| `overall%` | 79.2 | 96 |
| `held_out_overall%` | 96.9 | 32 |

## Six-tool fixture

n = 72 rows

| Rate | Value | n |
|---|---|---|
| `six_tool_call%` | 100.0 | 32 |
| `tool_call%` | 87.5 | 32 |
| `tool_result%` | 60.0 | 20 |
| `no_tool_needed%` | 85.0 | 20 |
| `structured_call%` | 100.0 | 32 |
| `exact_call%` | 87.5 | 32 |
| `overall%` | 79.2 | 72 |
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
| `call-write-small-config` | 4 / 4 |

Seeds at 100%: 8 / 8

## Timing

- Calls: 96
- Completion tokens: 10243
- Elapsed: 495.802 s
- Output: 20.7 tok/s
