"""The harness integration surface.

An external agent harness drives this router over the OpenAI/Anthropic-
compatible endpoints. These tests pin the contract it relies on:

- the capability document says what is honoured, so an adapter can be written
  against the real surface instead of a guess;
- parameters the router cannot honour are **rejected**, not silently dropped —
  the same failure class as the `num_ctx` bug, where a client asked for
  something and got different behaviour with no error;
- tools are **relayed**, never executed: definitions and history go through,
  calls come back, and nothing runs server-side;
- the privacy gate still applies on the path a harness actually uses.
"""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from outfall.core.router import Outfall, RouterDeps
from outfall.gateway.gateway import LlmGateway
from outfall.gateway.openai import (
    IGNORED_FIELD_NOTES,
    SUPPORTED_PARAMS,
    relay_messages_from_openai,
    unsupported_params,
    validate_stream_options,
    validate_tools,
)
from outfall.providers.local.base import GenerateResult
from outfall.providers.local.base import LoadOptions as LocalLoadOptions
from outfall.providers.local.completion_host import CompletionHostProvider
from outfall.providers.remote.base import (
    IRemoteProvider,
    ProviderCallOptions,
    ProviderCallResult,
)

from .helpers import FakeLocal, FakeRemote

AUTH = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}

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


def _call(call_id: str = "call_1", command: str = "ls") -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": "bash", "arguments": f'{{"command": "{command}"}}'},
    }


class _ExplodingRemote(IRemoteProvider):
    """Streams a prefix, then fails — the case SSE cannot take back."""

    type = "openai-compat"
    name = "primary"

    def __init__(self) -> None:
        self.calls = 0

    async def call(
        self,
        model: str,
        messages: list[dict],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        self.calls += 1
        if options and options.on_token:
            for chunk in ("first ", "second"):
                maybe = options.on_token(chunk)
                if maybe is not None:
                    await maybe
        raise RuntimeError("connection reset by peer")


def _cfg_path(tmp_path, extra: dict | None = None) -> str:
    body = {
        "privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True},
        **(extra or {}),
    }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(body, f)
    return p


async def _start(tmp_path, *, local=None, remotes=None):
    router = await Outfall.init(
        _cfg_path(tmp_path), RouterDeps(local=local or FakeLocal(["ok"]), remotes=remotes or [])
    )
    gw = LlmGateway(router, port=0, auth_token="test-token")
    await gw.start()
    return gw, router, gw.url


async def _post(
    base: str,
    payload: dict,
    path: str = "/v1/chat/completions",
    headers: dict | None = None,
) -> httpx.Response:
    async with httpx.AsyncClient(timeout=30) as client:
        return await client.post(
            f"{base}{path}", headers={**AUTH, **(headers or {})}, content=json.dumps(payload)
        )


# ---------------------------------------------------------------------------
# Capability document
# ---------------------------------------------------------------------------


async def test_capabilities_endpoint_is_auth_gated(tmp_path) -> None:
    gw, router, base = await _start(tmp_path)
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/v1/capabilities")
        assert res.status_code == 401
    finally:
        await gw.close()
        await router.stop()


async def test_capabilities_describe_the_real_surface(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["Paris"]))
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/v1/capabilities", headers=AUTH)
        assert res.status_code == 200
        data = res.json()

        chat = data["chat_completions"]
        assert chat["path"] == "/v1/chat/completions"
        assert chat["rejects_unknown_params"] is True
        # Whatever it claims to support, the router really does accept.
        assert set(chat["supports"]) == set(SUPPORTED_PARAMS)
        for name in chat["supports"]:
            assert name not in IGNORED_FIELD_NOTES, f"{name} is claimed supported but listed unsupported"

        assert data["tools"]["supported"] is True
        assert "executes nothing" in data["tools"]["relay"]
        assert "deterministic" in data["privacy"]["redaction"]
        assert "router" in data["models"]
        assert data["anthropic_messages"]["path"] == "/v1/messages"
        assert "tools" in data["anthropic_messages"]["supports"]
        assert "metadata" in data["anthropic_messages"]["accepted_noop"]
        assert "user" in data["chat_completions"]["accepted_noop"]
        assert data["responses"]["path"] == "/v1/responses"
        assert "stateless" in data["responses"]["state"]
        assert "custom_tool_call" in data["responses"]["tools"]
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# Reject, never silently drop
# ---------------------------------------------------------------------------


def test_unsupported_params_detects_unknown_fields() -> None:
    assert unsupported_params({"model": "router", "messages": []}) == []
    # tools/tool_choice and the common sampling fields are honoured now.
    assert unsupported_params(
        {
            "tools": [],
            "tool_choice": "auto",
            "parallel_tool_calls": False,
            "stop": ["x"],
            "seed": 1,
            "top_p": 0.9,
        }
    ) == []
    assert unsupported_params({"presence_penalty": 0.1}) == ["presence_penalty"]


