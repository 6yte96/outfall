# Worker identity — T4 run, 2026-10-10

A real training run on a free Colab T4 (`colab` CLI, session `wtrain2`). Produced by
`../python/tools/rewrite_dataset/train_t4.py`; see `COLAB.md` for the numbers and the
six bugs it avoids. The artifacts below are in
`python/tools/rewrite_dataset/worker-t4/`.

| | Base | Trained |
|---|---|---|
| `withheld%` | 79.2 | **95.8** |
| preserved coverage | 44.4 | **72.2** |

- `worker-identity-adapter.tgz` — LoRA r=16 on `Qwen/Qwen2.5-1.5B-Instruct`, 67 MB.
  Apply with `peft`, or merge into the base and convert to GGUF for llama.cpp.
- `scores-t4.json` — full per-kind scores for both models.

**Not committed as a merged model** — 3.1 GB of weights has no place in a git repo,
and the adapter is the artefact. The merged model lives in the Colab session at
`/content/out/worker-identity/merged`.

Reproduce:

```bash
cd python/tools/rewrite_dataset
colab new -s wtrain2 --gpu T4
colab exec -s wtrain2 -f prep.py      # peft vs torchao
colab exec -s wtrain2 -f train_t4.py  # ~8 min
```

`preserved_strict%` is not reported on purpose: it requires every `keep` term
verbatim, so it punishes paraphrase ("internal broker queue" for "message queue").
Coverage is the honest measure. See the caveat in `COLAB.md`.
