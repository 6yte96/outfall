"""Port of `src/server/api.ts` — dashboard control-plane endpoints."""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.responses import Response

from .util import SSE_HEADERS, oai_error

SEVERITIES = ["critical", "high", "low"]


def _dump(v: Any) -> Any:
    if hasattr(v, "model_dump"):
        return json.loads(v.model_dump_json(by_alias=True))
    return v


def sanitized_config(router: Any) -> dict[str, Any]:
    local = router.config.local
    return {
        "local": {
            **json.loads(local.model_dump_json(by_alias=True)),
            "apiKey": None,
            "apiKeySet": bool(local.api_key),
        },
        "providers": [
            {
                "name": p.name,
                "type": p.type,
                "models": p.models,
                "defaultModel": p.default_model,
                "baseUrl": p.base_url,
                "enabled": p.enabled,
                "pricing": _dump(p.pricing),
                "quota": _dump(p.quota),
                "apiKey": None,
                "apiKeySet": bool(p.api_key),
                "accounts": [{"name": a.name, "apiKeySet": bool(a.api_key)} for a in (p.accounts or [])],
            }
            for p in router.config.providers
        ],
        "delegation": _dump(router.config.delegation),
        "privacy": _dump(router.config.privacy),
        "tools": _dump(router.config.tools),
        "legacyDelegation": bool(router.config.legacy_delegation),
        "teacher": _dump(router.config.teacher),
        "knowledge": _dump(router.config.knowledge),
    }


def _stats_dict(stats: Any) -> dict[str, Any]:
    data = asdict(stats)
    data["modelId"] = data.pop("model_id", "")
    data["memoryUsageMb"] = data.pop("memory_usage_mb", 0)
    data["contextUsed"] = data.pop("context_used", 0)
    data["contextMax"] = data.pop("context_max", 0)
    data["totalTokensGenerated"] = data.pop("total_tokens_generated", 0)
    data["avgLatencyMs"] = data.pop("avg_latency_ms", 0)
    return data


def status_snapshot(router: Any) -> dict[str, Any]:
    providers = []
    for name in router.remotes.list():
        conf = next((p for p in router.config.providers if p.name == name and p.enabled), None)
        rp = router.remotes.get(name)
        if conf:
            providers.append(
                {"name": name, "type": conf.type, "models": conf.models, "defaultModel": conf.default_model}
            )
        else:
            providers.append({"name": name, "type": getattr(rp, "type", "unknown"), "models": [], "defaultModel": None})
    local = router.local
    return {
        "worker": ({**_stats_dict(local.stats()), "modelId": local.model_id} if local is not None else None),
        "providers": providers,
        "tools": router.tools.list() if router.tools else [],
        "delegationTargets": _dump(router.config.delegation.targets),
        "privacy": _dump(router.config.privacy),
        "legacyDelegation": bool(router.config.legacy_delegation),
        "cost": router.cost_tracker.summary().to_dict(),
        "quotas": [q.to_dict() for q in router.quota_states()],
        "compression": {
            "calls": router.compression_stats().calls,
            "savedChars": router.compression_stats().saved_chars,
        },
        "ask": router.ask_stats(),
    }


async def read_audit_log(path: str | None, limit: int, outcome: str | None = None, q: str | None = None) -> list[dict]:
    if not path:
        return []
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    entries: list[dict] = []
    for line in text.splitlines():
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if outcome:
        entries = [e for e in entries if e.get("outcome") == outcome]
    if q:
        needle = q.lower()
        entries = [
            e
            for e in entries
            if needle
            in f"{e.get('taskId')} {e.get('targetProvider')} {e.get('targetModel')} {json.dumps(e.get('hits'))}".lower()  # noqa: E501
        ]
    return entries[-limit:]


