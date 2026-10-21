"""Unsloth runner driver — GGUF builder, not a server.

Unsloth's job in the panel: convert/quantize a HuggingFace model into a GGUF
that lands in the models directory, where the llama.cpp runner serves it.
Detection is lazy (subprocess import probe, cached); conversion runs a small
inline script through the target python so `uv`/venv isolation stays intact.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from collections.abc import Callable

_SAFE_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SAFE_QUANT = re.compile(r"^[a-z0-9_]+$")

CONVERT_SNIPPET = """
import os, sys
from unsloth import FastLanguageModel
model, tokenizer = FastLanguageModel.from_pretrained(
    model_name=sys.argv[1],
    max_seq_length=4096,
    dtype=None,
    load_in_4bit=False,
)
model.save_pretrained_gguf(sys.argv[2], quantization_method=sys.argv[3])
print("GGUF_READY", sys.argv[2])
"""


class UnslothRunner:
    def __init__(self, models_dir: str) -> None:
        self.models_dir = os.path.expanduser(models_dir)
        self._available: bool | None = None

    @property
    def python(self) -> str:
        env = os.environ.get("OUTFALL_UNSLOTH_PYTHON")
        if env and shutil.which(env):
            return env
        return shutil.which("python3") or "python3"

    def available(self) -> bool:
        if self._available is not None:
            return self._available
        try:
            r = subprocess.run(
                [self.python, "-c", "import unsloth"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self._available = r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            self._available = False
        return self._available

    async def available_async(self) -> bool:
        """`available()` without blocking the event loop.

        The first probe imports unsloth — up to 20 s — and the dashboard calls
        this while building its status payload. In an async handler that froze
        every in-flight completion, so run it on a thread (the result is cached
        on the instance after the first call).
        """
        if self._available is not None:
            return self._available
        return await asyncio.to_thread(self.available)

    def install_hint(self) -> list[str]:
        return [f"{self.python} -m pip install 'unsloth[colab-new] @ git+https://github.com/unslothai/unsloth.git'"]

    def convert(
        self,
        repo: str,
        quant: str = "q4_k_m",
        on_progress: Callable[[int, str], None] | None = None,
        timeout: float = 3600.0,
    ) -> str | None:
        """Convert+quantize a HF repo to GGUF inside the models dir. Returns
        the produced .gguf path or None. Blocking — run in a task."""
        if not _SAFE_REPO.match(repo):
            return None
        if not _SAFE_QUANT.match(quant):
            return None
        if not self.available():
            return None
        slug = repo.replace("/", "--")
        out_dir = os.path.join(self.models_dir, slug)
        os.makedirs(out_dir, exist_ok=True)
        if on_progress:
            on_progress(1, "converting")
        try:
            r = subprocess.run(
                [self.python, "-c", CONVERT_SNIPPET, repo, out_dir, quant],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode != 0 or "GGUF_READY" not in r.stdout:
            return None
        ggufs = [f for f in os.listdir(out_dir) if f.lower().endswith(".gguf")]
        if not ggufs:
            return None
        if on_progress:
            on_progress(100, "done")
        return os.path.join(out_dir, ggufs[0])

    async def convert_async(
        self,
        repo: str,
        quant: str = "q4_k_m",
        on_progress: Callable[[int, str], None] | None = None,
    ) -> str | None:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(None, self.convert, repo, quant, on_progress)


__all__ = ["UnslothRunner"]
