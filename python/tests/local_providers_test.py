"""M4 tests: Ollama provider (respx) + RemoteWorkerProvider (fake remote)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from outfall.providers.local.base import GenerateOptions
from outfall.providers.local.ollama import DEFAULT_OLLAMA_BASE, OllamaProvider
from outfall.providers.local.remote_worker import RemoteWorkerProvider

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
    """A malformed history degrades to `user`, it does not vanish.

    `developer` is not malformed — it is OpenAI's instruction role, and maps to
    `system` so the model treats it as one.
    """
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "qwen2.5:3b"}]})
    )
    route = respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(side_effect=_model_body)

    p = OllamaProvider()
    await p.load("qwen2.5:3b")
    try:
        await p.generate(
            [
                {"role": "developer", "content": "note"},
                {"role": "orchestrator", "content": "step"},
            ]
        )
    finally:
        await p.unload()

    sent = httpx.Response.json(route.calls.last.request)["messages"]
    assert sent == [
        {"role": "system", "content": "note"},
        {"role": "user", "content": "step"},
    ]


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


OLLAMA_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command",
            "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
        },
    }
]


@respx.mock
async def test_ollama_forwards_tools_and_relays_calls_canonically() -> None:
    """Tools travel as-is; calls come back in the OpenAI wire form.

    Ollama answers with object arguments and an `index` inside `function` —
    provider detail the rest of the stack must not need to know about.
    """
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "phi4-mini:latest"}]})
    )
    route = respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "phi4-mini:latest",
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_abc",
                            "function": {"index": 0, "name": "bash", "arguments": {"command": "ls"}},
                        }
                    ],
                },
                "done": True,
                "prompt_eval_count": 20,
                "eval_count": 5,
            },
        )
    )
    p = OllamaProvider()
    await p.load("phi4-mini:latest")
    try:
        res = await p.generate(
            [{"role": "user", "content": "list files"}],
            GenerateOptions(tools=OLLAMA_TOOLS),
        )
    finally:
        await p.unload()

    assert httpx.Response.json(route.calls.last.request)["tools"] == OLLAMA_TOOLS
    assert res.tool_calls == [
        {
            "id": "call_abc",
            "type": "function",
            "function": {"name": "bash", "arguments": '{"command":"ls"}'},
        }
    ]


@respx.mock
async def test_ollama_replays_tool_history_in_its_own_shape() -> None:
    """The worker sees the call it made and the result that answered it."""
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "phi4-mini:latest"}]})
    )
    route = respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(side_effect=_model_body)
    p = OllamaProvider()
    await p.load("phi4-mini:latest")
    try:
        await p.generate(
            [
                {"role": "user", "content": "list"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "bash", "arguments": '{"command": "ls"}'},
                        }
                    ],
                },
                {"role": "tool", "tool_call_id": "call_1", "name": "bash", "content": "a.py"},
            ]
        )
    finally:
        await p.unload()

    sent = httpx.Response.json(route.calls.last.request)["messages"]
    assert sent[1]["tool_calls"] == [{"function": {"name": "bash", "arguments": {"command": "ls"}}}]
    assert sent[2] == {"role": "tool", "content": "a.py", "tool_name": "bash"}


def _ndjson(lines: list[dict]) -> httpx.Response:
    return httpx.Response(
        200,
        content=("\n".join(json.dumps(line) for line in lines) + "\n").encode(),
        headers={"content-type": "application/x-ndjson"},
    )


@respx.mock
async def test_ollama_streams_when_the_caller_wants_tokens() -> None:
    """Tokens leave the provider while the model is still generating.

    A buffered turn is exactly what trips a harness's stream idle timeout on a
    slow box, so asking for tokens switches `/api/chat` to its NDJSON stream and
    the provider reassembles the answer — text, counts and all — for the callers
    that need the whole thing.
    """
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "phi4-mini:latest"}]})
    )
    route = respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(
        return_value=_ndjson(
            [
                {"message": {"role": "assistant", "content": "hel"}, "done": False},
                {"message": {"role": "assistant", "content": "lo"}, "done": False},
                {
                    "message": {"role": "assistant", "content": ""},
                    "done": True,
                    "prompt_eval_count": 9,
                    "eval_count": 2,
                },
            ]
        )
    )
    seen: list[str] = []
    p = OllamaProvider()
    await p.load("phi4-mini:latest")
    try:
        res = await p.generate(
            [{"role": "user", "content": "hi"}], GenerateOptions(on_token=seen.append)
        )
    finally:
        await p.unload()

    assert httpx.Response.json(route.calls.last.request)["stream"] is True
    assert seen == ["hel", "lo"]
    assert res.text == "hello"
    assert (res.tokens_in, res.tokens_out) == (9, 2)


@respx.mock
async def test_ollama_stream_aggregates_tool_calls() -> None:
    """Calls ride the stream in their own chunks and still arrive canonical."""
    respx.get(f"{DEFAULT_OLLAMA_BASE}/api/tags").mock(
        return_value=httpx.Response(200, json={"models": [{"name": "phi4-mini:latest"}]})
    )
    call = {
        "id": "call_1",
        "function": {"index": 0, "name": "bash", "arguments": {"command": "ls"}},
    }
    respx.post(f"{DEFAULT_OLLAMA_BASE}/api/chat").mock(
        return_value=_ndjson(
            [
                {"message": {"role": "assistant", "content": "", "tool_calls": [call]}, "done": False},
                {"message": {"role": "assistant", "content": ""}, "done": True},
            ]
        )
    )
    p = OllamaProvider()
    await p.load("phi4-mini:latest")
    try:
        res = await p.generate(
            [{"role": "user", "content": "list files"}],
            GenerateOptions(tools=OLLAMA_TOOLS, on_token=lambda _t: None),
        )
    finally:
        await p.unload()

    assert res.tool_calls == [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "bash", "arguments": '{"command":"ls"}'},
        }
    ]
