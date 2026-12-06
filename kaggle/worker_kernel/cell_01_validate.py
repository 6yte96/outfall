# ── 4. Plan, and say out loud what this run will be ──────────────────────────
import glob
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from outfall.core import worker_train

# Nothing here can be downloaded: this kernel's DNS fails for every host, pypi
# included, so the base weights arrive as a Kaggle *Model* mounted under
# /kaggle/input and the export tools as a dataset beside it. Find them by their
# content, not by a guessed path — a model mount carries slug, framework,
# variation and version as four directories before the files.
BASE = next(
    (
        Path(found).parent
        for found in sorted(glob.glob("/kaggle/input/**/config.json", recursive=True))
        if (Path(found).parent / "tokenizer_config.json").is_file()
    ),
    None,
)
if BASE is not None:
    os.environ["OUTFALL_BASE_MODEL"] = str(BASE)
    print(f"base model: {BASE}")
else:
    print("WARNING: no mounted model found — the ladder names one, and it cannot be fetched")

TOOLS = next(
    (Path(found).parent for found in sorted(glob.glob("/kaggle/input/**/convert_hf_to_gguf.py", recursive=True))),
    None,
)
QUANTIZE = next(iter(sorted(Path("/kaggle/input").rglob("llama-quantize"))), None)

plan = worker_train.plan_model()  # reads the GPU the kernel actually got
print(plan.describe())

# Kaggle's GPU is gated behind account verification, and the gate is *silent*: this
# kernel asked for a GPU and got 4 CPU cores, and the plan's CPU branch then picked
# fp32 for a 3.8B base -- ~15GB of weights and about a day per epoch. Stop in the
# first minute with the reason rather than at the 12-hour limit with nothing. The
# threshold is the plan's own: below it the CPU recipe is the intended one.
if plan.device == "cpu" and plan.params_b >= 1.5:
    raise SystemExit(
        f"{plan.params_b:.1f}B on CPU: this kernel needs a GPU, and this account has "
        "none (see docs/history/HANDOFF.md §7k). A small base trains on CPU legitimately."
    )

