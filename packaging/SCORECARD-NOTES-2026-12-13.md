# Scorecard notes — Qwen3.8-27B on TokenLab

Three runs, same 96 chat rows, same runtime line (TokenLab hosted, sglang-router,
`max_model_len` 262144, native tool calls). Kept side by side because the dataset
changed between them and a single number would hide that.

| Run | Date | six_tool_call% (n=32) | tool_result% | no_tool_needed% | Change |
|---|---|---|---|---|---|
| v1 | 2026-12-12 | 62.5 | 45.8 | 100.0 | original fixture |
| v2 | 2026-12-13 | 75.0 | 62.5 | 87.5 | tool descriptions made unambiguous |
| v3 | 2026-12-13 | **100.0** | 66.7 | 87.5 | two ambiguous items clarified |

v3 per seed: 8/8 at 100 % (32 call rows). Other v3 rates: tool_call 81.8,
exact_call 81.8, tool_absent 75.0 (n=4), overall 79.2, held_out 96.9.
Timing: 96 calls, 10,243 completion tokens, 495.8 s, 20.7 tok/s aggregate.

## Caveats

- **Qwen3.8-27B (dense) is not the release target** (Qwen3-Coder-30B-A3B on
  vLLM). This measures a real API worker, not the final worker claim.
- **The fixture changed after the first measurement.** v1 is the untouched
  fixture; v2 sharpened tool descriptions; v3 clarified two items that did not
  name the command / did not say overwrite. Regenerate with
  `python -m rewrite_dataset.build 4` and validate.
- **The hosted provider is not fully deterministic** at temperature 0: the
  no_tool rows scored 21/24 in v3 but 24/24 in an immediate isolated rerun. Treat
  ±3 rows as noise and prefer a median of runs for a release claim.
- `tool_result%` (66.7) is the weakest remaining rate: continuing after a tool
  result is where the worker still needs work.
- No API key appears in the reports; the runs are on the user's TokenLab account.