def test_validate_tools_names_the_problem() -> None:
    assert validate_tools(TOOLS) is None
    assert validate_tools([]) is None
    assert "array" in (validate_tools("nope") or "")
    assert "type" in (validate_tools([{"type": "web_search"}]) or "")
    assert "name" in (validate_tools([{"type": "function", "function": {}}]) or "")


def test_relay_messages_preserve_tool_history() -> None:
    """Assistant tool_calls and tool results survive the flatten, unlike the
    prose flatten, which exists to strip a chat down to text."""
    out = relay_messages_from_openai(
        [
            {"role": "system", "content": "be terse"},
            {"role": "user", "content": "list files"},
            {"role": "assistant", "content": "", "tool_calls": [_call()]},
            {"role": "tool", "tool_call_id": "call_1", "content": "a.py\nb.py"},
        ]
    )
    assert out[0] == {"role": "system", "content": "be terse"}
    assert out[2]["content"] == ""
    assert out[2]["tool_calls"][0]["function"]["name"] == "bash"
    assert out[2]["tool_calls"][0]["function"]["arguments"] == '{"command": "ls"}'
    assert out[3] == {"role": "tool", "tool_call_id": "call_1", "content": "a.py\nb.py"}


def test_relay_messages_reject_unknown_roles() -> None:
    with pytest.raises(ValueError, match="function"):
        relay_messages_from_openai([{"role": "function", "name": "x", "content": "y"}])


async def test_an_image_part_is_refused_not_silently_dropped(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "what is this?"},
                            {
                                "type": "image_url",
                                "image_url": {"url": "data:image/png;base64,eA=="},
                            },
                        ],
                    }
                ],
            },
        )
        assert res.status_code == 400
        assert "image_url" in res.json()["error"]["message"]
        assert res.json()["error"]["param"] == "messages"
    finally:
        await gw.close()
        await router.stop()


async def test_bad_tools_are_rejected_with_the_reason(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "tools": [{"type": "function", "function": {}}],
            },
        )
        assert res.status_code == 400
        err = res.json()["error"]
        assert err["param"] == "tools"
        assert "name" in err["message"]
    finally:
        await gw.close()
        await router.stop()


async def test_tools_reach_the_worker_and_calls_come_back(tmp_path) -> None:
    """The harness owns the loop: definitions go in, calls come out, nothing runs."""
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {"model": "router", "messages": [{"role": "user", "content": "list files"}], "tools": TOOLS},
        )
        assert res.status_code == 200
        choice = res.json()["choices"][0]
        assert choice["finish_reason"] == "tool_calls"
        assert choice["message"]["tool_calls"] == [_call()]
        # The definition reached the model unchanged…
        assert local.last_options is not None
        assert local.last_options.tools == TOOLS
        # …and the router did not become an executor: the call is relayed.
        # The harness system prompt is replaced with the relay prompt, which
        # must tell the worker what the tools are for — the prose prompt says
        # "answer directly" and makes a small model describe the call instead.
        assert local.prompt_history[-1][0]["role"] == "system"
        prompt = local.prompt_history[-1][0]["content"]
        assert "local worker inside Outfall" in prompt
        assert "offered tools" in prompt
        assert "call" in prompt
    finally:
        await gw.close()
        await router.stop()


