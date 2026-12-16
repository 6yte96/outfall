"""Managed worker engines, in priority order — one source of truth.

1. **vLLM** — the primary GPU worker host. It speaks the OpenAI-compatible
   chat endpoint with native tool calls, so the worker config uses
   `local.provider: "openai"`.
2. **llama.cpp** — the second worker host. It serves a GGUF as a bare
   completion engine, so Outfall renders and parses the worker protocol
   itself (`local.provider: "completions"`).

Deployment rule: **vLLM is for servers / cloud GPU boxes; llama.cpp is for
laptops / local machines.** Ollama and other OpenAI-compatible endpoints remain
directly configurable hosts; they are not managed runners.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class WorkerEngine:
    """One managed worker engine; lower `rank` is preferred."""

    id: str
    name: str
    rank: int
    provider: str
    target: Literal["server", "laptop"]
    note: str


ENGINES: tuple[WorkerEngine, ...] = (
    WorkerEngine(
        id="vllm",
        name="vLLM",
        rank=1,
        provider="openai",
        target="server",
        note="server / cloud GPU worker engine — OpenAI-compatible chat with native tool calls",
    ),
    WorkerEngine(
        id="llama.cpp",
        name="llama.cpp",
        rank=2,
        provider="completions",
        target="laptop",
        note="laptop / local worker engine — GGUF served as a bare completion engine; Outfall renders the prompt",
    ),
)

ENGINE_BY_ID: dict[str, WorkerEngine] = {e.id: e for e in ENGINES}
ENGINE_RANK: dict[str, int] = {e.id: e.rank for e in ENGINES}
ENGINE_PROVIDER: dict[str, str] = {e.id: e.provider for e in ENGINES}
ENGINE_TARGET: dict[str, Literal["server", "laptop"]] = {e.id: e.target for e in ENGINES}


__all__ = ["ENGINES", "ENGINE_BY_ID", "ENGINE_PROVIDER", "ENGINE_RANK", "ENGINE_TARGET", "WorkerEngine"]