def dangerous_changes(patch: dict, current: dict) -> list[str]:
    out: list[str] = []

    p = patch.get("privacy")
    if isinstance(p, dict):
        cur_p = current["privacy"]
        if p.get("enabled") is False:
            out.append("disables the privacy gate — outbound delegation is no longer sanitized")
        if p.get("mode") == "redact" and cur_p and cur_p.mode == "rewrite":
            out.append("downgrades privacy mode from rewrite to deterministic redact")
        if p.get("blockOnCritical") is False and cur_p and cur_p.block_on_critical:
            out.append("stops hard-blocking outbound calls that still contain critical info")
        if p.get("patterns") is not None and cur_p is not None and cur_p.patterns:
            removed = [x for x in cur_p.patterns if x.label not in {y.get("label") for y in p["patterns"]}]
            if removed:
                out.append(f"removes custom privacy patterns: {', '.join(r.label for r in removed)}")
            weakened = [
                n
                for n in p["patterns"]
                if any(
                    o.label == n.get("label") and o.severity in ("critical", "high") and n.get("severity") == "low"
                    for o in cur_p.patterns
                )
            ]
            if weakened:
                out.append(f"lowers severity of patterns: {', '.join(w.get('label', '') for w in weakened)}")

    t = patch.get("tools")
    if isinstance(t, dict):
        cur_t = current["tools"]
        if t.get("allowList") is not None and cur_t is not None:
            added = [name for name in t["allowList"] if name not in cur_t.allow_list]
            if added:
                out.append(f"adds tools to the worker: {', '.join(added)}")
        shell = t.get("shell")
        if isinstance(shell, dict):
            cur_shell = getattr(cur_t, "shell", None) if cur_t else None
            if shell.get("allowAll") is True and not (cur_shell and cur_shell.allow_all):
                out.append("allows the worker to run ANY shell command")
            if shell.get("allowCommands"):
                cur_cmds = [c for c in (cur_shell.allow_commands if cur_shell else [])]
                added = [c for c in shell["allowCommands"] if c not in cur_cmds]
                if added:
                    out.append(f"adds shell commands to the allow-list: {', '.join(added)}")
        web = t.get("web")
        if isinstance(web, dict) and web.get("allowedHosts"):
            cur_hosts = getattr(getattr(cur_t, "web", None) if cur_t else None, "allowed_hosts", None) or []
            added = [h for h in web["allowedHosts"] if h not in cur_hosts]
            if added:
                out.append(f"adds web hosts the worker may fetch: {', '.join(added)}")

    if patch.get("legacyDelegation") is True and not current["legacyDelegation"]:
        out.append("enables legacyDelegation — raw conversations are sent to remotes with no privacy gate")

    return out


