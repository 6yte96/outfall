"""The `guide` consult route on the harness-facing surfaces.

BE-1 of the 0.3.0 Hybrid Beta: `model: "guide"` (hidden alias `ask`) resolves to
the existing teacher path on every wire surface, the id is advertised on
`/v1/models`, the private marker wins over it with a 400, and `local` stays
worker-only. Hermetic: fake providers only, no network.

The router-level teacher round-trip already lives in
`ask_test.py::test_user_ask_round_trip_writes_knowledge`; these tests pin the
harness surface around it.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from outfall.core.router import Outfall, RouterDeps
from outfall.gateway.gateway import LlmGateway
from outfall.gateway.resolve import resolve_model, to_target
from outfall.privacy.crossing import read_crossings

from .helpers import FakeLocal, FakeRemote

AUTH = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}
ANTHROPIC_AUTH = {"x-api-key": "test-token", "anthropic-version": "2023-06-01"}

_PROVIDER = {
    "name": "deepseek",
    "type": "openai-compat",
    "models": ["deepseek-chat"],
    "apiKey": "sk-x",
    "enabled": True,
}


def _cfg_path(tmp_path, extra: dict | None = None) -> str:
    body = {
        "knowledge": {
            "dir": str(tmp_path / "knowledge"),
            "topK": 3,
            "maxNotes": 10,
            "stalenessDays": 30,
        },
        "privacy": {
            "enabled": True,
            "mode": "redact",
            "blockOnCritical": True,
            "auditLogPath": str(tmp_path / "audit.jsonl"),
        },
        **(extra or {}),
    }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(body, f)
    return p


def _teacher_cfg(tmp_path) -> str:
    """The ask_test teacher shape: one provider and one teacher target."""
    return _cfg_path(
        tmp_path,
        {
            "providers": [dict(_PROVIDER)],
            "teacher": {
                "targets": [{"provider": "deepseek", "model": "deepseek-chat"}],
                "maxAsksPerTask": 2,
            },
        },
    )


def _provider_only_cfg(tmp_path) -> str:
    """A remote exists, but nothing is configured as a teacher."""
    return _cfg_path(tmp_path, {"providers": [dict(_PROVIDER)]})


def _default_private_cfg(tmp_path) -> str:
    """Every request is private by config; no header or body marker is sent."""
    return _cfg_path(
        tmp_path,
        {
            "providers": [dict(_PROVIDER)],
            "teacher": {
                "targets": [{"provider": "deepseek", "model": "deepseek-chat"}],
                "maxAsksPerTask": 2,
            },
            "privacy": {
                "enabled": True,
                "mode": "redact",
                "blockOnCritical": True,
                "auditLogPath": str(tmp_path / "audit.jsonl"),
                "defaultPrivate": True,
            },
        },
    )


async def _start(tmp_path, *, cfg=None, local=None, remotes=None):
    router = await Outfall.init(
        cfg or _teacher_cfg(tmp_path),
        RouterDeps(local=local or FakeLocal(["ok"]), remotes=remotes or []),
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


def _ask_rows(tmp_path) -> list[dict]:
    rows = read_crossings(str(tmp_path / "config.json.crossings.jsonl"), limit=50)
    return [r for r in rows if r.get("kind") == "ask"]


#: (path, payload, surface headers) for the three wire surfaces.
SURFACES: dict[str, tuple[str, dict, dict]] = {
    "chat": (
        "/v1/chat/completions",
        {
            "model": "guide",
            "messages": [{"role": "user", "content": "find weather in berlin"}],
        },
        {},
    ),
    "responses": (
        "/v1/responses",
        {"model": "guide", "input": "find weather in berlin"},
        {},
    ),
    "anthropic": (
        "/v1/messages",
        {
            "model": "guide",
            "max_tokens": 256,
            "messages": [{"role": "user", "content": "find weather in berlin"}],
        },
        ANTHROPIC_AUTH,
    ),
}


def _reply_text(surface: str, data: dict) -> str:
    """The assistant text from a normal (non-stream) reply on one surface."""
    if surface == "chat":
        return data["choices"][0]["message"]["content"]
    if surface == "responses":
        return data["output"][0]["content"][0]["text"]
    return next(block["text"] for block in data["content"] if block["type"] == "text")


# ---------------------------------------------------------------------------
# Resolution
# ---------------------------------------------------------------------------


def test_guide_and_ask_resolve_to_the_ask_target() -> None:
    # A worker model id and a provider both named `guide`: neither may shadow
    # the consult capability, which is why the check comes first.
    guide_provider = SimpleNamespace(
        enabled=True, name="guide", models=["guide"], default_model="guide"
    )
    router = SimpleNamespace(
        local=SimpleNamespace(model_id="guide"),
        config=SimpleNamespace(providers=[guide_provider]),
    )
    for model in ("guide", "ask"):
        resolution = resolve_model(model, router)
        assert resolution.kind == "ask"
        assert to_target(resolution) == {"mode": "ask"}


# ---------------------------------------------------------------------------
# The route on the wire
# ---------------------------------------------------------------------------


async def test_models_lists_guide(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, remotes=[FakeRemote("deepseek")])
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/v1/models", headers=AUTH)
        assert res.status_code == 200
        ids = [m["id"] for m in res.json()["data"]]
        assert "guide" in ids
    finally:
        await gw.close()
        await router.stop()


async def test_guide_on_chat_completions_reaches_the_teacher(tmp_path) -> None:
    teacher = FakeRemote("deepseek", result="call web_search with the city name")
    gw, router, base = await _start(tmp_path, remotes=[teacher])
    try:
        seq = router.event_seq
        res = await _post(
            base,
            {
                "model": "guide",
                "messages": [{"role": "user", "content": "find weather in berlin"}],
            },
        )
        assert res.status_code == 200
        body = res.json()
        text = body["choices"][0]["message"]["content"]
        assert text.startswith("[teacher deepseek/deepseek-chat]")
        assert len(teacher.calls) == 1
        # The response must describe the route it took: the teacher answered,
        # and a prepared record was written. Before this fix it said "worker"
        # with crossed false while the ledger showed the crossing.
        assert body["model"] == "deepseek-chat"
        summary = body["outfall"]
        assert summary["route"] == "guide"
        assert summary["provider"] == "deepseek"
        assert summary["model"] == "deepseek-chat"
        assert summary["crossed"] is True
        kinds = [ev.type for _, ev in router.events_since(seq)]
        assert "ask_sent" in kinds
        prepared = [r for r in _ask_rows(tmp_path) if r["event"] == "prepared"]
        assert len(prepared) == 1
    finally:
        await gw.close()
        await router.stop()


async def test_private_wins_over_guide_with_a_400(tmp_path) -> None:
    teacher = FakeRemote("deepseek", result="instruction")
    gw, router, base = await _start(tmp_path, remotes=[teacher])
    try:
        res = await _post(
            base,
            {
                "model": "guide",
                "messages": [{"role": "user", "content": "find weather in berlin"}],
            },
            headers={"x-outfall-private": "true"},
        )
        assert res.status_code == 400
        assert "private mode forbids the teacher path" in res.json()["error"]["message"]
        assert teacher.calls == []
        assert _ask_rows(tmp_path) == []
    finally:
        await gw.close()
        await router.stop()


async def test_guide_on_the_anthropic_surface_reaches_the_teacher(tmp_path) -> None:
    teacher = FakeRemote("deepseek", result="call web_search with the city name")
    gw, router, base = await _start(tmp_path, remotes=[teacher])
    try:
        res = await _post(
            base,
            {
                "model": "guide",
                "max_tokens": 256,
                "messages": [{"role": "user", "content": "find weather in berlin"}],
            },
            path="/v1/messages",
            headers=ANTHROPIC_AUTH,
        )
        assert res.status_code == 200
        text = next(
            block["text"] for block in res.json()["content"] if block["type"] == "text"
        )
        assert text.startswith("[teacher deepseek/deepseek-chat]")
        assert len(teacher.calls) == 1
        prepared = [r for r in _ask_rows(tmp_path) if r["event"] == "prepared"]
        assert len(prepared) == 1
    finally:
        await gw.close()
        await router.stop()


async def test_guide_on_the_responses_surface_reaches_the_teacher(tmp_path) -> None:
    teacher = FakeRemote("deepseek", result="call web_search with the city name")
    gw, router, base = await _start(tmp_path, remotes=[teacher])
    try:
        res = await _post(
            base,
            {"model": "guide", "input": "find weather in berlin"},
            path="/v1/responses",
        )
        assert res.status_code == 200
        assert res.json()["output"][0]["content"][0]["text"].startswith("[teacher ")
        assert len(teacher.calls) == 1
        prepared = [r for r in _ask_rows(tmp_path) if r["event"] == "prepared"]
        assert len(prepared) == 1
    finally:
        await gw.close()
        await router.stop()


async def test_local_stays_worker_only(tmp_path) -> None:
    local = FakeLocal(["worker answer"])
    teacher = FakeRemote("deepseek", result="instruction")
    gw, router, base = await _start(tmp_path, local=local, remotes=[teacher])
    try:
        res = await _post(
            base,
            {
                "model": "local",
                "messages": [{"role": "user", "content": "hi"}],
            },
        )
        assert res.status_code == 200
        assert res.json()["choices"][0]["message"]["content"] == "worker answer"
        assert teacher.calls == []
        assert _ask_rows(tmp_path) == []
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# QA follow-up: the two P2s and the catalog P3
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("surface", sorted(SURFACES))
async def test_streaming_private_guide_is_a_json_400(tmp_path, surface: str) -> None:
    """The refusal comes before SSE starts, on every surface.

    A 200 stream carrying an error frame is not a refusal: a harness has
    already committed to reading a stream by then.
    """
    path, payload, headers = SURFACES[surface]
    teacher = FakeRemote("deepseek", result="instruction")
    gw, router, base = await _start(tmp_path, remotes=[teacher])
    try:
        res = await _post(
            base,
            {**payload, "stream": True},
            path=path,
            headers={**headers, "x-outfall-private": "true"},
        )
        assert res.status_code == 400
        assert res.headers["content-type"].startswith("application/json")
        assert "text/event-stream" not in res.headers["content-type"]
        assert teacher.calls == []
        assert _ask_rows(tmp_path) == []
    finally:
        await gw.close()
        await router.stop()


@pytest.mark.parametrize("surface", sorted(SURFACES))
async def test_streaming_default_private_guide_is_a_json_400(tmp_path, surface: str) -> None:
    """`privacy.defaultPrivate` is the same rule as the marker, on the stream.

    The surfaces must apply the router's own default before deciding, or a
    stream starts a 200 and only later carries the refusal as an error frame.
    """
    path, payload, headers = SURFACES[surface]
    teacher = FakeRemote("deepseek", result="instruction")
    gw, router, base = await _start(
        tmp_path, cfg=_default_private_cfg(tmp_path), remotes=[teacher]
    )
    try:
        res = await _post(base, {**payload, "stream": True}, path=path, headers=headers)
        assert res.status_code == 400
        assert res.headers["content-type"].startswith("application/json")
        assert "text/event-stream" not in res.headers["content-type"]
        assert teacher.calls == []
        assert _ask_rows(tmp_path) == []
    finally:
        await gw.close()
        await router.stop()


async def test_default_private_guide_is_a_400_without_streaming(tmp_path) -> None:
    teacher = FakeRemote("deepseek", result="instruction")
    gw, router, base = await _start(
        tmp_path, cfg=_default_private_cfg(tmp_path), remotes=[teacher]
    )
    try:
        res = await _post(base, SURFACES["chat"][1])
        assert res.status_code == 400
        assert "private mode forbids the teacher path" in res.json()["error"]["message"]
        assert teacher.calls == []
        assert _ask_rows(tmp_path) == []
    finally:
        await gw.close()
        await router.stop()


@pytest.mark.parametrize("surface", sorted(SURFACES))
async def test_guide_without_a_teacher_is_a_normal_200(tmp_path, surface: str) -> None:
    """No teacher is a product outcome: the message is the completion.

    It used to be a 200 with an error-shaped body (an `error` event with no
    status), which a harness reads as a failure. Now it is a `fallback` event
    and plain assistant text.
    """
    path, payload, headers = SURFACES[surface]
    teacher = FakeRemote("deepseek", result="instruction")
    gw, router, base = await _start(
        tmp_path, cfg=_provider_only_cfg(tmp_path), remotes=[teacher]
    )
    try:
        seq = router.event_seq
        res = await _post(base, payload, path=path, headers=headers)
        assert res.status_code == 200
        body = res.json()
        assert "error" not in body
        assert "ASK failed" in _reply_text(surface, body)
        assert teacher.calls == []
        assert _ask_rows(tmp_path) == []
        kinds = [ev.type for _, ev in router.events_since(seq)]
        assert "fallback" in kinds
        assert "error" not in kinds
    finally:
        await gw.close()
        await router.stop()


async def test_the_catalog_lists_guide_once_with_a_provider_of_that_name(tmp_path) -> None:
    cfg = _cfg_path(
        tmp_path,
        {
            "providers": [
                {
                    "name": "guide",
                    "type": "openai-compat",
                    "models": ["guide"],
                    "apiKey": "sk-x",
                    "enabled": True,
                }
            ]
        },
    )
    gw, router, base = await _start(tmp_path, cfg=cfg)
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/v1/models", headers=AUTH)
        assert res.status_code == 200
        ids = [m["id"] for m in res.json()["data"]]
        assert ids.count("guide") == 1
    finally:
        await gw.close()
        await router.stop()