async def test_a_completion_host_worker_returns_a_structured_call(tmp_path) -> None:
    """A host that only completes still yields tool calls.

    This is the arrangement the product runs on: the worker host renders nothing
    and parses nothing, outfall sends the protocol bytes and reads the reply, and
    the harness receives a normal OpenAI-shaped call. The host here is a real
    `CompletionHostProvider` talking to a mocked llama.cpp-style endpoint — the
    fake is the *network*, not the worker. respx is scoped to that one route
    because this test also makes real requests to its own gateway.
    """
    worker_response = httpx.Response(
        200,
        json={
            "choices": [
                {
                    "text": '[{"name": "bash", "arguments": {"command": "ls"}}]',
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 120, "completion_tokens": 18},
        },
    )
    host = CompletionHostProvider("http://worker.test/v1", "phi4-mini")
    await host.load("phi4-mini", LocalLoadOptions(n_ctx=8192))
    with respx.mock(assert_all_mocked=False) as mock:
        mock.post("http://worker.test/v1/completions").mock(return_value=worker_response)
        gw, router, base = await _start(tmp_path, local=host)
        # respx auto-mocks *unmatched* requests with an empty 200 when
        # assert_all_mocked is off, so this test's own calls to its gateway need
        # an explicit pass-through: the fake here is one host, not the network.
        mock.route(url__startswith=base).pass_through()
        try:
            res = await _post(
                base,
                {
                    "model": "router",
                    "messages": [{"role": "user", "content": "list files"}],
                    "tools": TOOLS,
                },
            )
            assert res.status_code == 200
            choice = res.json()["choices"][0]
            assert choice["finish_reason"] == "tool_calls"
            calls = choice["message"]["tool_calls"]
            assert calls[0]["function"]["name"] == "bash"
            assert json.loads(calls[0]["function"]["arguments"]) == {"command": "ls"}
            # The call is not also prose the harness would have to parse.
            assert choice["message"].get("content") in (None, "")
        finally:
            await gw.close()
            await router.stop()


async def test_tool_history_is_preserved_for_the_worker(tmp_path) -> None:
    """A continuation turn carries the assistant's call and the tool result."""
    history = [
        {"role": "user", "content": "list files"},
        {"role": "assistant", "content": "", "tool_calls": [_call()]},
        {"role": "tool", "tool_call_id": "call_1", "content": "a.py\nb.py"},
    ]
    local = FakeLocal(["Two files: a.py and b.py."])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(base, {"model": "router", "messages": history, "tools": TOOLS})
        assert res.status_code == 200
        sent = local.prompt_history[-1]
        assert sent[-1]["role"] == "tool"
        assert sent[-1]["tool_call_id"] == "call_1"
        assert sent[-2]["tool_calls"][0]["function"]["name"] == "bash"
    finally:
        await gw.close()
        await router.stop()


ANTHROPIC_TOOLS = [
    {
        "name": "bash",
        "description": "Run a shell command",
        "input_schema": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    }
]


async def test_anthropic_tools_are_relayed_as_tool_use_blocks(tmp_path) -> None:
    """An Anthropic harness gets the same relay as an OpenAI one.

    The definition is converted for the worker; the worker's call comes back as
    an Anthropic `tool_use` content block with an object `input`, and the
    harness — not the router — executes it.
    """
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "max_tokens": 256,
                "messages": [{"role": "user", "content": "list files"}],
                "tools": ANTHROPIC_TOOLS,
            },
            path="/v1/messages",
            headers={"x-api-key": "test-token", "anthropic-version": "2023-06-01"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["stop_reason"] == "tool_use"
        use = next(block for block in data["content"] if block["type"] == "tool_use")
        assert use["name"] == "bash"
        assert use["input"] == {"command": "ls"}
        # The worker saw the OpenAI-shaped definition.
        assert local.last_options is not None
        assert local.last_options.tools[0]["function"]["name"] == "bash"
    finally:
        await gw.close()
        await router.stop()


async def test_anthropic_tool_history_survives_the_conversion(tmp_path) -> None:
    """assistant tool_use + user tool_result become a paired call and result."""
    history = [
        {"role": "user", "content": "list files"},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "I will inspect the tree."},
                {
                    "type": "tool_use",
                    "id": "t1",
                    "name": "bash",
                    "input": {"command": "ls"},
                },
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "t1",
                    "content": [{"type": "text", "text": "a.py\nb.py"}],
                }
            ],
        },
    ]
    local = FakeLocal(["Two files: a.py and b.py."])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "max_tokens": 256,
                "messages": history,
                "tools": ANTHROPIC_TOOLS,
            },
            path="/v1/messages",
            headers={"x-api-key": "test-token", "anthropic-version": "2023-06-01"},
        )
        assert res.status_code == 200
        sent = local.prompt_history[-1]
        tool_message = next(m for m in sent if m.get("role") == "tool")
        assert tool_message["tool_call_id"] == "t1"
        assert tool_message["content"] == "a.py\nb.py"
        assistant = next(m for m in sent if m.get("tool_calls"))
        assert assistant["tool_calls"][0]["function"]["name"] == "bash"
        assert json.loads(assistant["tool_calls"][0]["function"]["arguments"]) == {
            "command": "ls"
        }
    finally:
        await gw.close()
        await router.stop()


async def test_anthropic_count_tokens_is_an_advisory_estimate(tmp_path) -> None:
    """Anthropic clients budget before a turn; a 404 makes them guess."""
    local = FakeLocal(["should not run"])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "list files"}],
                "system": "You are a harness.",
                "tools": ANTHROPIC_TOOLS,
            },
            path="/v1/messages/count_tokens",
            headers={"x-api-key": "test-token", "anthropic-version": "2023-06-01"},
        )
        assert res.status_code == 200
        data = res.json()
        assert isinstance(data["input_tokens"], int)
        assert data["input_tokens"] > 0
        assert local.prompt_history == [], "counting must not run the worker"
    finally:
        await gw.close()
        await router.stop()


