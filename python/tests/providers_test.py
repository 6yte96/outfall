"""Tests for M3: OpenAI-compat + Anthropic providers and the registry (respx-mocked)."""

from __future__ import annotations

import httpx
import pytest
import respx

from alone_router.contracts import ProviderConfig
from alone_router.providers.registry import RemoteProviderRegistry
from alone_router.providers.remote.anthropic import ANTHROPIC_BASE
from alone_router.providers.remote.base import ProviderCallOptions
from alone_router.providers.remote.openai_compat import OpenAICompatConfig, OpenAICompatProvider

OPENAI_BASE = "https://api.openai.com/v1"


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
    from alone_router.providers.remote.anthropic import AnthropicConfig, AnthropicProvider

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
    from alone_router.providers.remote.anthropic import AnthropicConfig, AnthropicProvider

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
