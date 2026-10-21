"""Provider key management — the "just add an API key" control plane.

`GET /api/providers` returns the curated catalog plus the configured accounts
(with masked keys). `POST /api/providers/key` upserts an account from the
catalog defaults, `DELETE /api/providers/key` removes one (danger-confirmed),
and `POST /api/providers/test` performs a live one-token call against the
account so the dashboard can prove the key works.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from outfall.contracts import ProviderConfig
from outfall.gateway.util import oai_error
from outfall.providers.catalog import CATALOG, TypeKind, catalog_dicts, spec_for
from outfall.providers.registry import build_provider
from outfall.providers.remote.base import ProviderCallOptions

TEST_TIMEOUT = 20.0


def _read_only(gw: Any) -> JSONResponse | None:
    if gw.read_only:
        return JSONResponse(
            oai_error(403, "Providers are read-only on this gateway", "read_only_error"), status_code=403
        )
    return None


async def _body_json(request: Request) -> dict | None:
    try:
        body = json.loads(await request.body() or b"{}")
    except json.JSONDecodeError:
        return None
    return body if isinstance(body, dict) else None


def _mask_key(key: str) -> str:
    key = key.strip()
    if len(key) <= 8:
        return "••••"
    return f"{key[:4]}…{key[-4:]}"


def _account_dict(gw: Any, p: ProviderConfig) -> dict:
    targets = []
    for t in gw.router.config.delegation.targets:
        if t.provider == p.name and p.enabled:
            targets.append(t.task_pattern or "*")
    return {
        "name": p.name,
        "type": p.type,
        "enabled": p.enabled,
        "baseUrl": p.base_url,
        "models": p.models,
        "defaultModel": p.default_model,
        "apiKeyMasked": _mask_key(p.api_key) if p.api_key else None,
        "apiKeySet": bool(p.api_key),
        "inCatalog": p.name in CATALOG,
        "accounts": [{"name": a.name, "apiKeySet": bool(a.api_key)} for a in (p.accounts or [])],
        "delegationTargets": targets,
    }


async def handle_providers_get(gw: Any, request: Request | None = None) -> Any:
    accounts = [_account_dict(gw, p) for p in gw.router.config.providers]
    return JSONResponse(
        {
            "catalog": catalog_dicts(),
            "accounts": accounts,
            "readOnly": bool(gw.read_only),
        }
    )


async def handle_providers_key(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    pid = body.get("providerId")
    if not isinstance(pid, str) or not pid.strip():
        return JSONResponse(oai_error(400, "providerId is required"), status_code=400)
    pid = pid.strip()
    spec = spec_for(pid)
    if spec is None:
        return JSONResponse(
            oai_error(400, f"'{pid}' is not in the catalog — pick one of: {', '.join(CATALOG)}"),
            status_code=400,
        )

    cfg_mgr = gw.router.config
    prev = next((p for p in cfg_mgr.providers if p.name == pid), None)

    api_key = body.get("apiKey")
    api_key = api_key if isinstance(api_key, str) and api_key.strip() else ""
    if not api_key:
        if prev is None or not prev.api_key:
            return JSONResponse(oai_error(400, "apiKey is required for a new provider"), status_code=400)
        api_key = prev.api_key
    api_key = api_key.strip()

    model = body.get("model")
    model = model if isinstance(model, str) and model.strip() else spec.defaultModel
    base_url = body.get("baseUrl")
    base_url = base_url if isinstance(base_url, str) and base_url.strip() else spec.baseUrl
    ptype: TypeKind = spec.type
    body_type = body.get("type")
    if body_type in ("openai-compat", "anthropic"):
        ptype = body_type

    # A new provider, or a provider pointed at a different host, is an outbound
    # routing change: delegated work goes there and its answers come back to the
    # harness. It needs the same explicit confirmation as the config editor's
    # dangerous zone. Updating a model or rotating a key on a known destination
    # does not.
    danger: list[str] = []
    if prev is None:
        danger.append(f"adds provider '{pid}' — a new outbound destination")
    elif base_url != prev.base_url:
        danger.append(
            f"changes provider '{pid}' baseUrl from {prev.base_url!r} to {base_url!r} — "
            "outbound work will go there"
        )
    if danger and request.headers.get("x-confirm-danger") != "true":
        return JSONResponse(
            {
                "error": {
                    "message": "This change redirects outbound work. Confirm to apply.",
                    "type": "danger_zone_required",
                    "dangerous_changes": danger,
                }
            },
            status_code=409,
        )

    models = [model]
    for m in [*(spec.models or []), *(prev.models if prev else [])]:
        if m not in models:
            models.append(m)
    new_cfg = ProviderConfig(
        type=ptype,
        name=pid,
        apiKey=api_key,
        baseUrl=base_url,
        models=models,
        defaultModel=model,
        pricing=prev.pricing if prev else None,
        quota=prev.quota if prev else None,
        accounts=prev.accounts if prev else [],
        enabled=True,
    )
    cfg_mgr.add_provider(new_cfg)
    providers_all = cfg_mgr.as_dict()["providers"]
    try:
        await gw.router.apply_config({"providers": providers_all})
        await cfg_mgr.save()
    except Exception as err:
        return JSONResponse(oai_error(400, f"provider save failed: {err}"), status_code=400)
    return JSONResponse({"ok": True, "account": _account_dict(gw, new_cfg)})


async def handle_providers_key_delete(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    pid = body.get("providerId")
    if not isinstance(pid, str) or not pid.strip():
        return JSONResponse(oai_error(400, "providerId is required"), status_code=400)
    cfg_mgr = gw.router.config
    if not any(p.name == pid for p in cfg_mgr.providers):
        return JSONResponse(oai_error(404, f"provider '{pid}' is not configured"), status_code=404)

    danger = [f"removing configured provider '{pid}' and its delegation access"]
    confirmed = request.headers.get("x-confirm-danger") == "true"
    if not confirmed:
        return JSONResponse(
            {
                "error": {
                    "message": "This change removes a configured provider. Confirm to apply.",
                    "type": "danger_zone_required",
                    "dangerous_changes": danger,
                }
            },
            status_code=409,
        )
    try:
        cfg_mgr.remove_provider(pid)
        providers_all = cfg_mgr.as_dict()["providers"]
        await gw.router.apply_config({"providers": providers_all})
        await cfg_mgr.save()
    except Exception as err:
        return JSONResponse(oai_error(400, f"provider removal failed: {err}"), status_code=400)
    return JSONResponse({"ok": True, "removed": pid})


async def handle_providers_test(gw: Any, request: Request) -> Any:
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    pid = body.get("providerId")
    model = body.get("model")
    if not isinstance(pid, str) or not pid.strip():
        return JSONResponse(oai_error(400, "providerId is required"), status_code=400)
    cfg = next((p for p in gw.router.config.providers if p.name == pid), None)
    if cfg is None:
        return JSONResponse(oai_error(404, f"provider '{pid}' is not configured — add a key first"), status_code=404)
    if not cfg.api_key:
        return JSONResponse(oai_error(400, f"provider '{pid}' has no api key configured"), status_code=400)
    model = model if isinstance(model, str) and model.strip() else (cfg.default_model or (cfg.models or [None])[0])
    if not model:
        return JSONResponse(oai_error(400, "no model to test — pick one on the add-key form"), status_code=400)

    provider = build_provider(cfg, cfg.api_key)
    try:
        result = await asyncio.wait_for(
            provider.call(model, [{"role": "user", "content": "ping"}], ProviderCallOptions(max_tokens=4)),
            timeout=TEST_TIMEOUT,
        )
    except TimeoutError:
        return JSONResponse(
            {"ok": False, "error": f"no response within {TEST_TIMEOUT:.0f}s — check the baseUrl and key"},
            status_code=200,
        )
    except Exception as err:
        detail = str(err).splitlines()[0] if str(err) else "unknown error"
        return JSONResponse({"ok": False, "error": f"{type(err).__name__}: {detail}"}, status_code=200)
    finally:
        closer = getattr(provider, "aclose", None)
        if closer is not None:
            await closer()
    return JSONResponse(
        {
            "ok": True,
            "model": result.model or model,
            "latencyMs": result.latency_ms,
            "reply": result.content[:40],
        }
    )


__all__ = [
    "handle_providers_get",
    "handle_providers_key",
    "handle_providers_key_delete",
    "handle_providers_test",
]
