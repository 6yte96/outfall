"""The OpenAI Responses surface — the shape Codex CLI actually speaks.

Codex CLI no longer accepts `wire_api = "chat"`; a gateway without
`/v1/responses` fails before the first prompt. These tests pin the stateless
Responses subset: text, function tools, Codex's custom tools, typed streaming,
and the function_call/function_call_output history round trip.
"""

from __future__ import annotations

import json

import httpx

from outfall.core.router import Outfall, RouterDeps
from outfall.gateway.gateway import LlmGateway
from outfall.providers.local.base import GenerateResult

from .helpers import FakeLocal

AUTH = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}


def _config(tmp_path) -> str:
    path = str(tmp_path / "config.json")
    with open(path, "w") as f:
        json.dump({"privacy": {"enabled": True}}, f)
    return path


async def _start(tmp_path, *, local=None, remotes=None):
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=local or FakeLocal(["ok"]), remotes=remotes or []))
    gw = LlmGateway(router, port=0, auth_token="test-token")
    await gw.start()
    return gw, router, gw.url


async def _post(base: str, payload: dict, headers: dict | None = None) -> httpx.Response:
    async with httpx.AsyncClient(timeout=30) as client:
        return await client.post(
            f"{base}/v1/responses",
            headers={**AUTH, **(headers or {})},
            content=json.dumps(payload),
        )


def _call(name: str = "bash", arguments: str = '{"command":"ls"}') -> dict:
    return {
        "id": "call_1",
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def _tool(name: str = "bash") -> dict:
    return {
        "type": "function",
        "name": name,
        "description": "Run a shell command",
        "parameters": {
            "type": "object",
            "properties": {"command": {"type": "string"}},
            "required": ["command"],
        },
    }


async def test_responses_returns_a_message_item(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["Paris"]))
    try:
        res = await _post(base, {"model": "router", "input": "capital of France?"})
        assert res.status_code == 200
        data = res.json()
        assert data["object"] == "response"
        assert data["status"] == "completed"
        assert data["output"][0]["type"] == "message"
        assert data["output"][0]["content"][0]["text"] == "Paris"
        assert data["usage"]["total_tokens"] > 0
        assert data["outfall"]["route"] == "worker"
    finally:
        await gw.close()
        await router.stop()


async def test_responses_relays_function_tools_as_function_call_items(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "input": [{"role": "user", "content": [{"type": "input_text", "text": "list files"}]}],
                "tools": [_tool()],
                "tool_choice": "required",
                "parallel_tool_calls": False,
            },
        )
        assert res.status_code == 200
        data = res.json()
        call = next(item for item in data["output"] if item["type"] == "function_call")
        assert call["call_id"] == "call_1"
        assert call["name"] == "bash"
        assert json.loads(call["arguments"]) == {"command": "ls"}
        assert local.last_options is not None
        assert local.last_options.tool_choice == "required"
        assert local.last_options.parallel_tool_calls is False
        assert local.last_options.tools[0]["function"]["name"] == "bash"
    finally:
        await gw.close()
        await router.stop()


async def test_responses_returns_a_custom_tool_call_for_codex_apply_patch(tmp_path) -> None:
    patch = "*** Begin Patch\n*** Add File: a.py\n+print(1)\n*** End Patch"
    local = FakeLocal(
        [
            GenerateResult(
                text="",
                tool_calls=[_call("apply_patch", json.dumps({"input": patch}))],
            )
        ]
    )
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "input": "add a file",
                "tools": [{"type": "custom", "name": "apply_patch", "description": "Patch files"}],
            },
        )
        assert res.status_code == 200
        call = next(item for item in res.json()["output"] if item["type"] == "custom_tool_call")
        assert call["name"] == "apply_patch"
        assert call["input"] == patch
        assert local.last_options is not None
        assert local.last_options.tools[0]["function"]["name"] == "apply_patch"
    finally:
        await gw.close()
        await router.stop()


async def test_responses_history_keeps_function_call_and_output_paired(tmp_path) -> None:
    local = FakeLocal(["a.py and b.py"])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "input": [
                    {"role": "user", "content": "list files"},
                    {
                        "type": "function_call",
                        "call_id": "call_1",
                        "name": "bash",
                        "arguments": '{"command":"ls"}',
                    },
                    {
                        "type": "function_call_output",
                        "call_id": "call_1",
                        "output": "a.py\nb.py",
                    },
                ],
                "tools": [_tool()],
            },
        )
        assert res.status_code == 200
        sent = local.prompt_history[-1]
        tool_message = next(m for m in sent if m.get("role") == "tool")
        assert tool_message["tool_call_id"] == "call_1"
        assistant = next(m for m in sent if m.get("tool_calls"))
        assert assistant["tool_calls"][0]["function"]["name"] == "bash"
    finally:
        await gw.close()
        await router.stop()


