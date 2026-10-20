"""Authentication is enforced centrally, so it cannot be forgotten on a new route.

Previously each of the 32 routes repeated the same three-line guard. A route
added without one was silently public — the exact failure this middleware
removes. These tests assert the *whole* route table, not a hand-picked few, so
adding an endpoint without thinking about auth fails the suite instead of
shipping an open door.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from outfall.core.router import Outfall, RouterDeps
from outfall.gateway.gateway import (
    PUBLIC_LANDING,
    PUBLIC_PATHS,
    SCOPE_LLM,
    SCOPE_READ,
    ApiKey,
    LlmGateway,
)

from .helpers import FakeLocal

TOKEN = "test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _cfg_path(tmp_path) -> str:
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump({}, f)
    return p


async def _start(tmp_path, *, token: str | None = TOKEN, api_keys: list | None = None):
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=FakeLocal(["ok"])))
    gw = LlmGateway(router, port=0, auth_token=token, api_keys=api_keys)
    await gw.start()
    return gw, router, gw.url


def _all_routes(gw) -> list[tuple[str, str]]:
    """Every registered route as (method, path)."""
    out: list[tuple[str, str]] = []
    for r in gw.app.routes:
        path = getattr(r, "path", None)
        methods = getattr(r, "methods", None)
        if not path or not methods:
            continue
        if path.startswith(("/openapi", "/docs", "/redoc")):
            continue
        for m in methods:
            if m in ("HEAD", "OPTIONS"):
                continue
            out.append((m, path))
    return out


# ---------------------------------------------------------------------------
# Whole-table coverage
# ---------------------------------------------------------------------------


async def test_every_registered_route_is_either_public_or_gated(tmp_path) -> None:
    """The point of the middleware: the default is closed.

    Any route not in PUBLIC_PATHS must 401 without a token. This walks the real
    route table, so a new endpoint is covered the moment it is added.
    """
    gw, router, base = await _start(tmp_path)
    try:
        routes = _all_routes(gw)
        assert len(routes) >= 30, f"route table shrank unexpectedly: {routes}"

        async with httpx.AsyncClient(timeout=30) as client:
            for method, path in routes:
                url = f"{base}{path}"
                if method in ("GET", "DELETE"):
                    res = await client.request(method, url)
                else:
                    res = await client.request(method, url, json={})

                is_public = (
                    (path in PUBLIC_LANDING and method in ("GET", "HEAD"))
                    or any(path == p or path.startswith(p) for p in PUBLIC_PATHS)
                )
                if is_public:
                    assert res.status_code != 401, f"{path} is public but returned 401"
                else:
                    assert res.status_code == 401, (
                        f"{method} {path} returned {res.status_code} without a token — "
                        "it must be either gated or explicitly added to PUBLIC_PATHS"
                    )
    finally:
        await gw.close()
        await router.stop()


async def test_no_route_handler_contains_its_own_guard(tmp_path) -> None:
    """The middleware owns auth; per-route copies are dead weight and drift."""
    gw, router, base = await _start(tmp_path)
    try:
        src = Path(LlmGateway._build_app.__code__.co_filename)
        text = src.read_text(encoding="utf-8")
        # Exactly one call site for the auth decision: the middleware. Handlers
        # may call `authorized` for the LLM-route double-check, but the single
        # resolution of "who is this and what may they do" happens in one place.
        assert text.count("scopes = self.scopes_for(request)") == 1
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# Behaviour
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/status", "/v1/models", "/v1/capabilities", "/api/audit", "/api/config"])
async def test_data_endpoints_require_the_token(tmp_path, path: str) -> None:
    gw, router, base = await _start(tmp_path)
    try:
        async with httpx.AsyncClient() as client:
            assert (await client.get(f"{base}{path}")).status_code == 401
            assert (await client.get(f"{base}{path}", headers=AUTH)).status_code == 200
    finally:
        await gw.close()
        await router.stop()


async def test_dashboard_html_is_public_but_its_data_is_not(tmp_path) -> None:
    """The SPA carries no secrets, so it loads; every endpoint it calls is gated."""
    gw, router, base = await _start(tmp_path)
    try:
        async with httpx.AsyncClient() as client:
            html = await client.get(f"{base}/dashboard")
            assert html.status_code == 200
            assert "outfall" in html.text
            js = await client.get(f"{base}/dashboard/app.js")
            assert js.status_code == 200
            # The data it needs is not public.
            assert (await client.get(f"{base}/api/status")).status_code == 401
    finally:
        await gw.close()
        await router.stop()


async def test_health_is_public(tmp_path) -> None:
    gw, router, base = await _start(tmp_path)
    try:
        async with httpx.AsyncClient() as client:
            assert (await client.get(f"{base}/health")).status_code == 200
            assert (await client.get(f"{base}/healthz")).status_code == 200
    finally:
        await gw.close()
        await router.stop()


async def test_wrong_token_is_rejected_everywhere(tmp_path) -> None:
    gw, router, base = await _start(tmp_path)
    try:
        async with httpx.AsyncClient() as client:
            bad = {"Authorization": "Bearer not-the-token"}
            assert (await client.get(f"{base}/api/status", headers=bad)).status_code == 401
            assert (await client.get(f"{base}/api/status", headers={"x-api-key": "nope"})).status_code == 401
            assert (await client.get(f"{base}/api/status")).status_code == 401
    finally:
        await gw.close()
        await router.stop()


async def test_no_token_configured_means_open(tmp_path) -> None:
    """A gateway started without `--api-key` is explicitly unauthenticated.

    That is the documented behaviour for loopback-only use; the point of this
    test is that it is a *decision*, not an accident of the guard being missed.
    """
    gw, router, base = await _start(tmp_path, token=None)
    try:
        async with httpx.AsyncClient() as client:
            assert (await client.get(f"{base}/api/status")).status_code == 200
    finally:
        await gw.close()
        await router.stop()


async def test_anthropic_client_gets_anthropic_shaped_401(tmp_path) -> None:
    """A caller using x-api-key should not be handed an OpenAI error body."""
    gw, router, base = await _start(tmp_path)
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/api/status", headers={"x-api-key": "wrong"})
            assert res.status_code == 401
            assert res.json()["type"] == "error"
            assert res.json()["error"]["type"] == "authentication_error"
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# Scopes — one token used to authorise everything
# ---------------------------------------------------------------------------


async def test_llm_key_cannot_reach_the_control_plane(tmp_path) -> None:
    """The key you paste into third-party code must not be able to edit config.

    `--llm-key` grants the /v1 surface (chat + models) and nothing else. The
    dashboard's /api/* plane — config, provider keys, runners, quit — answers
    403 for it: valid token, out-of-scope request.
    """
    gw, router, base = await _start(tmp_path, api_keys=[ApiKey("llm-only", frozenset({SCOPE_LLM}))])
    try:
        async with httpx.AsyncClient() as client:
            llm = {"Authorization": "Bearer llm-only"}
            assert (await client.get(f"{base}/v1/models", headers=llm)).status_code == 200
            assert (await client.get(f"{base}/api/status", headers=llm)).status_code == 403
            assert (await client.post(f"{base}/api/config", headers=llm, json={})).status_code == 403
    finally:
        await gw.close()
        await router.stop()


async def test_read_key_reads_but_cannot_mutate_or_chat(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, api_keys=[ApiKey("reader", frozenset({SCOPE_READ}))])
    try:
        async with httpx.AsyncClient() as client:
            ro = {"Authorization": "Bearer reader"}
            assert (await client.get(f"{base}/api/status", headers=ro)).status_code == 200
            assert (await client.post(f"{base}/api/config", headers=ro, json={})).status_code == 403
            assert (await client.get(f"{base}/v1/models", headers=ro)).status_code == 403
    finally:
        await gw.close()
        await router.stop()


async def test_full_key_still_covers_everything(tmp_path) -> None:
    """Back-compat: `--api-key` is a full-scope key, and the scoped one is additive."""
    gw, router, base = await _start(tmp_path, api_keys=[ApiKey("llm-only", frozenset({SCOPE_LLM}))])
    try:
        async with httpx.AsyncClient() as client:
            assert (await client.get(f"{base}/api/status", headers=AUTH)).status_code == 200
            assert (await client.get(f"{base}/v1/models", headers=AUTH)).status_code == 200
    finally:
        await gw.close()
        await router.stop()


async def test_scope_denial_answers_in_the_callers_dialect(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, api_keys=[ApiKey("llm-only", frozenset({SCOPE_LLM}))])
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/api/status", headers={"x-api-key": "llm-only"})
            assert res.status_code == 403
            assert res.json()["type"] == "error"
            assert res.json()["error"]["type"] == "permission_error"
    finally:
        await gw.close()
        await router.stop()
