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

from outfall.contracts import ProviderConfig, ProviderPricing
from outfall.gateway.util import oai_error
from outfall.providers.catalog import CATALOG, TypeKind, catalog_dicts, spec_for
from outfall.providers.discovery import DiscoveryError, list_models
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
        "pricing": p.pricing.model_dump(by_alias=True) if p.pricing else None,
        "quota": p.quota.model_dump(by_alias=True) if p.quota else None,
        "reasoningEffort": p.reasoning_effort,
        # Per-account health: a key can be unknown / ok / degraded / dead /
        # rate-limited. The dashboard needs this to say *why* a provider is not
        # taking work, not just whether a key string exists.
        "health": gw.router.remotes.health_summary().get(p.name, []),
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

    # Partial updates are the normal dashboard path (rotate a key, change a
    # model, disable a provider). Missing fields keep the stored value — using
    # the catalog default here silently re-enabled a disabled provider and
    # reset a custom baseUrl on every model edit.
    model_in = body.get("defaultModel", body.get("model"))
    model = (
        model_in.strip()
        if isinstance(model_in, str) and model_in.strip()
        else (prev.default_model if prev and prev.default_model else spec.defaultModel)
    )
    base_in = body.get("baseUrl")
    base_url = (
        base_in.strip()
        if isinstance(base_in, str) and base_in.strip()
        else (prev.base_url if prev and prev.base_url else spec.baseUrl)
    )
    ptype: TypeKind = prev.type if prev else spec.type
    body_type = body.get("type")
    if body_type in ("openai-compat", "anthropic"):
        ptype = body_type
    enabled = prev.enabled if prev else True
    if isinstance(body.get("enabled"), bool):
        enabled = bool(body["enabled"])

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

    models_in = body.get("models")
    if isinstance(models_in, list) and models_in and all(isinstance(m, str) and m.strip() for m in models_in):
        models = []
        for raw_model in [*(str(m).strip() for m in models_in), model]:
            if raw_model and raw_model not in models:
                models.append(raw_model)
    else:
        models = [model]
        for m in [*(spec.models or []), *(prev.models if prev else [])]:
            if m not in models:
                models.append(m)

    pricing = prev.pricing if prev else None
    if isinstance(body.get("pricing"), dict):
        raw_pricing = body["pricing"]
        try:
            pricing = ProviderPricing.model_validate(raw_pricing)
        except Exception:
            return JSONResponse(
                oai_error(400, "pricing needs numeric inputPerMtok and outputPerMtok"),
                status_code=400,
            )

    effort = prev.reasoning_effort if prev else None
    if "reasoningEffort" in body:
        raw_effort = body["reasoningEffort"]
        if raw_effort is not None and raw_effort not in ("none", "minimal", "low", "medium", "high"):
            return JSONResponse(
                oai_error(400, "reasoningEffort must be none, minimal, low, medium, high or null"),
                status_code=400,
            )
        effort = raw_effort

    new_cfg = ProviderConfig(
        type=ptype,
        name=pid,
        apiKey=api_key,
        baseUrl=base_url,
        models=models,
        defaultModel=model,
        pricing=pricing,
        quota=prev.quota if prev else None,
        accounts=prev.accounts if prev else [],
        enabled=enabled,
        reasoningEffort=effort,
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


async def handle_providers_models(gw: Any, request: Request) -> Any:
    """List the models a provider key can use — the add-key form's picker.

    Accepts either a configured account (`providerId`, whose stored key and
    baseUrl are the defaults) or an ad-hoc triple (`type` + `baseUrl` + `apiKey`)
    so a key can be checked before it is saved. This mutates nothing, so it is
    allowed on a read-only gateway; failures are `200 {"ok": false}` like the
    test endpoint, because "the provider said no" is an answer, not a crash.
    """
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)

    pid = body.get("providerId")
    cfg = None
    spec = None
    if isinstance(pid, str) and pid.strip():
        pid = pid.strip()
        cfg = next((p for p in gw.router.config.providers if p.name == pid), None)
        spec = spec_for(pid)

    kind = body.get("type")
    if kind not in ("openai-compat", "anthropic"):
        kind = cfg.type if cfg else (spec.type if spec else None)
    if kind not in ("openai-compat", "anthropic"):
        return JSONResponse(
            oai_error(400, "type must be 'openai-compat' or 'anthropic'"),
            status_code=400,
        )

    base_in = body.get("baseUrl")
    base_url = (
        base_in.strip()
        if isinstance(base_in, str) and base_in.strip()
        else (cfg.base_url if cfg and cfg.base_url else (spec.baseUrl if spec else ""))
    )
    key_in = body.get("apiKey")
    api_key = key_in.strip() if isinstance(key_in, str) and key_in.strip() else (cfg.api_key if cfg else "")
    if not api_key:
        return JSONResponse({"ok": False, "error": "enter this provider's API key first"})

    try:
        models = await list_models(kind, base_url, api_key)
    except DiscoveryError as err:
        return JSONResponse({"ok": False, "error": str(err)})
    return JSONResponse({"ok": True, "models": models, "count": len(models)})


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
    "handle_providers_models",
    "handle_providers_test",
]
