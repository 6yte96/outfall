# ── 1. GPU ────────────────────────────────────────────────────────────────────
import subprocess
import sys

nvidia = subprocess.run(["nvidia-smi"], capture_output=True, text=True)
print(nvidia.stdout or nvidia.stderr)
if "T4" not in nvidia.stdout and "P100" not in nvidia.stdout:
    print("no T4/P100 visible -- this notebook is sized for one. Halve the model if so.")

# ── 2. Dependencies ──────────────────────────────────────────────────────────
# torch already ships in the Kaggle image; the rest are small.
subprocess.run(
    [sys.executable, "-m", "pip", "install", "-q", "transformers", "peft", "datasets", "accelerate"],
    check=True,
)

# ── 3. The repo ──────────────────────────────────────────────────────────────
# The source snapshot is mounted read-only under /kaggle/input. It carries the
# tracked files only -- no virtualenv, no caches -- so the kernel exercises the
# same modules the CLI does rather than a reimplementation that can drift.
import glob
import os

CANDIDATES = glob.glob("/kaggle/input/**/pyproject.toml", recursive=True)
REPO = None
for meta in CANDIDATES:
    # python/pyproject.toml is the one; the snapshot root has none.
    if os.path.basename(os.path.dirname(meta)) == "python":
        REPO = os.path.dirname(os.path.dirname(meta))
        break
if REPO is None:
    raise SystemExit(f"source snapshot not found; looked at {CANDIDATES}")
print("repo at", REPO)

sys.path.insert(0, os.path.join(REPO, "python", "src"))
sys.path.insert(0, os.path.join(REPO, "python", "tools"))