async def test_anthropic_streams_tool_use_as_input_json_delta(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        chunks: list[str] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/messages",
            headers={**AUTH, "x-api-key": "test-token", "anthropic-version": "2023-06-01"},
            content=json.dumps(
                {
                    "model": "router",
                    "max_tokens": 256,
                    "messages": [{"role": "user", "content": "list files"}],
                    "tools": ANTHROPIC_TOOLS,
                    "stream": True,
                }
            ),
        ) as res:
            assert res.status_code == 200
            async for line in res.aiter_lines():
                if line.startswith("data:"):
                    chunks.append(line[5:].strip())
        joined = "\n".join(chunks)
        assert '"type":"tool_use"' in joined
        assert '"type":"input_json_delta"' in joined
        assert '"stop_reason":"tool_use"' in joined
    finally:
        await gw.close()
        await router.stop()


async def test_anthropic_tool_choice_disable_parallel_is_honored(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "max_tokens": 256,
                "messages": [{"role": "user", "content": "list files"}],
                "tools": ANTHROPIC_TOOLS,
                "tool_choice": {"type": "any", "disable_parallel_tool_use": True},
            },
            path="/v1/messages",
            headers={"x-api-key": "test-token", "anthropic-version": "2023-06-01"},
        )
        assert res.status_code == 200
        assert local.last_options is not None
        assert local.last_options.tool_choice == "required"
        assert local.last_options.parallel_tool_calls is False
    finally:
        await gw.close()
        await router.stop()


async def test_streaming_relays_tool_calls_and_finishes_with_tool_calls(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        chunks: list[dict] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/chat/completions",
            headers=AUTH,
            content=json.dumps(
                {
                    "model": "router",
                    "messages": [{"role": "user", "content": "list files"}],
                    "tools": TOOLS,
                    "stream": True,
                }
            ),
        ) as res:
            assert res.status_code == 200
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                chunks.append(json.loads(payload))
        tool_deltas = [
            c["choices"][0]["delta"]["tool_calls"]
            for c in chunks
            if c["choices"][0]["delta"].get("tool_calls")
        ]
        assert tool_deltas, "tool calls must be relayed on the stream"
        assert tool_deltas[-1][0]["index"] == 0
        assert tool_deltas[-1][0]["function"]["name"] == "bash"
        final = [c for c in chunks if "outfall" in c]
        assert final[-1]["choices"][0]["finish_reason"] == "tool_calls"
    finally:
        await gw.close()
        await router.stop()


async def test_relay_refuses_a_turn_the_worker_context_cannot_hold(tmp_path) -> None:
    """No silent truncation.

    A runtime that cannot hold the prompt drops part of it, and the model then
    answers from a half-rendered tool set — the `num_ctx` failure class. The turn
    is refused with the numbers in it, and nothing reaches the runtime.
    """
    local = FakeLocal(["should never run"], context_max=1024)
    gw, router, base = await _start(tmp_path, local=local)
    # The shipped default nCtx is 16384 (Ollama); pin the config below the 4096
    # cutoff so the runtime's reported ceiling is the authoritative one here.
    router.config.local.n_ctx = 1024
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "x" * 8000}],
                "tools": TOOLS,
            },
        )
        assert res.status_code == 400
        err = res.json()["error"]
        assert err["type"] == "invalid_request_error"
        assert "1024" in err["message"]
        assert local.prompt_history == []
    finally:
        await gw.close()
        await router.stop()


async def test_a_prose_turn_too_big_for_the_worker_is_refused_not_truncated(tmp_path) -> None:
    """The no-silent-truncation rule is not only for tool turns.

    A prose worker still has to read the request to answer or write a brief.
    If the prompt does not fit, the runtime would drop the middle; the router
    refuses with the numbers instead.
    """
    local = FakeLocal(["should never run"], context_max=1024)
    gw, router, base = await _start(tmp_path, local=local)
    router.config.local.n_ctx = 1024
    try:
        res = await _post(
            base,
            {"model": "router", "messages": [{"role": "user", "content": "x" * 8000}]},
        )
        assert res.status_code == 400
        assert "1024" in res.json()["error"]["message"]
        assert local.prompt_history == []
    finally:
        await gw.close()
        await router.stop()


async def test_relay_serves_a_turn_that_fits_the_worker_context(tmp_path) -> None:
    """The guard is a fit check, not a blanket refusal."""
    local = FakeLocal(["fine"])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "list files"}],
                "tools": TOOLS,
            },
        )
        assert res.status_code == 200
        assert len(local.prompt_history) == 1
    finally:
        await gw.close()
        await router.stop()


