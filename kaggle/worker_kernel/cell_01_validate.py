# ── 4. Plan, and say out loud what this run will be ──────────────────────────
import time

from outfall.core import worker_train

plan = worker_train.plan_model()  # reads the GPU the kernel actually got
print(plan.describe())

# ── 5. Dataset, built and validated here rather than shipped ─────────────────
# The dataset is generated from seeds, so it is rebuilt from source in the
# kernel. That means the labels are re-validated against this runtime instead of
# trusting a JSONL that was checked on a different machine weeks ago.
from pathlib import Path

WORK = Path("/kaggle/working/worker")
DATA = WORK / "data"

info = worker_train.stage_dataset(DATA)
print(f"{info['total']} examples — {info['train']} train / {info['test']} held-out")
print(info["kinds"])