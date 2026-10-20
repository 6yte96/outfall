# ── 1. Is there actually a GPU? ───────────────────────────────────────────────
# Ask torch, not nvidia-smi. Kaggle's notebook image ships torch with CUDA but
# not the nvidia-smi binary, and probing the binary kills the run before any real
# work. torch.cuda.is_available() is the question we actually care about: can we
# put the model on a device.
#
# Note `shutil.which` rather than a bare call: `check=False` only suppresses a
# non-zero exit status. A missing executable raises FileNotFoundError from Popen
# before check is ever consulted, so a missing nvidia-smi still aborts the cell.
import os
import shutil
import subprocess
import sys

# The T4's 14.56GB card fragmented enough that a 96MB allocation failed with 4.8MB
# free. PyTorch recommends this for exactly that signature; set before `import torch`
# because the allocator reads it once, at CUDA init.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import torch

if torch.cuda.is_available():
    props = torch.cuda.get_device_properties(0)
    print(f"GPU: {props.name} — {props.total_memory / 1e9:.0f} GB VRAM")
else:
    # Do not exit. plan_model() reads the hardware and downgrades the base model
    # and batch size by itself; hard-failing here would only be a worse version
    # of that decision, with none of the explanation.
    print("WARNING: no CUDA device visible. Falling back to CPU (slow).")
    if shutil.which("nvidia-smi"):
        smi = subprocess.run(["nvidia-smi"], capture_output=True, text=True, check=False)
        print(smi.stdout or smi.stderr)
    else:
        print("nvidia-smi is not present in this image (expected on Kaggle)")

# ── 2. Dependencies ──────────────────────────────────────────────────────────
# torch already ships in the Kaggle image; the rest are small. But this kernel may
# have no network at all — DNS failing for every host is the signature — in which
# case pip cannot help, and does not need to: the image ships this stack. Ask the
# imports first, install only what is missing, and if something is still missing,
# say so plainly instead of dying inside pip's retry loop.
import importlib.util

NEEDED = ("transformers", "peft", "accelerate", "bitsandbytes")
missing = [name for name in NEEDED if importlib.util.find_spec(name) is None]
if missing:
    print("pip: installing", ", ".join(missing))
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", *missing], check=False)
    missing = [name for name in NEEDED if importlib.util.find_spec(name) is None]
if missing:
    raise SystemExit(
        f"missing {', '.join(missing)} and pip could not fetch them — this kernel has no network"
    )

# peft's LoRA dispatch imports `torchao` and **raises** when it is older than 0.16 —
# this image ships 0.10, so even a plain LoRA cannot be built (measured: the run
# reached `get_peft_model` and died on "Found an incompatible version of torchao").
# Nothing here uses quantized *adapters* (torchao's dispatch), so remove it instead
# of upgrading: a newer torchao pins a newer torch, and pip would happily replace
# Kaggle's CUDA build with a CPU wheel. The 4-bit base is bitsandbytes, not torchao.
# Uninstalling needs no network, which keeps the run hermetic.
import importlib.metadata

try:
    from packaging.version import Version

    try:
        _torchao = importlib.metadata.version("torchao")
    except importlib.metadata.PackageNotFoundError:
        _torchao = None
    if _torchao is not None and Version(_torchao) < Version("0.16"):
        print(f"torchao {_torchao}: removing — peft needs >= 0.16 and raises on older")
        subprocess.run([sys.executable, "-m", "pip", "uninstall", "-y", "-q", "torchao"], check=False)
except ImportError:  # packaging ships with pip; this is belt and braces
    pass

# Prove a LoRA builds on *this* image, on a model small enough that the answer costs
# a second rather than a tokenizer load plus 7.7GB of weights. Same class of failure
# as the torchao one: a version question whose only other symptom is a run dying an
# hour in, inside a library.
import peft
from peft import LoraConfig, get_peft_model
from transformers import LlamaConfig, LlamaForCausalLM

_tiny = LlamaForCausalLM(
    LlamaConfig(
        hidden_size=8,
        intermediate_size=16,
        num_hidden_layers=1,
        num_attention_heads=1,
        num_key_value_heads=1,
        vocab_size=16,
    )
)
get_peft_model(_tiny, LoraConfig(r=2, target_modules=["q_proj"]))
print(f"peft {peft.__version__}: a LoRA builds on this image")

# One line about the network, because every later step is designed around the answer.
import socket

try:
    socket.gethostbyname("huggingface.co")
    print("network: huggingface.co resolves")
except OSError:
    print("network: none (DNS fails) — every input must come from /kaggle/input")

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