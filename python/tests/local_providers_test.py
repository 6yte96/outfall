"""M4 tests: Ollama provider (respx) + RemoteWorkerProvider (fake remote)."""

from __future__ import annotations

import httpx
import pytest
import respx

from alone_router.providers.local.base import GenerateOptions
from alone_router.providers.local.ollama import DEFAULT_OLLAMA_BASE, OllamaProvider
from alone_router.providers.local.remote_worker import RemoteWorkerProvider

from .helpers import FakeRemote


def _model_body(request: httpx.Request) -> httpx.Response:
    """Echo the roles the provider actually sent.

    `/api/chat` takes a message list, so this also proves roles travel as roles
    rather than being flattened into a "role: content" completion blob.
    """
    msgs = httpx.Response.json(request).get("messages", [])
    summary = " | ".join(f"{m.get('role')}:{m.get('content')}" for m in msgs)
    return httpx.Response(
        200,
        json={
            "model": "qwen2.5:3b",
            "message": {"role": "assistant", "content": f"[{summary}]"},
            "done": True,
            "prompt_eval_count": 12,
            "eval_count": 3,
        },
    )


@respx.mock
async def test_ollama_load_and_generate() -> None:
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
    )
    route = respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(side_effect=_model_body)

    p = OllamaProvider()
    await p.load("qwen2.5:3b")
    try:
        res = await p.generate(
            [
                {"role": "system", "content": "be brief"},
                {"role": "user", "content": "hi"},
            ]
        )
    finally:
        await p.unload()

    assert route.called
    sent = httpx.Response.json(route.calls.last.request)["messages"]
    # Roles survive as roles — this is what /api/chat buys over /api/generate.
    assert sent == [
        {"role": "system", "content": "be brief"},
        {"role": "user", "content": "hi"},
    ]
    assert res.tokens_in == 12
    assert res.tokens_out == 3
    assert res.text == "[system:be brief | user:hi]"
    assert p.stats().status == "loading"  # unloaded after test


@respx.mock
async def test_ollama_coerces_unknown_roles_rather_than_dropping_them() -> None:
    """A malformed history degrades to `user`, it does not vanish."""
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
    )
    route = respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(side_effect=_model_body)

    p = OllamaProvider()
    await p.load("qwen2.5:3b")
    try:
        await p.generate([{"role": "developer", "content": "note"}])
    finally:
        await p.unload()

    sent = httpx.Response.json(route.calls.last.request)["messages"]
    assert sent == [{"role": "user", "content": "note"}]


@respx.mock
async def test_ollama_unknown_model_warns_but_loads() -> None:
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "llama3"}]})
    )
    p = OllamaProvider()
    await p.load("qwen2.5:3b")
    assert p.model_id == "qwen2.5:3b"
    assert p.stats().status == "ready"
    await p.unload()


@respx.mock
async def test_ollama_unreachable_raises() -> None:
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(return_value=httpx.Response(503))
    p = OllamaProvider()
    try:
        with pytest.raises(RuntimeError, match="not reachable"):
            await p.load("qwen2.5:3b")
    finally:
        await p.aclose()


@respx.mock
async def test_ollama_generate_error() -> None:
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(return_value=httpx.Response(200, json={"models": []}))
    respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(return_value=httpx.Response(500, text="boom"))

    p = OllamaProvider()
    await p.load("qwen2.5:3b")
    try:
        with pytest.raises(RuntimeError, match="Ollama error"):
            await p.generate([{"role": "user", "content": "hi"}])
    finally:
        await p.unload()


async def test_ollama_generate_before_load_raises() -> None:
    p = OllamaProvider()
    with pytest.raises(RuntimeError, match="not loaded"):
        await p.generate([{"role": "user", "content": "hi"}])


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
