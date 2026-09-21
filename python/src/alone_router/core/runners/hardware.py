"""Hardware detection — the smart-launch flag source.

`probe()` decides GPU/CPU defaults for any runner: if an NVIDIA GPU is visible
(nvidia-smi), offload everything; otherwise CPU with a conservative context.
No GPU → the panel picks small models; GPU → it suggests big-layer launches.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass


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


def default_n_gpu_layers(hw: HardwareProbe) -> int:
    """-1 (auto/offload-everything) when a GPU exists, else 0 (CPU-only)."""
    return -1 if hw.gpu else 0


def default_n_ctx(hw: HardwareProbe) -> int:
    return 8192 if hw.gpu else 4096


__all__ = ["HardwareProbe", "default_n_ctx", "default_n_gpu_layers", "probe"]
