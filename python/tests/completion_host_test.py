"""The completion host: bytes out are the protocol's bytes, calls come back parsed.

Everything here is respx-mocked — the suite stays hermetic, and the wire format
is asserted where it matters (inside the request body), not through a fake.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from outfall.contracts.tool_grammar import tool_call_grammar
from outfall.contracts.types import LocalModelConfig
from outfall.contracts.worker_protocol import render_worker_prompt
from outfall.providers.local.base import GenerateOptions, LoadOptions
from outfall.providers.local.completion_host import CompletionHostProvider

from .gbnf import parse_grammar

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
async def test_a_dead_endpoint_is_not_reported_as_ready() -> None:
    """`stats()` used to repeat the load flag, so a dead tunnel looked alive."""
    provider = await _provider()
    respx.get(f"{BASE}/models").mock(return_value=httpx.Response(530, text="<html>530</html>"))
    await provider.probe()
    stats = provider.stats()
    assert stats.status == "error"
    assert "530" in (stats.error or "")

    respx.get(f"{BASE}/models").mock(return_value=httpx.Response(200, json={"data": []}))
    provider._probe_at = 0
    await provider.probe()
    assert provider.stats().status == "ready"
    assert provider.stats().error is None
    await provider.unload()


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
async def test_a_tools_turn_carries_a_grammar_the_parser_agrees_with() -> None:
    """Phase 2: a malformed call is unsamplable, not merely rejected after.

    llama.cpp constrains sampling to this grammar, so the measured shape
    failure — a correct call followed by a fabricated tool result — cannot be
    produced at all (docs/history/ROADMAP.md §2).
    """
    route = respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, json=_completion(CALL_TEXT))
    )
    provider = await _provider()
    try:
        await provider.generate(MESSAGES, GenerateOptions(tools=TOOLS))
    finally:
        await provider.unload()

    sent = json.loads(route.calls[0].request.content)
    assert sent["grammar"] == tool_call_grammar(TOOLS)
    # The grammar describes the tools this very request offered; a stale or
    # pooled grammar would constrain the model to the wrong tool set.
    grammar = parse_grammar(sent["grammar"])
    # CALL_TEXT is the bare JSON array — the shape the dataset trains and the
    # shape the parser sees even when a model emits the special tokens.
    assert grammar.accepts(CALL_TEXT) is True
    assert grammar.accepts(CALL_TEXT + "\nResult: ok") is False


@respx.mock
async def test_a_text_turn_carries_no_grammar() -> None:
    """No tools, nothing to shape. A grammar here would only be a new way to fail."""
    route = respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, json=_completion("Paris"))
    )
    provider = await _provider()
    try:
        await provider.generate(MESSAGES, GenerateOptions())
    finally:
        await provider.unload()

    assert "grammar" not in json.loads(route.calls[0].request.content)


@respx.mock
async def test_the_grammar_can_be_switched_off_without_a_code_change() -> None:
    """Two real reasons: the release bar is measured both ways, and a host that
    rejects an unknown `grammar` field has to stay usable."""
    route = respx.post(f"{BASE}/completions").mock(
        return_value=httpx.Response(200, json=_completion(CALL_TEXT))
    )
    provider = CompletionHostProvider(BASE, "phi4-mini", grammar=False)
    await provider.load("phi4-mini", LoadOptions(n_ctx=4096))
    try:
        result = await provider.generate(MESSAGES, GenerateOptions(tools=TOOLS))
    finally:
        await provider.unload()

    assert "grammar" not in json.loads(route.calls[0].request.content)
    # The parser is still the authority, so the call is relayed either way.
    assert result.tool_calls


def test_the_config_flag_reaches_the_host() -> None:
    """`local.grammar: false` must actually turn it off at the provider."""
    import asyncio

    from outfall.contracts.types import LocalModelConfig
    from outfall.core.router import Outfall

    async def build(grammar: bool) -> CompletionHostProvider:
        cfg = LocalModelConfig(
            provider="completions",
            modelPath="worker.gguf",
            nCtx=4096,
            baseUrl=BASE,
            grammar=grammar,
        )
        host = await Outfall._build_local(cfg)
        assert isinstance(host, CompletionHostProvider)
        return host

    async def check() -> None:
        on = await build(True)
        off = await build(False)
        try:
            assert on.grammar is True
            assert off.grammar is False
        finally:
            # Each build opens an httpx client; leaving them open warns and
            # leaks sockets into whatever test runs next.
            await on.unload()
            await off.unload()

    asyncio.run(check())
    assert LocalModelConfig(
        provider="completions", modelPath="w.gguf", nCtx=4096, baseUrl=BASE
    ).grammar is True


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
