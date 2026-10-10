"""The harness integration surface.

An external agent harness drives this router over the OpenAI/Anthropic-
compatible endpoints. These tests pin the contract it relies on:

- the capability document says what is honoured, so an adapter can be written
  against the real surface instead of a guess;
- parameters the router cannot honour are **rejected**, not silently dropped —
  the same failure class as the `num_ctx` bug, where a client asked for
  something and got different behaviour with no error;
- tools are refused, because the router has no tool surface;
- the privacy gate still applies on the path a harness actually uses.
"""

from __future__ import annotations

import json

import httpx
import pytest

from outfall.core.router import Outfall, RouterDeps
from outfall.gateway.gateway import LlmGateway
from outfall.gateway.openai import IGNORED_FIELD_NOTES, SUPPORTED_PARAMS, unsupported_params

from .helpers import FakeLocal, FakeRemote

AUTH = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}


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


async def _post(base: str, payload: dict, path: str = "/v1/chat/completions") -> httpx.Response:
    async with httpx.AsyncClient(timeout=30) as client:
        return await client.post(f"{base}{path}", headers=AUTH, content=json.dumps(payload))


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

        assert data["tools"]["supported"] is False
        assert "deterministic" in data["privacy"]["redaction"]
        assert "router" in data["models"]
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# Reject, never silently drop
# ---------------------------------------------------------------------------


def test_unsupported_params_detects_unknown_fields() -> None:
    assert unsupported_params({"model": "router", "messages": []}) == []
    assert unsupported_params({"tools": []}) == ["tools"]
    assert unsupported_params({"stop": ["x"], "seed": 1}) == ["seed", "stop"]


async def test_tools_are_rejected_not_ignored(tmp_path) -> None:
    """The single most important rejection: no silent tool passthrough."""
    gw, router, base = await _start(tmp_path, local=FakeLocal(["ok"]))
    try:
        res = await _post(
            base,
            {
                "model": "router",
                "messages": [{"role": "user", "content": "hi"}],
                "tools": [{"type": "function", "function": {"name": "x"}}],
            },
        )
        assert res.status_code == 400
        err = res.json()["error"]
        assert "tools" in err["message"]
        assert err["param"] == "tools"
        assert "no tool surface" in err["message"]
    finally:
        await gw.close()
        await router.stop()


@pytest.mark.parametrize("field", ["stop", "seed", "top_p", "response_format", "logprobs"])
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
                "tools": [{"name": "x"}],
            },
            path="/v1/messages",
        )
        assert res.status_code == 400
        assert "tools" in res.json()["error"]["message"]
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
            {"model": "router", "messages": [{"role": "user", "content": "mail alice@corp.com about it"}]},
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
