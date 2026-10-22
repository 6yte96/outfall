"""`outfall train` — fine-tune the worker without knowing how.

A user should not have to know what a LoRA is, which base model fits their
machine, or how to get from safetensors to a GGUF a llama-server serves. The stages are
exposed individually so a failed run is resumable and a curious user can see what
each step did.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

from outfall.core import worker_train


def _out_dir(args: list[str]) -> Path:
    for i, a in enumerate(args):
        if a == "--out" and i + 1 < len(args):
            return Path(args[i + 1])
        if a.startswith("--out="):
            return Path(a[len("--out=") :])
    return Path.home() / ".outfall" / "worker"


def _flag(args: list[str], name: str) -> bool:
    return name in args or any(a.startswith(name + "=") for a in args)


def _opt(args: list[str], name: str, default: str | None = None) -> str | None:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a[len(name + "=") :]
    return default


def _help() -> None:
    print(
        """outfall train — fine-tune the worker so it writes good briefs

Usage:
  outfall train [stages]

Stages (run in order; each can be run alone):
  plan                Show what this machine can train, and why
  data                Build and validate the dataset
  fit                 Train the LoRA adapter
  eval                Score base vs trained on held-out tasks
  gguf                Convert to GGUF for llama.cpp
  register            Put the GGUF where the worker host looks, and print the config change

  all                 plan data fit eval gguf register   (default)

Options:
  --base <hf-id>      Override the base model (default: chosen from your hardware)
  --out <dir>         Working directory   (default: ~/.outfall/worker)
  --name <name>       Name for the exported GGUF   (default: outfall-worker)
  --epochs <n>        Override epoch count
  --only <stage>      Run a single stage
  --skip-eval         Skip scoring (faster, but you lose the before/after numbers)
  --skip-gguf         Stop after the adapter; skip the GGUF export and registration

Examples:
  outfall train plan                 # what would happen here?
  outfall train all                  # the whole thing
  outfall train --only fit --epochs 2
"""
    )


async def main(args: list[str], config: str | None = None) -> None:
    if not args or _flag(args, "--help") or args[0] in ("help", "-h"):
        _help()
        return

    out_dir = _out_dir(args)
    name = _opt(args, "--name", "outfall-worker") or "outfall-worker"
    data_dir = out_dir / "data"
    plan = worker_train.plan_model(_opt(args, "--base"))
    epochs = _opt(args, "--epochs")
    if epochs:
        plan.epochs = int(epochs)

    stages = ["plan", "data", "fit", "eval", "gguf", "register"]
    only = _opt(args, "--only")
    if args[0] == "all":
        args = args[1:]
    elif args[0] in stages:
        # A bare stage name means "just that one".
        only = args[0]
        args = args[1:]
    if only:
        stages = [only]

    if _flag(args, "--skip-gguf"):
        stages = [s for s in stages if s not in ("gguf", "register")]

    print(plan.describe())
    print()

    if "plan" in stages and len(stages) == 1:
        return

    results: dict = {}
    t0 = time.time()

    if "data" in stages or "fit" in stages:
        print("-> dataset")
        info = worker_train.stage_dataset(data_dir)
        results["data"] = info
        print(f"   {info['total']} examples, {info['train']} train / {info['test']} held-out")
        print(f"   {info['kinds']}")
        print("   validated: every label parses and survives the gate\n")

    if "fit" in stages:
        if not (data_dir / "worker_identity.jsonl").exists():
            print("   no dataset yet — running the data stage", file=sys.stderr)
            results["data"] = worker_train.stage_dataset(data_dir)
        print(f"-> training ({plan.device}, {plan.dtype}) — this is the slow part")
        try:
            info = worker_train.train(plan, data_dir, out_dir)
        except RuntimeError as err:
            # Missing training extras are a setup step, not a crash. Print the
            # install line and exit non-zero so a script can tell.
            print(f"\n{err}", file=sys.stderr)
            raise SystemExit(3) from err
        results["fit"] = info
        print(f"   done in {time.time() - t0:.0f}s, loss {info['trainLoss']}")
        print(f"   adapter -> {out_dir / 'adapter'}\n")

    if "eval" in stages and not _flag(args, "--skip-eval"):
        if not (out_dir / "adapter").exists():
            print("   no adapter yet — skipping eval", file=sys.stderr)
        else:
            print("-> scoring (held-out)")
            info = worker_train.evaluate(plan, data_dir, out_dir)
            results["eval"] = info
            b, t = info["base"], info["trained"]
            print(f"   {'':<22}{'base':>10}{'trained':>10}")
            for key, label in (("withheld%", "never leaks machine"), ("coverage%", "keeps substance")):
                print(f"   {label:<22}{b[key]:>10}{t[key]:>10}")
            print(f"   merged model -> {out_dir / 'merged'}\n")

    if "gguf" in stages:
        print("-> exporting GGUF")
        info = worker_train.export_gguf(out_dir, plan.base_model, name)
        results["gguf"] = info
        if not info.get("ok"):
            print(f"   skipped: {info.get('error')}")
            print("   the adapter and merged model are still usable", file=sys.stderr)
        else:
            print(f"   {info['gguf']} ({info['gb']}GB)\n")

    if "register" in stages:
        results["register"] = worker_train.register(
            Path(results.get("gguf", {}).get("gguf", out_dir / f"{name}.gguf")), name
        )
        reg = results["register"]
        if reg.get("ok"):
            print(f"-> {reg['how']}: {reg['path']}")
            print(f"   {reg['next']}\n")
        else:
            print(f"-> could not place the GGUF: {reg.get('error')}\n")

    print(f"total {time.time() - t0:.0f}s")
