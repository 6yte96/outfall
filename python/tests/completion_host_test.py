"""The completion host: bytes out are the protocol's bytes, calls come back parsed.

Everything here is respx-mocked — the suite stays hermetic, and the wire format
is asserted where it matters (inside the request body), not through a fake.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from outfall.contracts.types import LocalModelConfig
from outfall.contracts.worker_protocol import render_worker_prompt
from outfall.providers.local.base import GenerateOptions, LoadOptions
from outfall.providers.local.completion_host import CompletionHostProvider

BASE = "http://worker.test/v1"
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_current_weather",
            "description": "Get the current weather in a given city",
            "parameters": {"type": "object", "properties": {"city": {"type": "string"}}},
        },
    }
]
MESSAGES = [{"role": "user", "content": "Weather in Paris?"}]
CALL_TEXT = '[{"name": "get_current_weather", "arguments": {"city": "Paris"}}]'


def _completion(text: str, *, finish: str = "stop", tokens_in: int = 90, tokens_out: int = 20) -> dict:
    return {
        "choices": [{"text": text, "finish_reason": finish}],
        "usage": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out},
    }


async def _provider() -> CompletionHostProvider:
    provider = CompletionHostProvider(BASE, "phi4-mini")
    await provider.load("phi4-mini", LoadOptions(n_ctx=8192))
    return provider


@respx.mock
async def test_host_call_becomes_a_structured_tool_call() -> None:
    respx.post(f"{BASE}/completions").mock(return_value=httpx.Response(200, json=_completion(CALL_TEXT)))
    provider = await _provider()
    try:
        result = await provider.generate(MESSAGES, GenerateOptions(tools=TOOLS))
    finally:
        await provider.unload()
    assert result.tool_calls == [
        {
            "id": "call_0",
            "type": "function",
            "function": {"name": "get_current_weather", "arguments": '{"city":"Paris"}'},
        }
    ]
    # The call text is the call: it must not also surface as content.
    assert result.text == ""
    assert result.finish_reason == "tool_calls"
    assert (result.tokens_in, result.tokens_out) == (90, 20)


@respx.mock
async def test_host_sends_the_protocol_bytes() -> None:
    """The prompt on the wire is the renderer's output — that is the whole design."""
    route = respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, json=_completion("Paris."))
    )
    provider = await _provider()
    try:
        await provider.generate(MESSAGES, GenerateOptions(tools=TOOLS))
    finally:
        await provider.unload()
    sent = json.loads(route.calls[0].request.content)
    assert sent["prompt"] == render_worker_prompt(MESSAGES, TOOLS)
    assert "<|tool|>[{" in sent["prompt"]
    assert sent["stop"] == ["<|end|>"]


@respx.mock
async def test_host_prose_passes_through_as_text() -> None:
    respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, json=_completion("You would need a weather service."))
    )
    provider = await _provider()
    try:
        result = await provider.generate(MESSAGES, GenerateOptions(tools=TOOLS))
    finally:
        await provider.unload()
    assert result.tool_calls == []
    assert result.text == "You would need a weather service."
    assert result.finish_reason == "stop"


@respx.mock
async def test_a_tool_turn_is_not_streamed() -> None:
    """A call is the whole reply, so streaming its prefix would double it.

    The gateway writes `result.text` after the stream, then emits tool calls. If
    the provider had streamed the call text, the harness would see the JSON as
    content *and* as a call.
    """
    respx.post(f"{BASE}/completions").mock(return_value=httpx.Response(200, json=_completion(CALL_TEXT)))
    seen: list[str] = []
    provider = await _provider()
    try:
        result = await provider.generate(
            MESSAGES, GenerateOptions(tools=TOOLS, on_token=seen.append)
        )
    finally:
        await provider.unload()
    assert seen == []
    assert result.tool_calls != []
    assert result.text == ""


@respx.mock
async def test_a_text_turn_streams() -> None:
    body = (
        'data: {"choices": [{"text": "Paris", "finish_reason": null}]}\n\n'
        'data: {"choices": [{"text": ".", "finish_reason": "stop"}], '
        '"usage": {"prompt_tokens": 12, "completion_tokens": 2}}\n\n'
        "data: [DONE]\n\n"
    )
    respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    )
    seen: list[str] = []
    provider = await _provider()
    try:
        result = await provider.generate(
            [{"role": "user", "content": "Capital of France?"}],
            GenerateOptions(on_token=seen.append),
        )
    finally:
        await provider.unload()
    assert seen == ["Paris", "."]
    assert result.text == "Paris."
    assert (result.tokens_in, result.tokens_out) == (12, 2)


@respx.mock
async def test_length_is_reported_not_hidden() -> None:
    respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, json=_completion("The capital of Fr", finish="length"))
    )
    provider = await _provider()
    try:
        result = await provider.generate(MESSAGES, GenerateOptions(max_tokens=4))
    finally:
        await provider.unload()
    assert result.finish_reason == "length"


async def test_completion_host_read_timeout_is_not_the_httpx_default() -> None:
    provider = CompletionHostProvider(BASE, "phi4-mini")
    try:
        assert provider._client.timeout.read is None
    finally:
        await provider.unload()


@respx.mock
async def test_api_key_is_sent_when_configured() -> None:
    """A completion host behind a proxy authenticates with the worker's key."""
    route = respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, json=_completion("ok"))
    )
    provider = CompletionHostProvider(BASE, "phi4-mini", api_key="worker-token")
    await provider.load("phi4-mini", LoadOptions(n_ctx=8192))
    try:
        await provider.generate([{"role": "user", "content": "hi"}], GenerateOptions())
    finally:
        await provider.unload()
    assert route.calls[0].request.headers["authorization"] == "Bearer worker-token"


async def test_stats_reports_the_configured_context() -> None:
    provider = await _provider()
    try:
        stats = provider.stats()
    finally:
        await provider.unload()
    assert stats.status == "ready"
    assert stats.context_max == 8192
    assert stats.model_id == "phi4-mini"


def test_config_requires_a_base_url_for_a_completion_host() -> None:
    with pytest.raises(ValueError, match="baseUrl"):
        LocalModelConfig.model_validate(
            {"provider": "completions", "modelPath": "phi4-mini", "nCtx": 8192}
        )
    cfg = LocalModelConfig.model_validate(
        {
            "provider": "completions",
            "modelPath": "phi4-mini",
            "nCtx": 8192,
            "baseUrl": "http://127.0.0.1:18080/v1",
        }
    )
    assert cfg.base_url == "http://127.0.0.1:18080/v1"
