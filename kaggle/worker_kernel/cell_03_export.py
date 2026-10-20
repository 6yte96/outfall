# ── 8. Merge, convert, and quantise ──────────────────────────────────────────
# GGUF needs llama.cpp, and the converter comes from a mounted dataset rather than a
# clone so the export needs no network: the same b11724 build the codespace worker
# runner pins for llama-server, so the file that comes out is read by a runtime this
# export was tested against.
import shutil
from pathlib import Path

gguf = worker_train.export_gguf(
    WORK,
    plan.base_model,
    "outfall-worker",
    converter_dir=TOOLS,
    quantize="Q4_K_M",
    quantize_bin=QUANTIZE,
)
print(gguf)
if not gguf.get("ok"):
    raise SystemExit(f"export failed: {gguf.get('error')}")
if gguf.get("quantizeError"):
    print(f"WARNING: quantise failed, shipping f16 (~7.7GB): {gguf['quantizeError'][-200:]}")

# ── 9. Stage what has to leave the notebook ─────────────────────────────────
STAGE = Path("/kaggle/working/out")
STAGE.mkdir(parents=True, exist_ok=True)
shipped = Path(gguf["gguf"])

# `merged` is deliberately NOT staged: it is reproducible from the adapter plus the
# base model, and it is 7.7GB of the output budget. What ships is the fine-tune
# itself, the servable GGUF, the dataset it was trained on, and the scores.
shutil.copytree(WORK / "adapter", STAGE / "adapter", dirs_exist_ok=True)
shutil.copy2(shipped, STAGE / shipped.name)
shutil.copy2(DATA / "worker_identity.jsonl", STAGE / "worker_identity.jsonl")

# The scores belong with the artefact. A model whose numbers are not attached to it
# is a model nobody can trust later. Written by the train cell, copied here.
shutil.copy2(WORK / "eval.json", STAGE / "eval.json")

for f in sorted(STAGE.rglob("*")):
    if f.is_file():
        print(f"  {f.stat().st_size / 1e6:8.2f} MB  {f.relative_to(STAGE)}")

# /kaggle/working is saved as this notebook's output and a 20GB cap applies: the
# f16 would be 7.7GB of it, next to the Q4 it was made from.
f16 = gguf.get("f16")
if f16 and Path(f16).exists():
    Path(f16).unlink()
    print(f"removed the f16 intermediate ({Path(f16).name})")

# `merged` is the biggest thing left -- fp16 on a GPU run, fp32 on a CPU one, and
# reproducible from the adapter plus the base model. The cap covers /kaggle/working
# as a whole, and an output that is over it fails the save, not the export.
merged = WORK / "merged"
if merged.is_dir():
    shutil.rmtree(merged, ignore_errors=True)
    print("removed the merged model (reproducible from the adapter + the base)")

print("\nDownload the 'out' folder, publish it, then serve it on a codespace:")
print(f"  POST /api/codespace/up {{'modelUrl': <published url>, 'modelId': '{shipped.name}'}}")
