"""Tests for M3: OpenAI-compat + Anthropic providers and the registry (respx-mocked)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from outfall.contracts import ProviderConfig
from outfall.providers.registry import RemoteProviderRegistry
from outfall.providers.remote.anthropic import ANTHROPIC_BASE
from outfall.providers.remote.base import ProviderCallOptions
from outfall.providers.remote.openai_compat import (
    CONNECT_TIMEOUT_SEC,
    OpenAICompatConfig,
    OpenAICompatProvider,
)

OPENAI_BASE = "https://api.openai.com/v1"


@respx.mock
async def test_a_provider_can_pin_its_temperature() -> None:
    """SubQ accepts only temperature 1; the default stays 0.1 and a caller wins."""
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )
    )
    pinned = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k", temperature=1.0))
    try:
        await pinned.call("m", [{"role": "user", "content": "hi"}])
        assert json.loads(route.calls.last.request.content)["temperature"] == 1.0
        await pinned.call("m", [{"role": "user", "content": "hi"}], ProviderCallOptions(temperature=0.3))
        assert json.loads(route.calls.last.request.content)["temperature"] == 0.3
    finally:
        await pinned.aclose()

    plain = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k"))
    try:
        await plain.call("m", [{"role": "user", "content": "hi"}])
        assert json.loads(route.calls.last.request.content)["temperature"] == 0.1
    finally:
        await plain.aclose()


@respx.mock
async def test_the_openai_client_identifies_itself() -> None:
    """Groq/Cloudflare rejects the default httpx signature (1010); the product
    must send a real identity, not an empty one."""
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "m",
                "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            },
        )
    )
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k"))
    try:
        await p.call("m", [{"role": "user", "content": "hi"}])
    finally:
        await p.aclose()
    req = route.calls.last.request
    assert req.headers["user-agent"].startswith("outfall/")
    assert req.headers["accept"] == "application/json"


@respx.mock
async def test_openai_non_stream() -> None:
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "gpt-4o",
                "choices": [{"message": {"role": "assistant", "content": "Hello there"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    )
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k", pricing=(1.0, 2.0)))
    try:
        result = await p.call(
            "gpt-4o",
            [{"role": "user", "content": "hi"}],
            ProviderCallOptions(max_tokens=100, temperature=0.5),
        )
    finally:
        await p.aclose()
    assert route.called
    body = route.calls.last.request.content
    assert b'"model": "gpt-4o"' in body or b'"model":"gpt-4o"' in body
    assert result.content == "Hello there"
    assert result.model == "gpt-4o"
    assert result.tokens_in == 10
    assert result.tokens_out == 5
    assert abs(result.cost - (10 / 1e6 * 1.0 + 5 / 1e6 * 2.0)) < 1e-9
    assert result.latency_ms >= 0


def _sse(*events: str) -> str:
    return "".join(f"data: {e}\n\n" for e in events) + "data: [DONE]\n\n"


@respx.mock
async def test_reasoning_effort_is_opt_in() -> None:
    """A thinking worker/provider can be told not to burn its budget on hidden
    reasoning; nothing is sent unless configured.

    Ollama maps `reasoning_effort: "none"` to `think: false`. Without it a
    thinking model can spend the whole output budget reasoning and return empty
    `content` while the call looks successful — a delegated task then looks
    like "no specialist answered".
    """
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "qwen3.5:0.8b",
                "choices": [{"message": {"role": "assistant", "content": "391"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            },
        )
    )
    # Provider-level default, caller-level override, and the no-field default.
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k", reasoning_effort="none"))
    try:
        await p.call("m", [{"role": "user", "content": "hi"}])
        assert json.loads(route.calls.last.request.content)["reasoning_effort"] == "none"

        await p.call("m", [{"role": "user", "content": "hi"}], ProviderCallOptions(reasoning_effort="low"))
        assert json.loads(route.calls.last.request.content)["reasoning_effort"] == "low"
    finally:
        await p.aclose()

    plain = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k"))
    try:
        await plain.call("m", [{"role": "user", "content": "hi"}])
        assert "reasoning_effort" not in json.loads(route.calls.last.request.content)
    finally:
        await plain.aclose()


OPENAI_STREAM = _sse(
    '{"id":"1","model":"m","choices":[{"delta":{"content":"hel"}}]}',
    '{"id":"1","model":"m","choices":[{"delta":{"content":"lo"}}]}',
    '{"id":"1","model":"m","choices":[],"usage":{"prompt_tokens":7,"completion_tokens":2}}',
)


@respx.mock
async def test_openai_stream() -> None:
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(return_value=httpx.Response(200, text=OPENAI_STREAM))
    tokens: list[str] = []
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k"))
    try:
        result = await p.call(
            "m", [{"role": "user", "content": "hi"}], ProviderCallOptions(stream=True, on_token=tokens.append)
        )
    finally:
        await p.aclose()
    assert route.called
    assert tokens == ["hel", "lo"]
    assert result.content == "hello"
    assert result.tokens_in == 7
    assert result.tokens_out == 2
    assert result.model == "m"


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command",
            "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
        },
    }
]


def _tool_chunk(delta: dict) -> str:
    return json.dumps({"id": "1", "model": "m", "choices": [{"delta": delta}]})


OPENAI_TOOL_STREAM = _sse(
    _tool_chunk(
        {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "bash", "arguments": ""}}]}
    ),
    _tool_chunk({"tool_calls": [{"index": 0, "function": {"arguments": '{"command"'}}]}),
    _tool_chunk({"tool_calls": [{"index": 0, "function": {"arguments": ': "ls"}'}}]}),
    '{"id":"1","model":"m","choices":[],"usage":{"prompt_tokens":7,"completion_tokens":2}}',
)


@respx.mock
async def test_openai_forwards_tools_and_returns_calls() -> None:
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "model": "gpt-4o",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_9",
                                    "type": "function",
                                    "function": {"name": "bash", "arguments": '{"command": "ls"}'},
                                }
                            ],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    )
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k"))
    try:
        result = await p.call(
            "gpt-4o",
            [{"role": "user", "content": "list files"}],
            ProviderCallOptions(tools=TOOLS, tool_choice="auto", max_tokens=100),
        )
    finally:
        await p.aclose()
    body = json.loads(route.calls.last.request.content)
    assert body["tools"] == TOOLS
    assert body["tool_choice"] == "auto"
    assert result.content == ""
    assert result.tool_calls == [
        {
            "id": "call_9",
            "type": "function",
            "function": {"name": "bash", "arguments": '{"command": "ls"}'},
        }
    ]


@respx.mock
async def test_openai_streams_tool_call_fragments_into_one_call() -> None:
    """Streamed fragments reassemble into one complete call; nothing executes."""
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        return_value=httpx.Response(200, text=OPENAI_TOOL_STREAM)
    )
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k"))
    try:
        result = await p.call(
            "m", [{"role": "user", "content": "list files"}], ProviderCallOptions(stream=True, tools=TOOLS)
        )
    finally:
        await p.aclose()
    assert route.called
    assert result.content == ""
    assert result.tool_calls == [
        {
            "id": "call_1",
            "type": "function",
            "function": {"name": "bash", "arguments": '{"command": "ls"}'},
        }
    ]


@respx.mock
async def test_anthropic_non_stream() -> None:
    route = respx.post(f"{ANTHROPIC_BASE}/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "Hello from Claude"}],
                "usage": {"input_tokens": 8, "output_tokens": 4},
            },
        )
    )
    from outfall.providers.remote.anthropic import AnthropicConfig, AnthropicProvider

    p = AnthropicProvider(AnthropicConfig(name="claude", api_key="k"))
    try:
        result = await p.call(
            "claude-3",
            [
                {"role": "system", "content": "be terse"},
                {"role": "user", "content": "hi"},
            ],
        )
    finally:
        await p.aclose()
    assert route.called
    req = route.calls.last.request
    assert req.headers["anthropic-version"] == "2023-06-01"
    body = req.content.decode()
    assert '"system"' in body
    assert '"be terse"' in body
    assert result.content == "Hello from Claude"
    assert result.tokens_in == 8
    assert result.tokens_out == 4


ANTHROPIC_STREAM = "".join(
    [
        'data: {"type":"message_start","message":{"usage":{"input_tokens":6,"output_tokens":0}}}\n\n',
        'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Hel"}}\n\n',
        'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"lo"}}\n\n',
        'data: {"type":"message_delta","usage":{"output_tokens":2}}\n\n',
        "data: [DONE]\n\n",
    ]
)


@respx.mock
async def test_anthropic_stream() -> None:
    route = respx.post(f"{ANTHROPIC_BASE}/messages").mock(return_value=httpx.Response(200, text=ANTHROPIC_STREAM))
    from outfall.providers.remote.anthropic import AnthropicConfig, AnthropicProvider

    tokens: list[str] = []
    p = AnthropicProvider(AnthropicConfig(name="claude", api_key="k"))
    try:
        result = await p.call(
            "claude-3",
            [{"role": "user", "content": "hi"}],
            ProviderCallOptions(stream=True, on_token=tokens.append),
        )
    finally:
        await p.aclose()
    assert route.called
    assert tokens == ["Hel", "lo"]
    assert result.content == "Hello"
    assert result.tokens_in == 6
    assert result.tokens_out == 2


def _cfg(**overrides: object) -> ProviderConfig:
    base: dict = {
        "type": "openai-compat",
        "name": "deepseek",
        "apiKey": "sk-primary",
        "baseUrl": OPENAI_BASE,
        "models": ["deepseek-chat"],
        "enabled": True,
    }
    base.update(overrides)
    return ProviderConfig.model_validate(base)


@respx.mock
async def test_registry_multi_account_failover() -> None:
    respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        side_effect=[
            httpx.Response(500),
            httpx.Response(
                200,
                json={"model": "m", "choices": [], "usage": {"prompt_tokens": 1, "completion_tokens": 1}},
            ),
        ]
    )
    cfg = _cfg(
        accounts=[
            {"name": "fallback-account", "apiKey": "sk-fallback"},
        ]
    )
    reg = RemoteProviderRegistry()
    reg.register(cfg)
    try:
        assert reg.accounts("deepseek") == ["deepseek#1", "fallback-account"]
        result = await reg.call("deepseek", "deepseek-chat", [{"role": "user", "content": "hi"}])
        assert result.model == "m"
        # The failing account is recorded and put in cooldown; the successful one
        # is cleared. That is the property that matters — not the cursor, which
        # now starts each call from the first *available* account.
        health = reg.pool_health("deepseek")
        assert health is not None
        first, second = health.accounts
        assert first.status == "degraded" and first.calls == 1 and first.failures == 1
        assert second.status == "ok" and second.calls == 1 and second.failures == 0
        # The failing account is skipped on the next call while it cools down.
        assert not first.available()
    finally:
        await reg.aclose()


@respx.mock
async def test_registry_unknown_provider_raises() -> None:
    reg = RemoteProviderRegistry()
    with pytest.raises(KeyError):
        await reg.call("nope", "m", [])
    await reg.aclose()


@respx.mock
async def test_registry_build_anthropic() -> None:
    respx.post(f"{ANTHROPIC_BASE}/messages").mock(
        return_value=httpx.Response(200, json={"content": [], "usage": {"input_tokens": 0, "output_tokens": 0}})
    )
    cfg = ProviderConfig.model_validate(
        {
            "type": "anthropic",
            "name": "claude",
            "apiKey": "k",
            "models": ["claude-3"],
            "enabled": True,
        }
    )
    reg = RemoteProviderRegistry()
    reg.register(cfg)
    try:
        assert reg.list() == ["claude"]
        await reg.call("claude", "claude-3", [{"role": "user", "content": "hi"}])
    finally:
        await reg.aclose()


async def test_openai_compat_read_timeout_is_not_the_httpx_default() -> None:
    """A worker hosted off-box must not be killed by httpx's 5s default.

    This provider backs both remote providers and the remote-worker path
    (`local.provider: "openai"`). A codespace-hosted or slow-CPU worker can
    spend a minute on one turn, and a ReadTimeout there is indistinguishable
    from the worker being down — the 500 it produces says nothing about cause.
    """
    p = OpenAICompatProvider(OpenAICompatConfig(name="slow-worker", api_key="k", base_url="http://127.0.0.1:9/v1"))
    try:
        assert p._client.timeout.read is None
        assert p._client.timeout.connect == CONNECT_TIMEOUT_SEC
    finally:
        await p.aclose()


async def test_openai_compat_read_timeout_is_configurable() -> None:
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k", timeout_sec=42.0))
    try:
        assert p._client.timeout.read == 42.0
    finally:
        await p.aclose()


@respx.mock
async def test_a_transient_5xx_is_retried_before_any_token() -> None:
    """A 503 from a shared worker host must not kill the turn."""
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        side_effect=[
            httpx.Response(503, json={"error": "busy"}),
            httpx.Response(503, json={"error": "busy"}),
            httpx.Response(
                200,
                json={
                    "model": "m",
                    "choices": [{"message": {"role": "assistant", "content": "ok"}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                },
            ),
        ]
    )
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k", retry_transient=True))
    try:
        result = await p.call("m", [{"role": "user", "content": "hi"}])
    finally:
        await p.aclose()
    assert result.content == "ok"
    assert route.call_count == 3


@respx.mock
async def test_a_streaming_5xx_is_retried_before_the_first_chunk() -> None:
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        side_effect=[
            httpx.Response(503, json={"error": "busy"}),
            httpx.Response(200, text=OPENAI_STREAM),
        ]
    )
    tokens: list[str] = []
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k", retry_transient=True))
    try:
        await p.call(
            "m", [{"role": "user", "content": "hi"}], ProviderCallOptions(stream=True, on_token=tokens.append)
        )
    finally:
        await p.aclose()
    assert tokens == ["hel", "lo"]
    assert route.call_count == 2


@respx.mock
async def test_a_rate_limit_is_left_to_the_registry() -> None:
    """429 is an account signal: failover owns it, not a provider retry."""
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        return_value=httpx.Response(429, json={"error": "slow down"})
    )
    p = OpenAICompatProvider(OpenAICompatConfig(name="x", api_key="k", retry_transient=True))
    try:
        with pytest.raises(httpx.HTTPStatusError):
            await p.call("m", [{"role": "user", "content": "hi"}])
    finally:
        await p.aclose()
    assert route.call_count == 1