async def test_a_large_harness_history_is_compacted_instead_of_refused(tmp_path) -> None:
    """A small worker gets a bounded state, not a 400 for the whole loop.

    The old request is preserved, old turns are dropped, and the response says
    what happened in `outfall.context` so a harness can see it did not get a
    silent truncation.
    """
    local = FakeLocal(["done"], context_max=2048)
    gw, router, base = await _start(tmp_path, local=local)
    router.config.local.n_ctx = 2048
    messages: list[dict] = [{"role": "user", "content": "task: fix the failing test"}]
    for index in range(20):
        messages.append({"role": "assistant", "content": f"step {index} " + "y" * 120})
        messages.append({"role": "user", "content": f"next {index}"})
    messages.append(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "bash", "arguments": '{"command":"pytest"}'},
                }
            ],
        }
    )
    messages.append({"role": "tool", "tool_call_id": "c1", "content": "z" * 20000})
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": messages,
                "tools": TOOLS,
            },
        )
        assert res.status_code == 200
        payload = res.json()
        assert payload["choices"][0]["message"]["content"] == "done"
        context = payload["outfall"]["context"]
        assert context["fits"] is True
        assert context["droppedMessages"] > 0 or context["compactedResults"] > 0
        sent = local.prompt_history[-1]
        assert sent[0]["role"] == "system"
        assert "task: fix the failing test" in sent[0]["content"]
        tool = next(m for m in sent if m.get("role") == "tool")
        assert len(tool["content"]) < 20000
        assert "Outfall compacted this tool result" in tool["content"]
    finally:
        await gw.close()
        await router.stop()


async def test_a_large_tool_surface_is_narrowed_and_reported(tmp_path) -> None:
    """A 60-tool harness does not get a 400 for its own stock profile.

    The surface is compacted, then narrowed by relevance; the response names
    what was left out so the harness can narrow its own tool set if the task
    needed a dropped one.
    """
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])], context_max=2048)
    gw, router, base = await _start(tmp_path, local=local)
    router.config.local.n_ctx = 2048
    tools = [TOOLS[0]]
    for index in range(60):
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": f"tool_{index}",
                    "description": f"Tool number {index}. " + "Long schema prose. " * 40,
                    "parameters": {
                        "type": "object",
                        "properties": {f"arg_{index}": {"type": "string"}},
                    },
                },
            }
        )
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "use bash to list files"}],
                "tools": tools,
            },
        )
        assert res.status_code == 200
        context = res.json()["outfall"]["context"]
        assert context["prunedTools"], "the surface should have been narrowed"
        assert context["compactedTools"] is True
        assert local.last_options is not None
        assert len(local.last_options.tools) < len(tools)
    finally:
        await gw.close()
        await router.stop()


async def test_openai_tool_choice_and_parallel_are_passed_to_the_worker(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "list files"}],
                "tools": TOOLS,
                "tool_choice": "required",
                "parallel_tool_calls": False,
            },
        )
        assert res.status_code == 200
        assert local.last_options is not None
        assert local.last_options.tool_choice == "required"
        assert local.last_options.parallel_tool_calls is False
    finally:
        await gw.close()
        await router.stop()


async def test_a_named_tool_choice_narrows_the_worker_surface(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "list files"}],
                "tools": TOOLS,
                "tool_choice": {"type": "function", "function": {"name": "bash"}},
            },
        )
        assert res.status_code == 200
        assert local.last_options is not None
        assert [t["function"]["name"] for t in local.last_options.tools] == ["bash"]
    finally:
        await gw.close()
        await router.stop()


async def test_relay_caps_output_to_the_room_the_context_has_left(tmp_path) -> None:
    """A 32K output request is trimmed to the window, not passed through.

    Nothing is invented: the cap is the honest maximum the worker's context can
    hold after the prompt, and reaching it is reported as `length`.
    """
    local = FakeLocal([GenerateResult(text="partial", finish_reason="length")])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "list files"}],
                "max_tokens": 32768,
            },
        )
        assert res.status_code == 200
        assert local.last_options is not None
        assert local.last_options.max_tokens < 32768
        assert res.json()["choices"][0]["finish_reason"] == "length"
    finally:
        await gw.close()
        await router.stop()


async def test_local_relay_streams_tokens_as_they_are_generated(tmp_path) -> None:
    """A CPU-bound turn must not sit silent.

    The provider streams into `on_token`, so the SSE carries deltas while the
    model is still generating instead of one blob at the end.
    """
    local = FakeLocal(["hello there friend"])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        deltas: list[str] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/chat/completions",
            headers=AUTH,
            content=json.dumps(
                {
                    "model": "router",
                    "messages": [{"role": "user", "content": "greet me"}],
                    "tools": TOOLS,
                    "stream": True,
                }
            ),
        ) as res:
            assert res.status_code == 200
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                delta = json.loads(payload)["choices"][0]["delta"].get("content")
                if delta:
                    deltas.append(delta)
        assert "".join(deltas) == "hello there friend"
        assert len(deltas) > 1, "tokens should arrive as they are generated"
    finally:
        await gw.close()
        await router.stop()


