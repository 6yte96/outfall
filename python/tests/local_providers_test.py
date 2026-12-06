"""M4 tests: RemoteWorkerProvider (fake remote).

The Ollama worker provider used to be tested here too. It is gone — one runner,
llama.cpp behind `local.provider: "completions"` (docs/history/ROADMAP.md §0.1) — and the
surviving worker host is covered by `completion_host_test.py` and
`worker_host_conformance_test.py`.
"""

from __future__ import annotations

import pytest

from outfall.providers.local.base import GenerateOptions, LoadOptions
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


class _ProbeRemote(FakeRemote):
    """A remote that can report an endpoint failure on demand."""

    def __init__(self, error: str | None = None) -> None:
        super().__init__("worker-host")
        self.error = error

    async def probe(self) -> str | None:
        return self.error


async def test_worker_reachability_is_reported_not_assumed() -> None:
    """A loaded worker is not a reachable worker.

    The dashboard used to say "ready" from the load flag; a dead tunnel behind
    it produced a 530 on the next request with nothing in the UI to say why.
    """
    remote = _ProbeRemote("Server error '530 <none>'")
    p = RemoteWorkerProvider(remote, "qwen3.5:4b")
    await p.load("qwen3.5:4b")

    await p.probe()
    stats = p.stats()
    assert stats.status == "error"
    assert stats.error is not None and "530" in stats.error

    remote.error = None
    p._probe_at = 0  # the next probe is immediate, not cached
    await p.probe()
    assert p.stats().status == "ready"
    assert p.stats().error is None


async def test_remote_worker_reports_the_configured_context() -> None:
    """A hosted worker cannot report its own window, so the operator's nCtx wins.

    The status card, `/v1/capabilities` and the turn-size check all read this
    number. Reporting 8192 for a worker the operator raised to 65536 made the
    dashboard disagree with the router and narrowed what pi was told it had.
    """
    p = RemoteWorkerProvider(FakeRemote("worker-host"), "qwen3.5:4b", context_max=65536)
    await p.load("qwen3.5:4b")
    assert p.stats().context_max == 65536

    # A late LoadOptions still wins: that is the shape `_build_local` uses.
    q = RemoteWorkerProvider(FakeRemote("worker-host"), "qwen3.5:4b")
    await q.load("qwen3.5:4b", LoadOptions(n_ctx=32768))
    assert q.stats().context_max == 32768


async def test_remote_worker_before_load_raises() -> None:
    p = RemoteWorkerProvider(FakeRemote("x"), "m")
    with pytest.raises(RuntimeError, match="not loaded"):
        await p.generate([{"role": "user", "content": "hi"}])