def validate_patch(body: Any) -> tuple[bool, dict | str]:
    """Returns (ok, patch_or_error)."""
    if not isinstance(body, dict):
        return False, "body must be an object"
    b = body
    patch: dict[str, Any] = {}

    if "legacyDelegation" in b:
        if not isinstance(b["legacyDelegation"], bool):
            return False, "legacyDelegation must be a boolean"
        patch["legacyDelegation"] = b["legacyDelegation"]

    if "privacy" in b:
        p = b["privacy"]
        if not isinstance(p, dict):
            return False, "privacy must be an object"
        p_out: dict[str, Any] = {}
        if "mode" in p:
            if p["mode"] not in ("rewrite", "redact"):
                return False, "privacy.mode must be rewrite or redact"
            p_out["mode"] = p["mode"]
        if "blockOnCritical" in p:
            if not isinstance(p["blockOnCritical"], bool):
                return False, "privacy.blockOnCritical must be a boolean"
            p_out["blockOnCritical"] = p["blockOnCritical"]
        if "enabled" in p:
            if not isinstance(p["enabled"], bool):
                return False, "privacy.enabled must be a boolean"
            p_out["enabled"] = p["enabled"]
        if "auditLogPath" in p:
            if not isinstance(p["auditLogPath"], str):
                return False, "privacy.auditLogPath must be a string"
            p_out["auditLogPath"] = p["auditLogPath"]
        if "patterns" in p:
            if not isinstance(p["patterns"], list):
                return False, "privacy.patterns must be an array"
            patterns: list[dict[str, str]] = []
            for raw in p["patterns"]:
                if not isinstance(raw, dict):
                    return False, "each privacy pattern needs label and regex strings"
                if not isinstance(raw.get("label"), str) or not isinstance(raw.get("regex"), str):
                    return False, "each privacy pattern needs label and regex strings"
                if "severity" in raw and raw["severity"] not in SEVERITIES:
                    return False, f"pattern severity must be one of {', '.join(SEVERITIES)}"
                try:
                    re.compile(raw["regex"])
                except re.error:
                    return False, f'invalid regex in pattern "{raw["label"]}"'
                patterns.append(
                    {
                        "label": raw["label"],
                        "regex": raw["regex"],
                        "severity": raw.get("severity", "high"),
                    }
                )
            p_out["patterns"] = patterns
        patch["privacy"] = p_out

    if "tools" in b:
        t = b["tools"]
        if not isinstance(t, dict):
            return False, "tools must be an object"
        out: dict[str, Any] = {}
        if "enabled" in t:
            if not isinstance(t["enabled"], bool):
                return False, "tools.enabled must be a boolean"
            out["enabled"] = t["enabled"]
        if "allowList" in t:
            if not isinstance(t["allowList"], list) or any(not isinstance(x, str) for x in t["allowList"]):
                return False, "tools.allowList must be an array of strings"
            out["allowList"] = t["allowList"]
        if "cwd" in t:
            if not isinstance(t["cwd"], str):
                return False, "tools.cwd must be a string"
            out["cwd"] = t["cwd"]
        if "maxOutputChars" in t:
            if not isinstance(t["maxOutputChars"], (int, float)):
                return False, "tools.maxOutputChars must be a number"
            out["maxOutputChars"] = t["maxOutputChars"]
        if "shell" in t:
            s = t["shell"]
            if not isinstance(s, dict):
                return False, "tools.shell must be an object"
            shell: dict[str, Any] = {"allowCommands": []}
            if "allowCommands" in s:
                if not isinstance(s["allowCommands"], list) or any(not isinstance(x, str) for x in s["allowCommands"]):
                    return False, "tools.shell.allowCommands must be an array of strings"
                shell["allowCommands"] = s["allowCommands"]
            if "allowAll" in s:
                if not isinstance(s["allowAll"], bool):
                    return False, "tools.shell.allowAll must be a boolean"
                shell["allowAll"] = s["allowAll"]
            out["shell"] = shell
        if "web" in t:
            w = t["web"]
            if not isinstance(w, dict):
                return False, "tools.web must be an object"
            web: dict[str, Any] = {}
            if "searchBaseUrl" in w:
                if not isinstance(w["searchBaseUrl"], str):
                    return False, "tools.web.searchBaseUrl must be a string"
                web["searchBaseUrl"] = w["searchBaseUrl"]
            if "allowedHosts" in w:
                if not isinstance(w["allowedHosts"], list) or any(not isinstance(x, str) for x in w["allowedHosts"]):
                    return False, "tools.web.allowedHosts must be an array of strings"
                web["allowedHosts"] = w["allowedHosts"]
            out["web"] = web
        patch["tools"] = out

    if "local" in b:
        lc = b["local"]
        if not isinstance(lc, dict):
            return False, "local must be an object"
        l_out: dict[str, Any] = {}
        if not isinstance(lc.get("provider"), str) or lc["provider"] not in ("node-llama-cpp", "ollama", "openai"):
            return False, "local.provider must be node-llama-cpp, ollama, or openai"
        out["provider"] = lc["provider"]
        if not isinstance(lc.get("modelPath"), str) or not lc["modelPath"]:
            return False, "local.modelPath must be a non-empty string"
        out["modelPath"] = lc["modelPath"]
        if "nCtx" in lc:
            if not isinstance(lc["nCtx"], (int, float)) or lc["nCtx"] < 256:
                return False, "local.nCtx must be a number >= 256"
            l_out["nCtx"] = lc["nCtx"]
        if "nGpuLayers" in lc:
            if not isinstance(lc["nGpuLayers"], (int, float)):
                return False, "local.nGpuLayers must be a number"
            l_out["nGpuLayers"] = lc["nGpuLayers"]
        if "baseUrl" in lc:
            if not isinstance(lc["baseUrl"], str):
                return False, "local.baseUrl must be a string"
            l_out["baseUrl"] = lc["baseUrl"]
        if "apiKey" in lc:
            if lc["apiKey"] is not None and not isinstance(lc["apiKey"], str):
                return False, "local.apiKey must be a string or null"
            l_out["apiKey"] = "" if lc["apiKey"] is None else lc["apiKey"]
        patch["local"] = l_out

    if "providers" in b:
        if not isinstance(b["providers"], list):
            return False, "providers must be an array"
        providers: list[dict[str, Any]] = []
        for raw in b["providers"]:
            if not isinstance(raw, dict):
                return False, "each provider needs a name string"
            p = raw
            if not isinstance(p.get("name"), str) or not p["name"]:
                return False, "each provider needs a name string"
            if p.get("type") not in ("openai-compat", "anthropic"):
                return False, f'provider "{p.get("name")}" type must be openai-compat or anthropic'
            if (
                not isinstance(p.get("models"), list)
                or len(p["models"]) == 0
                or any(not isinstance(m, str) for m in p["models"])
            ):
                return False, f'provider "{p.get("name")}" needs a non-empty models array of strings'
            if "defaultModel" in p and not isinstance(p["defaultModel"], str):
                return False, f'provider "{p.get("name")}" defaultModel must be a string'
            if "baseUrl" in p and not isinstance(p["baseUrl"], str):
                return False, f'provider "{p.get("name")}" baseUrl must be a string'
            if "apiKey" in p and p["apiKey"] is not None and not isinstance(p["apiKey"], str):
                return False, f'provider "{p.get("name")}" apiKey must be a string or null'
            if "enabled" in p and not isinstance(p["enabled"], bool):
                return False, f'provider "{p.get("name")}" enabled must be a boolean'
            if "pricing" in p:
                pr = p["pricing"]
                if (
                    not isinstance(pr, dict)
                    or not isinstance(pr.get("inputPerMtok"), (int, float))
                    or not isinstance(pr.get("outputPerMtok"), (int, float))
                ):
                    return False, f'provider "{p.get("name")}" pricing needs inputPerMtok and outputPerMtok numbers'
                p["pricing"] = {"inputPerMtok": pr["inputPerMtok"], "outputPerMtok": pr["outputPerMtok"]}
            if "quota" in p:
                q = p["quota"]
                if (
                    not isinstance(q, dict)
                    or q.get("window") not in ("5h", "daily", "monthly")
                    or not isinstance(q.get("tokenLimit"), (int, float))
                ):
                    return (
                        False,
                        f'provider "{p.get("name")}" quota needs window (5h|daily|monthly) and tokenLimit number',
                    )  # noqa: E501
                if "resetTime" in q and not isinstance(q["resetTime"], str):
                    return False, f'provider "{p.get("name")}" quota.resetTime must be a string'
                cleaned: dict[str, Any] = {"window": q["window"], "tokenLimit": q["tokenLimit"]}
                if "resetTime" in q:
                    cleaned["resetTime"] = q["resetTime"]
                p["quota"] = cleaned
            if "accounts" in p:
                if not isinstance(p["accounts"], list):
                    return False, f'provider "{p.get("name")}" accounts must be an array'
                accounts: list[dict[str, Any]] = []
                for ac_raw in p["accounts"]:
                    ac = ac_raw if isinstance(ac_raw, dict) else {}
                    if "apiKey" in ac and ac["apiKey"] is not None and not isinstance(ac["apiKey"], str):
                        return False, f'provider "{p.get("name")}" account apiKey must be a string or null'
                    if "name" in ac and not isinstance(ac["name"], str):
                        return False, f'provider "{p.get("name")}" account name must be a string'
                    entry: dict[str, Any] = {"apiKey": ac.get("apiKey")}
                    if isinstance(ac.get("name"), str):
                        entry["name"] = ac["name"]
                    accounts.append(entry)
                p["accounts"] = accounts
            providers.append(p)
        patch["providers"] = providers

    if "delegation" in b:
        d = b["delegation"]
        if not isinstance(d, dict):
            return False, "delegation must be an object"
        d_out: dict[str, Any] = {}
        if "targets" in d:
            if not isinstance(d["targets"], list):
                return False, "delegation.targets must be an array"
            targets: list[dict[str, Any]] = []
            for raw in d["targets"]:
                if not isinstance(raw, dict):
                    return False, "each delegation target needs provider and model strings"
                t = raw
                if not isinstance(t.get("provider"), str) or not isinstance(t.get("model"), str):
                    return False, "each delegation target needs provider and model strings"
                if "taskPattern" in t:
                    if not isinstance(t["taskPattern"], str):
                        return False, "taskPattern must be a string"
                    try:
                        re.compile(t["taskPattern"])
                    except re.error:
                        return False, f'invalid regex in taskPattern "{t["taskPattern"]}"'
                targets.append(
                    {
                        "taskPattern": t.get("taskPattern"),
                        "provider": t["provider"],
                        "model": t["model"],
                        "maxCost": t["maxCost"] if isinstance(t.get("maxCost"), (int, float)) else None,
                        "maxIterations": t["maxIterations"]
                        if isinstance(t.get("maxIterations"), (int, float))
                        else None,
                    }
                )
            d_out["targets"] = targets
        if "fallback" in d:
            f = d["fallback"]
            if not isinstance(f, list):
                return False, "delegation.fallback needs an array of { provider, model }"
            entries: list[dict[str, str]] = []
            for item in f:
                rec = item if isinstance(item, dict) else {}
                if not isinstance(rec.get("provider"), str) or not isinstance(rec.get("model"), str):
                    return False, "delegation.fallback entries need provider and model strings"
                entries.append({"provider": rec["provider"], "model": rec["model"]})
            d_out["fallback"] = entries
        if "defaults" in d:
            df = d["defaults"]
            if not isinstance(df, dict) or not all(
                isinstance(df.get(k), (int, float)) for k in ("maxCost", "maxIterations", "timeoutSec")
            ):
                return False, "delegation.defaults needs maxCost, maxIterations and timeoutSec numbers"
            d_out["defaults"] = {
                "maxCost": df["maxCost"],
                "maxIterations": df["maxIterations"],
                "timeoutSec": df["timeoutSec"],
            }
        patch["delegation"] = d_out

    return True, patch