async def test_a_tool_turn_stays_local_even_when_a_remote_is_configured(tmp_path) -> None:
    """The harness conversation is the private task, not a handover.

    A tools turn carries the harness system prompt, tool history and results.
    There is no worker-authored slice to send, so the remote is not called at
    all — the local worker relays the call and the harness owns the loop.
    """
    remote = FakeRemote("openai", result="done", tool_calls=[_call()])
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [
                    {"role": "user", "content": "mail alice@corp.com the listing"},
                    {"role": "tool", "tool_call_id": "call_1", "content": "copied alice@corp.com"},
                ],
                "tools": TOOLS,
            },
        )
        assert res.status_code == 200
        assert remote.calls == []
        choice = res.json()["choices"][0]
        assert choice["message"]["tool_calls"][0]["function"]["name"] == "bash"
    finally:
        await gw.close()
        await router.stop()


async def test_stop_sequences_apply_locally_but_never_cross_a_delegation(tmp_path) -> None:
    """A caller's stop text is not part of the worker-authored handover.

    Forwarding `stop` to a provider would put caller text on the wire without
    the gate or a crossing record. It applies to the local worker; on a prose
    turn that delegates, it stays here. A tool turn is local, so it applies
    there too.
    """
    local = FakeLocal(["DELEGATE write a short poem about rain"])
    remote = FakeRemote("openai")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "write me something"}],
                "stop": ["SECRET-END"],
            },
        )
        assert res.status_code == 200
        assert local.last_options is not None
        assert local.last_options.stop == ["SECRET-END"]
        assert remote.options[0] is not None
        assert remote.options[0].stop is None, "caller stop text must not cross"
        assert "SECRET-END" not in json.dumps(remote.calls)
    finally:
        await gw.close()
        await router.stop()


@pytest.mark.parametrize("field", ["logprobs", "presence_penalty"])
async def test_other_unhonoured_fields_are_rejected(tmp_path, field: str) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        payload: dict = {"model": "router", "messages": [{"role": "user", "content": "hi"}], field: []}
        res = await _post(base, payload)
        assert res.status_code == 400, f"{field} should be rejected"
        assert field in res.json()["error"]["message"]
    finally:
        await gw.close()
        await router.stop()


def test_stream_options_validator() -> None:
    assert validate_stream_options({"include_usage": True}) is None
    assert "key" in (validate_stream_options({"include_usage": True, "chunk_size": 1}) or "")
    assert "boolean" in (validate_stream_options({"include_usage": "yes"}) or "")
    assert "object" in (validate_stream_options(True) or "")


async def test_store_false_and_include_usage_are_accepted(tmp_path) -> None:
    """A harness that sends OpenAI's housekeeping fields is not punished.

    Both are honoured by construction: nothing is persisted, and usage rides
    the final chunk — so neither is a silent lie.
    """
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "store": False,
                "stream_options": {"include_usage": True},
            },
        )
        assert res.status_code == 200
    finally:
        await gw.close()
        await router.stop()


async def test_store_true_is_refused_not_ignored(tmp_path) -> None:
    """`store: true` asks for something that does not exist here."""
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(
            base,
            {"model": "router", "messages": [{"role": "user", "content": "hi"}], "store": True},
        )
        assert res.status_code == 400
        assert res.json()["error"]["param"] == "store"
    finally:
        await gw.close()
        await router.stop()


async def test_supported_params_are_accepted(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["Paris"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "temperature": 0.2,
                "max_tokens": 128,
                "stream": False,
            },
        )
        assert res.status_code == 200
        assert res.json()["choices"][0]["message"]["content"] == "Paris"
    finally:
        await gw.close()
        await router.stop()


async def test_response_format_text_is_a_noop_but_a_schema_is_refused(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        text = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {"type": "text"},
            },
        )
        assert text.status_code == 200
        schema = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "response_format": {"type": "json_object"},
            },
        )
        assert schema.status_code == 400
        assert schema.json()["error"]["param"] == "response_format"
    finally:
        await gw.close()
        await router.stop()


async def test_max_completion_tokens_is_accepted(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["Paris"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "max_completion_tokens": 256,
            },
        )
        assert res.status_code == 200
    finally:
        await gw.close()
        await router.stop()


async def test_anthropic_surface_rejects_unsupported_too(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "max_tokens": 64,
                "messages": [{"role": "user", "content": "hi"}],
                # A field this endpoint cannot honour; tools are supported now.
                "mcp_servers": [],
            },
            path="/v1/messages",
        )
        assert res.status_code == 400
        assert "mcp_servers" in res.json()["error"]["message"]
    finally:
        await gw.close()
        await router.stop()


