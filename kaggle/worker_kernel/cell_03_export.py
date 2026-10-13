# ── 8. Merge, convert, and stage for download ────────────────────────────────
# GGUF needs llama.cpp. Kaggle has no ollama, so the conversion is done here and
# the .gguf is downloaded and registered locally with `outfall train register`.
gguf = worker_train.export_gguf(WORK, plan.base_model, "outfall-worker")
print(gguf)

import shutil
from pathlib import Path

STAGE = Path("/kaggle/working/out")
STAGE.mkdir(parents=True, exist_ok=True)
for src in (WORK / "adapter", WORK / "merged"):
    if src.exists():
        shutil.copytree(src, STAGE / src.name, dirs_exist_ok=True)
if (WORK / "outfall-worker.gguf").exists():
    shutil.copy2(WORK / "outfall-worker.gguf", STAGE / "outfall-worker.gguf")

shutil.copy2(DATA / "worker_identity.jsonl", STAGE / "worker_identity.jsonl")

# The scores belong with the artefact. A model whose numbers are not attached to
# it is a model nobody can trust later.
import json

(STAGE / "eval.json").write_text(json.dumps(scores, indent=2))

for f in sorted(STAGE.rglob("*")):
    if f.is_file():
        print(f"  {f.stat().st_size / 1e6:8.2f} MB  {f.relative_to(STAGE)}")

print("\nDownload the 'out' folder as an output, then:")
print("  ollama create outfall-worker -f Modelfile")
print("  # or: outfall train register --name outfall-worker")