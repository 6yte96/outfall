"""Hardware detection — the smart-launch flag source.

`probe()` decides GPU/CPU defaults for any runner: if an NVIDIA GPU is visible
(nvidia-smi), offload everything; otherwise CPU with a conservative context.
No GPU → the panel picks small models; GPU → it suggests big-layer launches.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from typing import Any


@dataclass
class HardwareProbe:
    gpu: bool = False
    gpu_name: str | None = None
    gpu_memory_gb: float = 0.0
    cpu_cores: int = 0
    cuda_available: bool = False
    mem_gb: float = 0.0

    def to_dict(self) -> dict:
        return {
            "gpu": self.gpu,
            "gpuName": self.gpu_name,
            "gpuMemoryGb": round(self.gpu_memory_gb, 1),
            "cpuCores": self.cpu_cores,
            "cudaAvailable": self.cuda_available,
            "memGb": round(self.mem_gb, 1),
        }


def _nvidia_smi() -> dict | None:
    path = shutil.which("nvidia-smi")
    if not path:
        return None
    try:
        out = subprocess.run(
            [path, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    line = (out.stdout or "").strip().splitlines()
    if not line:
        return None
    parts = [p.strip() for p in line[0].split(",")]
    if len(parts) != 2:
        return None
    try:
        return {"name": parts[0], "memory_gb": float(parts[1]) / 1024}
    except ValueError:
        return None


def _cpu_cores() -> int:
    try:
        return len(os.sched_getaffinity(0))
    except (AttributeError, OSError):
        return os.cpu_count() or 1


def _mem_gb() -> float:
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) / 1024 / 1024
    except OSError:
        pass
    return 0.0


def probe() -> HardwareProbe:
    gpu_info = _nvidia_smi()
    return HardwareProbe(
        gpu=gpu_info is not None,
        gpu_name=gpu_info["name"] if gpu_info else None,
        gpu_memory_gb=gpu_info["memory_gb"] if gpu_info else 0.0,
        cpu_cores=_cpu_cores(),
        cuda_available=gpu_info is not None,
        mem_gb=_mem_gb(),
    )


_HW_CACHE_SECONDS = 20.0
_hw_cached: HardwareProbe | None = None
_hw_cached_at = 0.0


async def probe_async(max_age: float = _HW_CACHE_SECONDS) -> HardwareProbe:
    """`probe()` without blocking the event loop, cached for a dashboard refresh.

    `nvidia-smi` can take seconds. Called synchronously from an API handler it
    froze every streaming completion on the gateway while the panel refreshed.
    The cache is 20 s: hardware does not change between two page loads, and a
    probe that is stale by seconds is still true about the machine.
    """
    global _hw_cached, _hw_cached_at
    now = time.monotonic()
    if _hw_cached is not None and now - _hw_cached_at < max_age:
        return _hw_cached
    result = await asyncio.to_thread(probe)
    _hw_cached = result
    _hw_cached_at = now
    return result


def default_n_gpu_layers(hw: HardwareProbe) -> int:
    """-1 (auto/offload-everything) when a GPU exists, else 0 (CPU-only)."""
    return -1 if hw.gpu else 0


def default_n_ctx(hw: HardwareProbe) -> int:
    return 8192 if hw.gpu else 4096


# ---------------------------------------------------------------------------
# viability advisory
# ---------------------------------------------------------------------------

# Rough decode throughput (tokens/sec) for a 4-bit quantised model on CPU-only
# hardware. Deliberately conservative: these are *floor* estimates for a modern
# laptop-class CPU, so a machine that lands below them is genuinely too slow.
_CPU_TOKENS_PER_SEC_PER_BILLION = 0.32
_HEAVY_MODEL_B = 7.0


def _parse_billions(model_id: str) -> float:
    """Pull the parameter count out of ids like `qwen2.5:7b` / `qwen3:4b`."""
    tail = model_id.split(":")[-1].lower()
    digits = ""
    for ch in tail:
        if ch.isdigit() or ch == ".":
            digits += ch
        elif digits and ch in "bm":
            break
    try:
        n = float(digits)
    except ValueError:
        return 0.0
    if tail.endswith("m"):
        return n / 1000.0
    if tail.endswith("b") or n >= 1:
        return n
    return n


def estimate_cpu_tps(model_id: str, hw: HardwareProbe) -> float | None:
    """Estimated decode tokens/sec for `model_id` on this CPU. None if unknown."""
    billions = _parse_billions(model_id)
    if billions <= 0:
        return None
    cores = hw.cpu_cores or 1
    scale = cores / 4.0
    if scale < 0.25:
        scale = 0.25
    return round(_CPU_TOKENS_PER_SEC_PER_BILLION * billions * scale, 2)


def advise(hw: HardwareProbe, model_id: str | None = None) -> dict[str, Any]:
    """Warn before the user picks a worker this machine cannot actually run.

    Detection alone was not enough: the panel would happily let someone select a
    1.7B model on a machine that decodes at ~1 token/sec and discover it only
    when a single question takes minutes.
    """
    warnings: list[str] = []
    tps = estimate_cpu_tps(model_id, hw) if model_id else None

    if hw.gpu:
        if model_id and tps is not None:
            warnings.append(
                f"GPU detected ({hw.gpu_name or 'unknown'}, {hw.gpu_memory_gb:.0f}GB) — "
                f"{model_id} should run comfortably."
            )
    else:
        msg = (
            "No GPU detected — the worker will run on CPU. A typical reply takes "
            f"tens of seconds{'' if tps is None else f' (about {tps:g} tokens/sec for {model_id})'}."
        )
        warnings.append(msg)
        if hw.cpu_cores and hw.cpu_cores <= 2:
            warnings.append(
                f"Only {hw.cpu_cores} CPU threads available — expect minutes per turn. "
                "Use a 0.5B–1.5B worker, or run the worker on another machine and connect over the API."
            )
        if hw.mem_gb and hw.mem_gb < 8 and model_id:
            billions = _parse_billions(model_id)
            if billions >= _HEAVY_MODEL_B:
                warnings.append(
                    f"{model_id} needs roughly {billions * 0.8:.0f}GB of RAM but this machine has "
                    f"{hw.mem_gb:.0f}GB — expect swapping. Pick something smaller."
                )
        if tps is not None and tps < 2.0 and model_id:
            warnings.append(
                f"Estimated {tps:g} tokens/sec for {model_id}: interactive use will feel broken. "
                "Prefer a smaller worker for this machine."
            )

    return {
        "gpu": hw.gpu,
        "cpuCores": hw.cpu_cores,
        "memGb": round(hw.mem_gb, 1),
        "estimatedTokensPerSec": tps,
        "warnings": warnings,
    }


__all__ = [
    "HardwareProbe",
    "advise",
    "default_n_ctx",
    "default_n_gpu_layers",
    "estimate_cpu_tps",
    "probe",
]
