"""M4 tests: RemoteWorkerProvider (fake remote).

The Ollama worker provider used to be tested here too. It is gone — one runner,
llama.cpp behind `local.provider: "completions"` (docs/ROADMAP.md §0.1) — and the
surviving worker host is covered by `completion_host_test.py` and
`worker_host_conformance_test.py`.
"""

from __future__ import annotations

import pytest

from outfall.providers.local.base import GenerateOptions
from outfall.providers.local.remote_worker import RemoteWorkerProvider

from .helpers import FakeRemote


async def test_remote_worker_forwards_options() -> None:
    remote = FakeRemote("worker-host")
    p = RemoteWorkerProvider(remote, "qwen2.5:3b")
    await p.load("qwen2.5:3b")

    tokens: list[str] = []

    def on_token(chunk: str) -> None:
        tokens.append(chunk)

    res = await p.generate(
        [{"role": "user", "content": "hi"}],
        GenerateOptions(max_tokens=64, temperature=0.2, on_token=on_token),
    )
    assert res.text == "fake remote answer"
    assert res.tokens_in == 50
    opts = remote.options[-1]
    assert opts is not None
    assert opts.stream is True
    assert opts.max_tokens == 64
    assert opts.temperature == 0.2
    assert remote.calls[-1]["model"] == "qwen2.5:3b"
    assert p.stats().avg_latency_ms == 500


async def test_remote_worker_before_load_raises() -> None:
    p = RemoteWorkerProvider(FakeRemote("x"), "m")
    with pytest.raises(RuntimeError, match="not loaded"):
        await p.generate([{"role": "user", "content": "hi"}])
