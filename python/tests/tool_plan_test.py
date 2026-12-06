"""Transparent tool-turn delegation.

A harness tool turn is still local: the worker makes the call, the harness runs
it. But when the worker cannot make the next call, it can write one DELEGATE
brief; the router borrows a plan from the delegation chain and retries the
worker behind the scenes. The harness sees one normal tool-call turn, and only
the worker-authored brief crosses.
"""

from __future__ import annotations

import json

import httpx

from outfall.core.router import Outfall, RouterDeps
from outfall.gateway.gateway import LlmGateway
from outfall.providers.local.base import GenerateResult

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


def _call() -> dict:
    return {
        "id": "call_1",
        "type": "function",
        "function": {"name": "bash", "arguments": '{"command": "ls"}'},
    }


def _config(tmp_path, *, handback: bool = False) -> str:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "delegation": {
                    "targets": [],
                    "fallback": [],
                    "defaults": {"maxCost": 1.0, "maxIterations": 2, "timeoutSec": 30},
                    "handback": handback,
                },
                "privacy": {"enabled": True},
            }
        )
    )
    return str(path)


async def _start(tmp_path, *, local, remotes=(), handback: bool = False):
    router = await Outfall.init(
        _config(tmp_path, handback=handback), RouterDeps(local=local, remotes=list(remotes))
    )
    gw = LlmGateway(router, port=0, auth_token="test-token")
    await gw.start()
    return gw, router, gw.url


async def _post(base: str, payload: dict, headers: dict | None = None) -> httpx.Response:
    async with httpx.AsyncClient(timeout=30) as client:
        return await client.post(
            f"{base}/v1/chat/completions",
            headers={**AUTH, **(headers or {})},
            content=json.dumps(payload),
        )


async def test_a_worker_delegate_on_a_tool_turn_borrows_a_plan_and_returns_the_call(
    tmp_path,
) -> None:
    local = FakeLocal(
        [
            "DELEGATE decide the next shell command to inspect the files",
            GenerateResult(text="", tool_calls=[_call()]),
        ]
    )
    remote = FakeRemote("openai", result="Use bash with command ls. Then read the output.")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [
                    {
                        "role": "user",
                        "content": "list the files; do not reveal SECRET-USER-CONTEXT",
                    }
                ],
                "tools": TOOLS,
            },
        )
        assert res.status_code == 200
        payload = res.json()
        choice = payload["choices"][0]
        assert choice["finish_reason"] == "tool_calls"
        assert choice["message"]["tool_calls"][0]["function"]["name"] == "bash"
        assert "DELEGATE" not in json.dumps(payload)

        # The plan went to the worker's retry, not to the harness.
        assert "Use bash with command ls" in local.prompt_history[-1][0]["content"]
        assert len(local.prompt_history) == 2

        # Only the worker-authored brief crossed. The harness conversation and
        # the secret in it did not.
        assert len(remote.calls) == 1
        sent = json.dumps(remote.calls[0]["messages"])
        assert "SECRET-USER-CONTEXT" not in sent
        assert "list the files" not in sent

        outfall = payload["outfall"]
        assert outfall["route"] == "tool"
        assert outfall["planDelegated"] is True
        assert outfall["crossed"] is True
        assert outfall["model"] == local.model_id
    finally:
        await gw.close()
        await router.stop()


async def test_a_worker_delegate_with_no_remote_is_stripped_not_relayed(tmp_path) -> None:
    local = FakeLocal(["DELEGATE need a plan", "I cannot make that call."])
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
        message = res.json()["choices"][0]["message"]
        assert message["content"] == "I cannot make that call."
        assert "DELEGATE" not in json.dumps(res.json())
        assert "planDelegated" not in res.json()["outfall"]
    finally:
        await gw.close()
        await router.stop()


async def test_a_private_tool_turn_never_borrows_a_plan(tmp_path) -> None:
    local = FakeLocal(["DELEGATE need a plan", "I cannot make that call."])
    remote = FakeRemote("openai", result="a plan")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "list files"}],
                "tools": TOOLS,
                "outfall": {"private": True},
            },
        )
        assert res.status_code == 200
        assert res.json()["choices"][0]["message"]["content"] == "I cannot make that call."
        assert remote.calls == []
        assert res.json()["outfall"]["private"] is True
    finally:
        await gw.close()
        await router.stop()


async def test_model_local_never_borrows_even_when_the_worker_asks(tmp_path) -> None:
    """`model: "local"` is advertised as "no delegation" — including on a tool turn.

    `/v1/capabilities` promises it, and the prose path already honoured it. The
    tool-turn path did not: it computed `can_delegate` from the remotes alone,
    so a stuck worker's `DELEGATE` line bought a hidden remote plan under an
    explicit local request. A forced-local turn gets the nudge instead.

    The sibling above is the other half of this pair: with `model: "router"`
    the same worker script *does* borrow (one remote call). That is what makes
    this assertion mean something rather than passing on a dead code path.
    """
    local = FakeLocal(
        [
            "DELEGATE decide the next shell command",
            GenerateResult(text="", tool_calls=[_call()]),
        ]
    )
    remote = FakeRemote("openai", result="a plan")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        res = await _post(
            base,
            {
                "model": "local",
                "messages": [{"role": "user", "content": "list the files"}],
                "tools": TOOLS,
            },
        )
        assert res.status_code == 200
        assert remote.calls == []
        payload = res.json()
        assert payload["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "bash"
        assert "DELEGATE" not in json.dumps(payload)
        assert payload["outfall"].get("planDelegated") is not True
    finally:
        await gw.close()
        await router.stop()


async def test_a_second_delegate_does_not_buy_a_second_plan(tmp_path) -> None:
    local = FakeLocal(["DELEGATE first plan", "DELEGATE second plan"])
    remote = FakeRemote("openai", result="Use bash.")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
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
        assert len(remote.calls) == 1
        message = res.json()["choices"][0]["message"]
        assert "DELEGATE" not in str(message.get("content") or "")
        assert message["content"] == "The worker could not make a tool call for this step."
    finally:
        await gw.close()
        await router.stop()


async def test_the_hidden_plan_does_not_stream_the_delegate_line(tmp_path) -> None:
    local = FakeLocal(
        [
            "DELEGATE decide the next shell command",
            GenerateResult(text="", tool_calls=[_call()]),
        ]
    )
    remote = FakeRemote("openai", result="Use bash with command ls.")
    gw, router, base = await _start(tmp_path, local=local, remotes=[remote])
    try:
        raw = ""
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
                raw += line + "\n"
        assert "DELEGATE" not in raw
        assert '"tool_calls"' in raw
    finally:
        await gw.close()
        await router.stop()


async def test_plan_only_skips_the_optional_handback_turn(tmp_path) -> None:
    local = FakeLocal(
        [
            "DELEGATE decide the next shell command",
            GenerateResult(text="", tool_calls=[_call()]),
        ]
    )
    remote = FakeRemote("openai", result="Use bash with command ls.")
    gw, router, base = await _start(
        tmp_path, local=local, remotes=[remote], handback=True
    )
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
        assert res.json()["choices"][0]["finish_reason"] == "tool_calls"
        # First worker attempt, worker retry with the plan. No third readback.
        assert len(local.prompt_history) == 2
    finally:
        await gw.close()
        await router.stop()