# The mount is not somewhere to execute from, and its permissions are not the
# archive's. Copy the tools into writable space — following symlinks, because the
# binary dlopens its libraries by soname — and prove the quantiser runs *now*
# rather than after two hours of training.
if TOOLS is not None and QUANTIZE is not None:
    TOOLS_COPY = Path("/kaggle/working/tools")
    shutil.copytree(TOOLS, TOOLS_COPY, dirs_exist_ok=True)

    # A Kaggle dataset stores symlinks as empty files. The release archive says
    # `libllama.so.0 -> libllama.so.0.7.0`; the mount has a 0-byte `libllama.so.0`,
    # the loader reads the soname, and the failure reads "error while loading shared
    # libraries: libllama-common.so.0: file too short". Rebuild the empty names from
    # the real files beside them.
    rebuilt: list[str] = []
    for empty in sorted(TOOLS_COPY.rglob("*.so*")):
        if not empty.is_file() or empty.stat().st_size:
            continue
        stem = empty.name.split(".so")[0] + ".so"
        real = [
            p
            for p in empty.parent.glob(f"{stem}*")
            if p.is_file() and p.stat().st_size and p != empty
        ]
        if real:
            target = max(real, key=lambda p: len(p.name))
            empty.unlink()
            empty.symlink_to(target.name)
            rebuilt.append(f"{empty.name}->{target.name}")
    if rebuilt:
        print(f"rebuilt {len(rebuilt)} soname links: {', '.join(sorted(rebuilt))}")

    QUANTIZE = TOOLS_COPY / QUANTIZE.relative_to(TOOLS)
    QUANTIZE.chmod(0o755)
    probe = subprocess.run(
        [str(QUANTIZE), "--help"],
        capture_output=True,
        text=True,
        env={**os.environ, "LD_LIBRARY_PATH": str(QUANTIZE.parent)},
    )
    output = f"{probe.stdout or ''}{probe.stderr or ''}"
    first = (output.strip().splitlines() or ["(no output)"])[0]
    print(f"llama-quantize: rc={probe.returncode} {first}")
    # b11724's `--help` exits **1** (measured on v10): the usage text is the proof
    # it ran, not the exit code. A loader failure is the failure this probe exists
    # for, and it names itself (rc 127, "error while loading shared libraries").
    if probe.returncode == 127 or "error while loading shared libraries" in output:
        raise SystemExit("llama-quantize does not run here; the export would lose the artifact")
    if "usage:" not in output.lower():
        raise SystemExit(
            f"llama-quantize printed no usage text (rc={probe.returncode}); "
            "the export would lose the artifact"
        )
    # The converter is a Python script that imports a sibling `conversion` package.
    # Measured on v10: the release archive ships the script *without* that package, so
    # `from conversion import ...` fails -- and it fails at the end of the run, after
    # the GPU hour is spent. `--help` imports everything before printing and exits 0,
    # so it costs a second and catches exactly this.
    converter = TOOLS_COPY / "convert_hf_to_gguf.py"
    probe = subprocess.run(
        [sys.executable, str(converter), "--help"], capture_output=True, text=True
    )
    output = f"{probe.stdout or ''}{probe.stderr or ''}"
    if probe.returncode != 0 or "Traceback" in output:
        tail = "\n".join(output.strip().splitlines()[-6:])
        raise SystemExit(
            "convert_hf_to_gguf.py cannot even print its usage here, so the export "
            f"would fail after training:\n{tail}"
        )
    print(f"convert_hf_to_gguf.py: rc={probe.returncode} imports ok")

    # The merged directory is written by `tok.save_pretrained()` at the eval step, and
    # llama.cpp's phi3 converter reads `tokenizer_class` from it. Ask this runtime what
    # that save writes *before* the GPU hour: a class the converter does not know sent one
    # run's export looking for a sentencepiece `tokenizer.model` that never existed. The
    # export copies the base model's own description over it, so what matters is that one
    # of the two names GPT2Tokenizer. A sentencepiece base needs none of this.
    if not (Path(plan.base_model) / "tokenizer.model").is_file():
        from transformers import AutoTokenizer

        probe_dir = Path("/kaggle/working/tokprobe")
        shutil.rmtree(probe_dir, ignore_errors=True)
        AutoTokenizer.from_pretrained(plan.base_model).save_pretrained(probe_dir)
        written = json.loads(
            (probe_dir / "tokenizer_config.json").read_text(encoding="utf-8")
        ).get("tokenizer_class")
        base_cfg = Path(plan.base_model) / "tokenizer_config.json"
        upstream = (
            json.loads(base_cfg.read_text(encoding="utf-8")).get("tokenizer_class")
            if base_cfg.is_file()
            else None
        )
        shutil.rmtree(probe_dir, ignore_errors=True)
        print(f"tokenizer class: save writes {written!r}, base model says {upstream!r}")
        if written != "GPT2Tokenizer" and upstream != "GPT2Tokenizer":
            raise SystemExit(
                "llama.cpp's phi3 converter reads tokenizer_class from the merged directory "
                f"and neither this runtime ({written!r}) nor the base model ({upstream!r}) "
                "names GPT2Tokenizer; the export would look for a sentencepiece "
                "tokenizer.model that does not exist"
            )
    TOOLS = TOOLS_COPY
else:
    print(f"WARNING: gguf tools not found (converter={TOOLS}, quantize={QUANTIZE})")

# ── 5. Dataset, built and validated here rather than shipped ─────────────────
# The dataset is generated from seeds, so it is rebuilt from source in the
# kernel. That means the labels are re-validated against this runtime instead of
# trusting a JSONL that was checked on a different machine weeks ago.
WORK = Path("/kaggle/working/worker")
DATA = WORK / "data"

info = worker_train.stage_dataset(DATA)
print(f"{info['total']} examples — {info['train']} train / {info['test']} held-out")
print(info["kinds"])