async def test_responses_streams_typed_text_events(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["hello there"]))
    try:
        events: list[tuple[str, dict]] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/responses",
            headers=AUTH,
            content=json.dumps({"model": "router", "input": "greet me", "stream": True}),
        ) as res:
            assert res.status_code == 200
            event = ""
            async for line in res.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    events.append((event, json.loads(line[5:].strip())))
        names = [name for name, _ in events]
        assert "response.created" in names
        assert "response.output_text.delta" in names
        assert "response.completed" in names
        final = next(data for name, data in events if name == "response.completed")
        assert final["response"]["output"][0]["content"][0]["text"] == "hello there"
    finally:
        await gw.close()
        await router.stop()


async def test_responses_streams_a_function_call(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        events: list[tuple[str, dict]] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/responses",
            headers=AUTH,
            content=json.dumps(
                {
                    "model": "router",
                    "input": "list files",
                    "tools": [_tool()],
                    "stream": True,
                }
            ),
        ) as res:
            assert res.status_code == 200
            event = ""
            async for line in res.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    events.append((event, json.loads(line[5:].strip())))
        names = [name for name, _ in events]
        assert "response.function_call_arguments.delta" in names
        assert "response.completed" in names
        final = next(data for name, data in events if name == "response.completed")
        call = next(item for item in final["response"]["output"] if item["type"] == "function_call")
        assert call["name"] == "bash"
    finally:
        await gw.close()
        await router.stop()


async def test_responses_streams_a_custom_tool_call(tmp_path) -> None:
    patch = "*** Begin Patch\n*** Add File: a.py\n+print(1)\n*** End Patch"
    local = FakeLocal(
        [
            GenerateResult(
                text="",
                tool_calls=[_call("apply_patch", json.dumps({"input": patch}))],
            )
        ]
    )
    gw, router, base = await _start(tmp_path, local=local)
    try:
        events: list[tuple[str, dict]] = []
        async with httpx.AsyncClient(timeout=30) as client, client.stream(
            "POST",
            f"{base}/v1/responses",
            headers=AUTH,
            content=json.dumps(
                {
                    "model": "router",
                    "input": "add a file",
                    "tools": [{"type": "custom", "name": "apply_patch"}],
                    "stream": True,
                }
            ),
        ) as res:
            assert res.status_code == 200
            event = ""
            async for line in res.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    events.append((event, json.loads(line[5:].strip())))
        names = [name for name, _ in events]
        assert "response.custom_tool_call_input.delta" in names
        final = next(data for name, data in events if name == "response.completed")
        call = next(
            item for item in final["response"]["output"] if item["type"] == "custom_tool_call"
        )
        assert call["input"] == patch
    finally:
        await gw.close()
        await router.stop()


async def test_responses_ignores_hosted_tools_but_reports_them(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "input": "list files",
                "tools": [{"type": "web_search"}, _tool()],
            },
        )
        assert res.status_code == 200
        assert res.headers["x-outfall-ignored-tools"] == "web_search"
        assert res.json()["outfall"]["ignoredTools"] == ["web_search"]
    finally:
        await gw.close()
        await router.stop()


async def test_responses_store_true_is_refused(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(base, {"model": "router", "input": "hi", "store": True})
        assert res.status_code == 400
        assert res.json()["error"]["param"] == "store"
    finally:
        await gw.close()
        await router.stop()


async def test_responses_accepts_previous_response_id_but_is_stateless(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "input": "hi",
                "previous_response_id": "resp_previous",
                "store": False,
            },
        )
        assert res.status_code == 200
    finally:
        await gw.close()
        await router.stop()


async def test_responses_requires_auth(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/v1/responses",
                headers={"Content-Type": "application/json"},
                content=json.dumps({"model": "router", "input": "hi"}),
            )
        assert res.status_code == 401
    finally:
        await gw.close()
        await router.stop()


async def test_responses_instructions_reach_the_worker_as_caller_context(tmp_path) -> None:
    local = FakeLocal([GenerateResult(text="", tool_calls=[_call()])])
    gw, router, base = await _start(tmp_path, local=local)
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "input": "list files",
                "instructions": "Always answer in French.",
                "tools": [_tool()],
            },
        )
        assert res.status_code == 200
        assert "Always answer in French." in local.prompt_history[-1][0]["content"]
    finally:
        await gw.close()
        await router.stop()