async def test_anthropic_system_field_is_accepted(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["Paris"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "max_tokens": 64,
                "system": "be brief",
                "messages": [{"role": "user", "content": "hi"}],
            },
            path="/v1/messages",
        )
        assert res.status_code == 200
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# The gate must sit on the path a harness actually uses
# ---------------------------------------------------------------------------


async def test_privacy_gate_applies_to_a_harness_driven_delegation(tmp_path) -> None:
    """The whole point: an external harness must not be able to bypass the gate.

    The worker restates the email in its brief. Delegation forwards the brief, so
    that is the only path a value can take to a remote — and the gate catches it
    there. Putting the email in the harness's message instead would prove nothing:
    it would never reach the outbound payload at all.
    """
    local = FakeLocal(["DELEGATE need help — mail alice@corp.com about it"])
    remote = FakeRemote("openai")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [
                    {
                        "role": "user",
                        "content": "Please mail alice@corp.com the listing and confirm it was sent",
                    }
                ],
            },
        )
        assert res.status_code == 200
        assert len(remote.calls) == 1
        sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
        assert "alice@corp.com" not in sent
        assert "[email]" in sent
    finally:
        await gw.close()
        await router.stop()


async def test_model_catalog_advertises_the_worker_and_remotes(tmp_path) -> None:
    """A harness picks its model from /v1/models; the ids must be usable."""
    local = FakeLocal(["Paris"])
    remote = FakeRemote("openai")
    gw, router, base = await _start(
        tmp_path,
        local=local,
        remotes=[remote],
    )
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/v1/models", headers=AUTH)
        assert res.status_code == 200
        ids = [m["id"] for m in res.json()["data"]]
        assert "router" in ids
        # Each advertised id must round-trip through the router — a catalog entry
        # a harness cannot actually call is worse than no entry.
        for mid in ids:
            r = await _post(base, {"model": mid, "messages": [{"role": "user", "content": "hi"}]})
            assert r.status_code == 200, f"model id {mid} was advertised but not routable"
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# The response says which route it took
# ---------------------------------------------------------------------------


async def test_response_reports_the_route_it_took_when_the_worker_answers(tmp_path) -> None:
    """A client should not have to correlate the event stream to learn the route.

    Without this, the dashboard (or any harness) has to guess from timing which
    of its requests produced which events — wrong the moment two overlap.
    """
    gw, router, base = await _start(tmp_path, local=FakeLocal(["Paris"]))
    try:
        res = await _post(base, {"model": "router", "messages": [{"role": "user", "content": "hi"}]})
        assert res.status_code == 200
        outfall = res.json()["outfall"]
        assert outfall["route"] == "worker"
        assert outfall["model"] == "fake-1.5b"
        assert outfall["provider"] is None
        assert outfall["privacy"] is None
        assert outfall["gated"] is True
        assert outfall["cost"] == 0
    finally:
        await gw.close()
        await router.stop()


async def test_delegated_response_reports_provider_and_privacy_outcome(tmp_path) -> None:
    local = FakeLocal(["DELEGATE need help — mail alice@corp.com about it"])
    remote = FakeRemote("openai")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(base, {"model": "router", "messages": [{"role": "user", "content": "hi"}]})
        assert res.status_code == 200
        data = res.json()
        outfall = data["outfall"]
        assert outfall["route"] == "remote"
        assert outfall["provider"] == "openai"
        assert isinstance(outfall["model"], str)
        assert outfall["privacy"]["outcome"] in ("generalised", "redacted")
        # The gate generalised the email away before the detector ever saw it,
        # so the evidence is in `generalised` — and the raw value in neither.
        assert outfall["privacy"]["generalised"]["email"] == 1
        assert outfall["cost"] > 0
        assert "alice@corp.com" not in json.dumps(outfall)
    finally:
        await gw.close()
        await router.stop()


async def test_streaming_final_chunk_reports_the_route(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["Paris"]))
    try:
        chunks: list[dict] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/chat/completions",
            headers=AUTH,
            content=json.dumps(
                {"model": "router", "messages": [{"role": "user", "content": "hi"}], "stream": True}
            ),
        ) as res:
            assert res.status_code == 200
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                chunks.append(json.loads(payload))
        assert chunks, "no SSE chunks arrived"
        final = [c for c in chunks if "outfall" in c]
        assert final, "final chunk must carry the route summary"
        assert final[-1]["outfall"]["route"] == "worker"
        assert final[-1]["choices"][0]["finish_reason"] == "stop"
    finally:
        await gw.close()
        await router.stop()