# ---------------------------------------------------------------------------
# Dashboard static assets
# ---------------------------------------------------------------------------

FALLBACK_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>alone-router</title>
<style>
body{
background:#0b0f14;color:#d7e0ea;font:14px/1.6 system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}
code{background:#151c25;padding:2px 6px;border-radius:6px}
</style>
</head>
<body>
<div id="root">
<h1>alone<span style="color:#5b8cff">·</span>router</h1>
<p>Dashboard not built yet — run <code>uv run alone-router serve</code>
with a built <code>dashboard/dist</code> to load the React control plane.</p>
</div>
</body>
</html>"""

MIME: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def _dashboard_root() -> str | None:
    site = str(Path(__file__).parent / "site")
    if Path(site).is_dir():
        return site
    candidates = [
        os.environ.get("ALONE_ROUTER_DASHBOARD_DIR", ""),
        str(Path.cwd() / "dashboard" / "dist"),
        str(Path.cwd().parent / "dashboard" / "dist"),
    ]
    for d in candidates:
        if d and Path(d).is_dir():
            return d
    return None


def dashboard_file(rel: str) -> tuple[str, str] | None:
    """Returns (content, mime) or None."""
    root = _dashboard_root()
    if root:
        target = (Path(root) / rel).resolve()
        if str(target).startswith(str(Path(root).resolve())) and target.is_file():
            mime = MIME.get(target.suffix)
            if mime:
                return target.read_text(encoding="utf-8"), mime
    if rel == "index.html":
        return FALLBACK_HTML, "text/html; charset=utf-8"
    return None


def handle_dashboard(gw: Any, request: Request) -> Any:
    # The SPA is public shell — zero data inside. Every API/LLM endpoint
    # still requires auth, and the page itself shows the unlock modal when
    # no token is in the URL or localStorage.
    _ = request
    file = dashboard_file("index.html")
    if not file:
        return JSONResponse(
            oai_error(500, "Dashboard not built — build the React control plane first", "dashboard_missing"),
            status_code=500,
        )
    content, mime = file
    return Response(content=content, media_type=mime, headers={"cache-control": "no-store"})


def handle_dashboard_asset(asset_path: str) -> Any:
    rel = asset_path.replace("\\", "/")
    if not rel or rel.startswith("/") or ".." in rel.split("/"):
        return JSONResponse(
            oai_error(404, f"No dashboard asset: /dashboard/{asset_path}", "not_found_error"), status_code=404
        )
    file = dashboard_file(rel)
    if not file:
        return JSONResponse(
            oai_error(404, f"No dashboard asset: /dashboard/{asset_path}", "not_found_error"), status_code=404
        )
    content, mime = file
    return Response(
        content=content,
        media_type=mime,
        headers={
            "cache-control": "public, max-age=3600",
            "content-security-policy": "default-src 'self'; style-src 'self' 'unsafe-inline'",
        },
    )


def handle_api_status(gw: Any) -> Any:
    snap = status_snapshot(gw.router)
    snap["readOnly"] = gw.read_only
    return JSONResponse(snap)


async def handle_api_config(gw: Any, request: Request) -> Any:
    if gw.read_only:
        return JSONResponse(oai_error(403, "Config is read-only on this gateway", "read_only_error"), status_code=403)
    raw = await request.body()
    if not raw.strip():
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    ok, patch_or_err = validate_patch(body)
    if not ok:
        return JSONResponse(oai_error(400, str(patch_or_err)), status_code=400)
    assert isinstance(patch_or_err, dict)
    patch = patch_or_err

    privacy = gw.router.config.privacy
    tools = gw.router.config.tools
    danger = dangerous_changes(
        patch,
        {
            "privacy": privacy,
            "tools": tools,
            "legacyDelegation": bool(gw.router.config.legacy_delegation),
        },
    )
    confirmed = request.headers.get("x-confirm-danger") == "true"
    if danger and not confirmed:
        return JSONResponse(
            {
                "error": {
                    "message": "This change widens the security surface. Confirm to apply.",
                    "type": "danger_zone_required",
                    "dangerous_changes": danger,
                }
            },
            status_code=409,
        )
    try:
        await gw.router.apply_config(patch)
    except Exception as err:
        return JSONResponse(oai_error(400, f"Config apply failed: {err}"), status_code=400)
    await gw.router.config.save()
    return JSONResponse(sanitized_config(gw.router))


async def handle_api_audit(gw: Any, request: Request) -> Any:
    params = request.query_params
    try:
        limit = min(int(params.get("limit", "100")), 500)
    except ValueError:
        limit = 100
    outcome = params.get("outcome") or None
    q = params.get("q") or None
    privacy = gw.router.config.privacy
    path = privacy.audit_log_path if privacy else None
    entries = await read_audit_log(path, limit, outcome, q)
    return JSONResponse({"entries": entries, "total": len(entries)})


def handle_api_events(gw: Any, request: Request) -> Any:
    import asyncio
    import json as _json

    queue: asyncio.Queue[str] = asyncio.Queue()

    def send(ev: Any) -> None:
        queue.put_nowait(f"data: {_json.dumps(ev, separators=(',', ':'))}\n\n")

    def on_event(ev: Any) -> None:
        send({"kind": "event", "event": json.loads(ev.model_dump_json(by_alias=True))})

    unsubscribe = gw.router.on_event(on_event)

    async def gen() -> Any:
        try:
            yield "retry: 2000\n\n"
            yield f"data: {_json.dumps({'kind': 'snapshot', 'status': status_snapshot(gw.router)}, separators=(',', ':'))}\n\n"  # noqa: E501
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15)
                    yield item
                except TimeoutError:
                    yield ": ping\n\n"
        finally:
            unsubscribe()

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)