async def test_mid_stream_failure_emits_an_error_frame_not_the_fallback(tmp_path) -> None:
    """A stream that already sent deltas must not continue into another provider.

    The SSE consumer gets the partial answer, then an OpenAI error chunk and
    `[DONE]`; the backup is never called. Before this, the backup's complete
    answer was appended to the abandoned prefix and looked like one reply.
    """
    primary = _ExplodingRemote()
    backup = FakeRemote("backup", result="backup answer")
    local = FakeLocal(["DELEGATE describe how to enumerate files in a directory"])
    gw, router, base = await _start(tmp_path, local=local, remotes=[primary, backup])
    router.config.delegation = {
        "targets": [],
        "fallback": [
            {"provider": "primary", "model": "p"},
            {"provider": "backup", "model": "b"},
        ],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }
    try:
        payloads: list[dict] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/chat/completions",
            headers=AUTH,
            content=json.dumps(
                {
                    "model": "router",
                    "messages": [{"role": "user", "content": "list files"}],
                    "stream": True,
                }
            ),
        ) as res:
            assert res.status_code == 200
            async for line in res.aiter_lines():
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                payloads.append(json.loads(payload))

        deltas = [
            p["choices"][0]["delta"].get("content", "")
            for p in payloads
            if "choices" in p
        ]
        assert "".join(deltas) == "first second"
        errors = [p for p in payloads if "error" in p]
        assert errors, f"expected an error frame, got {payloads}"
        assert "mid-stream" in json.dumps(errors)
        assert "connection reset" in json.dumps(errors)
        assert "backup answer" not in json.dumps(payloads)
        assert primary.calls == 1
        assert backup.calls == []
    finally:
        await gw.close()
        await router.stop()


async def test_local_tool_arguments_are_relayed_verbatim(tmp_path) -> None:
    """The local worker sees the harness conversation exactly as written.

    Nothing is placeheld on a local turn, so nothing needs restoring: arguments
    reach the harness byte-for-byte and no rehydration report is claimed. The
    remote-rehydration path is gone with remote tool relay.
    """
    command = "cat /home/alice/secret-repo/main.py"
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call(command=command)])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": f"read {command}"}],
                "tools": TOOLS,
            },
        )
        assert res.status_code == 200
        body = res.json()
        args = json.loads(
            body["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]
        )
        assert args["command"] == command
        assert "rehydratedToolArgs" not in body["outfall"]
        assert "withheldToolArgs" not in body["outfall"]
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# The permission boundary, at the wire
# ---------------------------------------------------------------------------


async def test_private_header_stops_the_crossing_and_says_so(tmp_path) -> None:
    local = FakeLocal(["DELEGATE design a billing platform", "DELEGATE design a billing platform"])
    remote = FakeRemote("openai")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {"model": "router", "messages": [{"role": "user", "content": "design billing"}]},
            headers={"x-outfall-private": "true"},
        )
        assert res.status_code == 200
        outfall = res.json()["outfall"]
        assert outfall["private"] is True
        assert outfall["crossed"] is False
        assert remote.calls == []
        assert "nothing left this machine" in res.json()["choices"][0]["message"]["content"].lower()
    finally:
        await gw.close()
        await router.stop()


async def test_private_body_marker_is_honoured(tmp_path) -> None:
    local = FakeLocal(["DELEGATE design a billing platform", "DELEGATE design a billing platform"])
    remote = FakeRemote("openai")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "design billing"}],
                "outfall": {"private": True},
            },
        )
        assert res.status_code == 200
        assert res.json()["outfall"]["private"] is True
        assert remote.calls == []
    finally:
        await gw.close()
        await router.stop()


async def test_a_malformed_private_marker_is_refused_not_downgraded(tmp_path) -> None:
    gw, router, base = await _start(tmp_path)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "outfall": {"private": "yes"},
            },
        )
        assert res.status_code == 400
        assert "outfall.private must be a boolean" in res.json()["error"]["message"]
    finally:
        await gw.close()
        await router.stop()


async def test_the_crossings_endpoint_returns_the_record_and_its_payload(tmp_path) -> None:
    local = FakeLocal(["DELEGATE describe a rate-limiting strategy"])
    remote = FakeRemote("openai")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base, {"model": "router", "messages": [{"role": "user", "content": "rate limit my api"}]}
        )
        assert res.status_code == 200
        assert res.json()["outfall"]["crossed"] is True

        async with httpx.AsyncClient(timeout=30) as client:
            listed = await client.get(f"{base}/api/crossings", headers=AUTH)
        assert listed.status_code == 200
        body = listed.json()
        assert body["enabled"] is True
        assert body["summary"]["crossings"] == 1
        prepared = [r for r in body["records"] if r["event"] == "prepared"]
        assert len(prepared) == 1
        assert prepared[0]["reason"] == "describe a rate-limiting strategy"
        sent = json.dumps(prepared[0]["payload"])
        assert "rate-limiting strategy" in sent
        assert "rate limit my api" not in sent
    finally:
        await gw.close()
        await router.stop()
