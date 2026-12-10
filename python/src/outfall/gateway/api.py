"""Port of `src/server/api.ts` — dashboard control-plane endpoints."""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.responses import Response

from outfall.core.policy import gate_warnings
from outfall.core.request_log import log_path_for, read_entries, summarise_usage
from outfall.privacy.audit import audit_salt, mask_hits
from outfall.privacy.crossing import read_crossings, summarise_crossings

from .util import SSE_HEADERS, SSE_QUEUE_MAX, enqueue_bounded, oai_error

SEVERITIES = ["critical", "high", "low"]


def _gate_block(router: Any) -> dict[str, Any]:
    """The gate's real state, not what a legacy config key implies.

    `legacyDelegation` used to mean "gate bypassed"; it does not any more
    (see core/policy.py). The dashboard reads this block instead of inventing
    the state from the raw flag, and `warnings` carries the config truths that
    deserve a line in the UI.
    """
    legacy = bool(router.config.legacy_delegation)
    active = router.sanitizer is not None
    return {
        "active": active,
        "bypass": not active,
        "legacyDelegation": legacy,
        "legacyIgnored": legacy and active,
        "warnings": gate_warnings(router.config),
    }


def _dump(v: Any) -> Any:
    if hasattr(v, "model_dump"):
        return json.loads(v.model_dump_json(by_alias=True))
    # Lists of models are the normal shape for config surfaces
    # (`delegationTargets`), and passing the list through untouched made
    # json.dumps fail on the items — /api/status and the events SSE both died
    # on any install with a delegation target configured.
    if isinstance(v, (list, tuple)):
        return [_dump(x) for x in v]
    if isinstance(v, dict):
        return {k: _dump(x) for k, x in v.items()}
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
                "reasoningEffort": p.reasoning_effort,
                "apiKey": None,
                "apiKeySet": bool(p.api_key),
                "accounts": [{"name": a.name, "apiKeySet": bool(a.api_key)} for a in (p.accounts or [])],
            }
            for p in router.config.providers
        ],
        "delegation": _dump(router.config.delegation),
        "privacy": _dump(router.config.privacy),
        "legacyDelegation": bool(router.config.legacy_delegation),
        "gate": _gate_block(router),
        "teacher": _dump(router.config.teacher),
        "knowledge": _dump(router.config.knowledge),
        "style": _dump(router.config.style),
        # Report the log that is actually running: the config field may be unset
        # while the default (on) is active and the path derived beside the config.
        "requestLog": {
            "enabled": bool(router.config.request_log.enabled) if router.config.request_log else False,
            "path": router.config.request_log.path if router.config.request_log else None,
            "effectivePath": log_path_for(router.config.source_path, router.config.request_log),
        },
        "decisionLog": {
            "enabled": bool(getattr(getattr(router, "decisions", None), "enabled", False)),
            "path": getattr(getattr(router, "decisions", None), "path", None),
        },
        "systemPrompt": router.config.system_prompt,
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
        "delegationTargets": _dump(router.config.delegation.targets),
        "privacy": _dump(router.config.privacy),
        "legacyDelegation": bool(router.config.legacy_delegation),
        "gate": _gate_block(router),
        "cost": router.cost_tracker.summary().to_dict(),
        "quotas": [q.to_dict() for q in router.quota_states()],
        # Per-account credential health: which keys are live, which are dead, and
        # when a throttled one is usable again.
        "providerHealth": router.remotes.health_summary(),
        "ask": router.ask_stats(),
        "systemPrompt": router.config.system_prompt,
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
    # New entries are already fingerprinted. Older files may hold raw values;
    # mask them on the way out so `/api/audit` can never serve a secret.
    salt = audit_salt(path)
    for entry in entries:
        if isinstance(entry.get("hits"), list):
            entry["hits"] = mask_hits(entry["hits"], salt)
    return entries[-limit:]


def dangerous_changes(patch: dict, current: dict) -> list[str]:
    out: list[str] = []

    p = patch.get("privacy")
    if isinstance(p, dict):
        cur_p = current["privacy"]
        if p.get("enabled") is False:
            out.append("disables the privacy gate — outbound delegation is no longer sanitized")
        # No warning for rewrite -> redact. They are the same code path now: the
        # legacy literal is accepted and behaves as redact, so switching between
        # them changes nothing and there is no downgrade to report. The old
        # warning implied a difference that no longer exists.
        if p.get("blockOnCritical") is False and cur_p and cur_p.block_on_critical:
            out.append("stops hard-blocking outbound calls that still contain critical info")
        if p.get("auditRawMatches") is True and not (cur_p and cur_p.audit_raw_matches):
            out.append(
                "stores raw secret values in the audit log (owner-only on disk; the API still masks them)"
            )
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

    if patch.get("legacyDelegation") is True and not current["legacyDelegation"]:
        out.append(
            "sets legacyDelegation — accepted for compatibility; it no longer bypasses the "
            "privacy gate (the gate turns off only with privacy.enabled=false)"
        )

    # Outbound routing is a security surface: whoever controls the destination
    # reads the request and authors the answer. A provider with a custom
    # baseUrl, or a changed delegation target, needs the same explicit
    # confirmation as turning the gate off.
    providers = patch.get("providers")
    if isinstance(providers, list):
        previous = {p["name"]: p for p in (current.get("providers") or []) if isinstance(p, dict)}
        for p in providers:
            if not isinstance(p, dict):
                continue
            name = p.get("name")
            before = previous.get(name)
            if before is None:
                out.append(f"adds provider '{name}' — new outbound destination, confirm its baseUrl")
            elif p.get("baseUrl") != before.get("baseUrl"):
                out.append(
                    f"changes provider '{name}' baseUrl from {before.get('baseUrl')!r} "
                    f"to {p.get('baseUrl')!r} — outbound work will go there"
                )

    delegation = patch.get("delegation")
    if isinstance(delegation, dict) and ("targets" in delegation or "fallback" in delegation):
        out.append("changes delegation targets/fallbacks — outbound work is redirected")

    teacher = patch.get("teacher")
    if isinstance(teacher, dict) and "targets" in teacher:
        out.append("changes teacher targets — ASK envelopes go to a new outbound destination")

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
            if p["mode"] not in ("redact", "rewrite"):
                return False, "privacy.mode must be redact (rewrite is accepted as a legacy alias)"
            # Normalise so the stored config converges on the value that actually
            # describes the behaviour, rather than keeping the dead literal alive
            # in a file the user will read back later.
            p_out["mode"] = "redact"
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
        if "crossingLogPath" in p:
            if not isinstance(p["crossingLogPath"], str):
                return False, "privacy.crossingLogPath must be a string"
            p_out["crossingLogPath"] = p["crossingLogPath"]
        if "defaultPrivate" in p:
            if not isinstance(p["defaultPrivate"], bool):
                return False, "privacy.defaultPrivate must be a boolean"
            p_out["defaultPrivate"] = p["defaultPrivate"]
        if "denyList" in p:
            if not isinstance(p["denyList"], list) or any(not isinstance(x, str) for x in p["denyList"]):
                return False, "privacy.denyList must be an array of strings"
            p_out["denyList"] = p["denyList"]
        if "auditRawMatches" in p:
            if not isinstance(p["auditRawMatches"], bool):
                return False, "privacy.auditRawMatches must be a boolean"
            p_out["auditRawMatches"] = p["auditRawMatches"]
        if "rehydrateToolArgs" in p:
            mode = p["rehydrateToolArgs"]
            if mode not in ("always", "never", "safe-tools"):
                return False, "privacy.rehydrateToolArgs must be always, never or safe-tools"
            p_out["rehydrateToolArgs"] = mode
        if "rehydrateSafeTools" in p:
            tools = p["rehydrateSafeTools"]
            if not isinstance(tools, list) or any(not isinstance(x, str) for x in tools):
                return False, "privacy.rehydrateSafeTools must be an array of strings"
            p_out["rehydrateSafeTools"] = tools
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

    if "local" in b:
        lc = b["local"]
        if not isinstance(lc, dict):
            return False, "local must be an object"
        l_out: dict[str, Any] = {}
        # `ollama` and `node-llama-cpp` are refused here as well as in
        # `LocalModelConfig`. The deeper validator would reject them anyway, but
        # a dashboard edit deserves the reason in its 400 rather than a pydantic
        # error surfaced three layers up — and a host that templates cannot
        # serve the worker contract (docs/WORKER-CONTRACT.md §3).
        if not isinstance(lc.get("provider"), str) or lc["provider"] not in ("openai", "completions"):
            return False, (
                "local.provider must be completions (a llama.cpp server — the one worker host) "
                "or openai (a hosted worker: native tool calls relay, but it does not "
                "render Outfall's protocol prompt)"
            )
        l_out["provider"] = lc["provider"]
        if not isinstance(lc.get("modelPath"), str) or not lc["modelPath"]:
            return False, "local.modelPath must be a non-empty string"
        l_out["modelPath"] = lc["modelPath"]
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
        if "grammar" in lc:
            if not isinstance(lc["grammar"], bool):
                return False, "local.grammar must be a boolean"
            l_out["grammar"] = lc["grammar"]
        if "reasoningEffort" in lc:
            effort = lc["reasoningEffort"]
            if effort is not None and effort not in ("none", "minimal", "low", "medium", "high"):
                return False, "local.reasoningEffort must be none, minimal, low, medium, high or null"
            l_out["reasoningEffort"] = effort
        if l_out["provider"] == "completions" and not l_out.get("baseUrl"):
            return False, "local.baseUrl is required when local.provider is completions"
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
            if "reasoningEffort" in p:
                effort = p["reasoningEffort"]
                if effort is not None and effort not in ("none", "minimal", "low", "medium", "high"):
                    return (
                        False,
                        f'provider "{p.get("name")}" reasoningEffort must be none, minimal, low, medium, high or null',
                    )  # noqa: E501
            if "pricing" in p:
                pr = p["pricing"]
                if pr is None:
                    # An explicit null clears the price table; omitting the key
                    # keeps it (a provider row is patched, not replaced).
                    p["pricing"] = None
                elif (
                    not isinstance(pr, dict)
                    or not isinstance(pr.get("inputPerMtok"), (int, float))
                    or not isinstance(pr.get("outputPerMtok"), (int, float))
                ):
                    return False, f'provider "{p.get("name")}" pricing needs inputPerMtok and outputPerMtok numbers'
                else:
                    p["pricing"] = {"inputPerMtok": pr["inputPerMtok"], "outputPerMtok": pr["outputPerMtok"]}
            if "quota" in p:
                q = p["quota"]
                if q is None:
                    # Same contract as pricing: null clears, omission keeps.
                    p["quota"] = None
                elif (
                    not isinstance(q, dict)
                    or q.get("window") not in ("5h", "daily", "monthly")
                    or not isinstance(q.get("tokenLimit"), (int, float))
                ):
                    return (
                        False,
                        f'provider "{p.get("name")}" quota needs window (5h|daily|monthly) and tokenLimit number',
                    )  # noqa: E501
                else:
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

    if "systemPrompt" in b:
        sp = b["systemPrompt"]
        if sp is not None and not isinstance(sp, str):
            return False, "systemPrompt must be a string or null"
        patch["systemPrompt"] = sp

    if "style" in b:
        st = b["style"]
        if st is not None and not isinstance(st, dict):
            return False, "style must be an object or null"
        if st is None:
            patch["style"] = None
        else:
            allowed = ("none", "caveman", "terse")
            st_out: dict[str, Any] = {}
            for key in ("worker", "remote"):
                if key in st:
                    if st[key] is not None and st[key] not in allowed:
                        return False, f"style.{key} must be one of {', '.join(allowed)} or null"
                    st_out[key] = st[key]
            patch["style"] = st_out

    if "requestLog" in b:
        rl = b["requestLog"]
        if not isinstance(rl, dict):
            return False, "requestLog must be an object"
        rl_out: dict[str, Any] = {}
        if "enabled" in rl:
            if not isinstance(rl["enabled"], bool):
                return False, "requestLog.enabled must be a boolean"
            rl_out["enabled"] = rl["enabled"]
        if "path" in rl:
            if rl["path"] is not None and not isinstance(rl["path"], str):
                return False, "requestLog.path must be a string or null"
            rl_out["path"] = rl["path"]
        patch["requestLog"] = rl_out

    if "knowledge" in b:
        kn = b["knowledge"]
        if not isinstance(kn, dict):
            return False, "knowledge must be an object"
        kn_out: dict[str, Any] = {}
        if "dir" in kn:
            if not isinstance(kn["dir"], str) or not kn["dir"]:
                return False, "knowledge.dir must be a non-empty string"
            kn_out["dir"] = kn["dir"]
        for key in ("topK", "maxNotes"):
            if key in kn:
                if not isinstance(kn[key], int) or kn[key] < 1:
                    return False, f"knowledge.{key} must be an integer >= 1"
                kn_out[key] = kn[key]
        if "stalenessDays" in kn:
            if not isinstance(kn["stalenessDays"], int) or kn["stalenessDays"] < 0:
                return False, "knowledge.stalenessDays must be an integer >= 0"
            kn_out["stalenessDays"] = kn["stalenessDays"]
        patch["knowledge"] = kn_out

    if "teacher" in b:
        tc = b["teacher"]
        if not isinstance(tc, dict):
            return False, "teacher must be an object"
        tc_out: dict[str, Any] = {}
        if "targets" in tc:
            if not isinstance(tc["targets"], list):
                return False, "teacher.targets must be an array"
            teacher_targets: list[dict[str, Any]] = []
            for raw in tc["targets"]:
                if not isinstance(raw, dict):
                    return False, "each teacher target needs provider and model strings"
                if not isinstance(raw.get("provider"), str) or not isinstance(raw.get("model"), str):
                    return False, "each teacher target needs provider and model strings"
                teacher_entry: dict[str, Any] = {
                    "taskPattern": raw.get("taskPattern"),
                    "provider": raw["provider"],
                    "model": raw["model"],
                    "maxCost": raw.get("maxCost") if isinstance(raw.get("maxCost"), (int, float)) else None,
                    "maxIterations": (
                        raw.get("maxIterations") if isinstance(raw.get("maxIterations"), (int, float)) else None
                    ),
                }
                if isinstance(teacher_entry["taskPattern"], str):
                    try:
                        re.compile(teacher_entry["taskPattern"])
                    except re.error:
                        return False, f'invalid regex in teacher taskPattern "{teacher_entry["taskPattern"]}"'
                fb = raw.get("fallback")
                if fb is not None:
                    if not isinstance(fb, list):
                        return False, "teacher.fallback must be an array"
                    fallbacks: list[dict[str, str]] = []
                    for item in fb:
                        if not isinstance(item, dict) or not isinstance(item.get("provider"), str) or not isinstance(
                            item.get("model"), str
                        ):
                            return False, "teacher fallback entries need provider and model strings"
                        fallbacks.append({"provider": item["provider"], "model": item["model"]})
                    teacher_entry["fallback"] = fallbacks
                teacher_targets.append(teacher_entry)
            tc_out["targets"] = teacher_targets
        if "maxAsksPerTask" in tc:
            if not isinstance(tc["maxAsksPerTask"], int) or tc["maxAsksPerTask"] < 0:
                return False, "teacher.maxAsksPerTask must be an integer >= 0"
            tc_out["maxAsksPerTask"] = tc["maxAsksPerTask"]
        if "maxOutputTokens" in tc:
            if not isinstance(tc["maxOutputTokens"], int) or tc["maxOutputTokens"] < 1:
                return False, "teacher.maxOutputTokens must be an integer >= 1"
            tc_out["maxOutputTokens"] = tc["maxOutputTokens"]
        if "autoAsk" in tc:
            if tc["autoAsk"] not in ("off", "on-tool-error"):
                return False, "teacher.autoAsk must be off or on-tool-error"
            tc_out["autoAsk"] = tc["autoAsk"]
        patch["teacher"] = tc_out

    if "decisionLog" in b:
        dl = b["decisionLog"]
        if not isinstance(dl, dict):
            return False, "decisionLog must be an object"
        dl_out: dict[str, Any] = {}
        if "enabled" in dl:
            if not isinstance(dl["enabled"], bool):
                return False, "decisionLog.enabled must be a boolean"
            dl_out["enabled"] = dl["enabled"]
        if "path" in dl:
            if dl["path"] is not None and not isinstance(dl["path"], str):
                return False, "decisionLog.path must be a string or null"
            dl_out["path"] = dl["path"]
        patch["decisionLog"] = dl_out

    return True, patch


# ---------------------------------------------------------------------------
# Dashboard static assets
# ---------------------------------------------------------------------------

FALLBACK_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>outfall</title>
<style>
body{
background:#0b0f14;color:#d7e0ea;font:14px/1.6 system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}
code{background:#151c25;padding:2px 6px;border-radius:6px}
</style>
</head>
<body>
<div id="root">
<h1>outfall</h1>
<p>Dashboard assets not found — expected them at <code>python/src/outfall/gateway/site/</code>.
Set <code>OUTFALL_DASHBOARD_DIR</code> to point at the SPA directory.</p>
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
    """Where the dashboard SPA is served from.

    The override is checked **first**. It used to be checked only when the
    packaged `site/` was missing, which meant it never applied on a real
    install — the packaged directory always exists there, so an override that
    only fires when the thing it overrides is absent is not an override. Two
    docs described it as working (`AGENTS.md`, `docs/MODEL-RUNNERS.md`).
    """
    override = os.environ.get("OUTFALL_DASHBOARD_DIR", "")
    if override and Path(override).is_dir():
        return override
    site = str(Path(__file__).parent / "site")
    if Path(site).is_dir():
        return site
    return None


def dashboard_file(rel: str) -> tuple[str, str] | None:
    """Returns (content, mime) or None."""
    root = _dashboard_root()
    if root:
        root_path = Path(root).resolve()
        target = (Path(root) / rel).resolve()
        # `is_relative_to` is the exact check: a string prefix also accepts a
        # sibling directory whose name merely begins with the root's.
        if target.is_relative_to(root_path) and target.is_file():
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
            oai_error(
                500,
                "Dashboard assets not found — expected gateway/site/ or OUTFALL_DASHBOARD_DIR",
                "dashboard_missing",
            ),
            status_code=500,
        )
    content, mime = file
    # The SPA has no build step; a stale app.js is a stale product. Stamp the
    # asset URLs with the files' mtimes so a reload always asks for a new URL,
    # even through a proxy that ignores revalidation.
    version = _dashboard_version()
    if version:
        content = content.replace("/dashboard/app.js", f"/dashboard/app.js?v={version}")
        content = content.replace("/dashboard/styles.css", f"/dashboard/styles.css?v={version}")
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
            # These files are edited in place (no build step). A one-hour
            # max-age meant a reload after a dashboard change served the old
            # JS/CSS from the browser cache — "static updates serve immediately"
            # was true on disk and false in the tab.
            "cache-control": "no-store, no-cache, must-revalidate, max-age=0",
            "pragma": "no-cache",
            "content-security-policy": "default-src 'self'; style-src 'self' 'unsafe-inline'",
        },
    )


def _dashboard_version() -> str:
    """A cache key for the in-place-edited dashboard assets."""
    root = _dashboard_root()
    if not root:
        return ""
    stamps: list[str] = []
    for name in ("app.js", "styles.css", "index.html"):
        try:
            stamps.append(str(int((Path(root) / name).stat().st_mtime)))
        except OSError:
            continue
    return ".".join(stamps)


async def handle_api_status(gw: Any) -> Any:
    await _probe_worker(gw.router)
    snap = status_snapshot(gw.router)
    snap["readOnly"] = gw.read_only
    return JSONResponse(snap)


async def _probe_worker(router: Any) -> None:
    """Refresh the worker's reachability before reporting it.

    The provider's own probe is cached (10 s) and bounded (3 s), and a probe is
    information, not a reason to fail the status call.
    """
    local = getattr(router, "local", None)
    probe = getattr(local, "probe", None)
    if not callable(probe):
        return
    try:
        await asyncio.wait_for(probe(), timeout=5)
    except Exception:
        return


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
    danger = dangerous_changes(
        patch,
        {
            "privacy": privacy,
            "legacyDelegation": bool(gw.router.config.legacy_delegation),
            "providers": [p.model_dump(by_alias=True) for p in gw.router.config.providers],
            "delegation": gw.router.config.delegation.model_dump(by_alias=True),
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


def handle_api_usage(gw: Any, request: Request) -> Any:
    """The dashboard's Usage tab — what the `outfall usage` CLI prints, over HTTP.

    Same genuine source as the CLI: the append-only request log this gateway
    wrote itself, read back through the one parser in `core/request_log.py`.
    A web view that invents its own numbers would silently disagree with the
    CLI on the same machine, and "same file, same numbers" is the reason the
    parser lives beside the writer."""
    params = request.query_params
    try:
        days = min(int(params.get("days", "14")), 90)
    except ValueError:
        days = 14
    # 24h by default, like the CLI: the ratios describe now, not the history.
    # `hours=0` or `hours=all` is the lifetime view.
    raw_hours = params.get("hours", "24")
    hours: float | None
    try:
        hours = None if raw_hours.lower() == "all" else (float(raw_hours) or None)
    except ValueError:
        hours = 24.0
    path = log_path_for(gw.router.config.source_path, gw.router.config.request_log)
    return JSONResponse(
        {"path": path, "days": days, **summarise_usage(read_entries(path), days, hours=hours)}
    )


async def handle_api_usage_reset(gw: Any, request: Request) -> Any:
    """Clear the usage history: archive the log, reset the session counters.

    Destructive by request, so it sits behind the same `x-confirm-danger` gate as
    provider removal. The log is archived rather than deleted, so the numbers on
    screen start from zero while the history that produced them still exists on
    disk.
    """
    if gw.read_only:
        return JSONResponse(
            oai_error(403, "Config is read-only on this gateway", "read_only_error"), status_code=403
        )
    if request.headers.get("x-confirm-danger") != "true":
        return JSONResponse(
            oai_error(
                409,
                "clearing usage history requires x-confirm-danger: true",
                "danger_zone_required",
            ),
            status_code=409,
        )
    archived = await gw.router.request_log.archive()
    gw.router.cost_tracker.reset()
    path = log_path_for(gw.router.config.source_path, gw.router.config.request_log)
    return JSONResponse({"ok": True, "path": path, "archived": archived})


def handle_api_model_profiles(gw: Any) -> Any:
    """The strengths/weaknesses table the router uses to order a chain.

    Read-only and prompt-free: these labels never enter a prompt, they only
    break ties between configured remote models. Keeping the table visible makes
    the routing decision explainable without reading the source.
    """
    from outfall.providers.model_profiles import PROFILES

    return JSONResponse(
        {"profiles": {model: profile.to_dict() for model, profile in sorted(PROFILES.items())}}
    )


def handle_api_connect(gw: Any) -> Any:
    """The commands a person needs to point a harness at this gateway.

    `docs/USER-JOURNEY.md` §4: connecting a harness is a command, not a
    tutorial. The dashboard knows the real port and key, so it should print the
    exact line instead of asking the user to assemble one.
    """
    base = str(getattr(gw, "url", "") or "")
    for wildcard in ("0.0.0.0", "[::]", "::"):
        base = base.replace(wildcard, "127.0.0.1")
    token = str(getattr(gw, "auth_token", "") or "")
    return JSONResponse(
        {
            "baseUrl": f"{base}/v1",
            "apiKey": token,
            "harnesses": [
                {
                    "id": "pi",
                    "name": "pi",
                    "setup": f"outfall connect pi --url {base} --api-key {token}",
                    "run": 'pi --provider outfall --model router "…"',
                },
                {
                    "id": "openai",
                    "name": "any OpenAI-compatible client",
                    "setup": f"base_url {base}/v1 · api_key {token} · model router",
                    "run": None,
                },
                {
                    "id": "anthropic",
                    "name": "any Anthropic-compatible client",
                    "setup": f"base_url {base} · api_key {token} · model router",
                    "run": None,
                },
            ],
        }
    )


async def handle_api_decisions(gw: Any, request: Request) -> Any:
    """Shadow decision records: what the router chose, and why.

    Observation only — nothing in the record is read back to route a turn. The
    endpoint exists so the policy work (which signals predict an escalation) and
    the lesson candidates can be inspected without opening the JSONL.
    """
    params = request.query_params
    try:
        limit = min(int(params.get("limit", "100")), 1000)
    except ValueError:
        limit = 100
    log = getattr(gw.router, "decisions", None)
    records = log.read(limit) if log is not None else []
    summary = log.summary() if log is not None else {}
    return JSONResponse(
        {
            "records": records,
            "summary": summary,
            "path": getattr(log, "path", None),
            "enabled": bool(getattr(log, "enabled", False)),
        }
    )


async def handle_api_crossings(gw: Any, request: Request) -> Any:
    """The crossing ledger: what left, what it cost, and what stayed.

    The audit log says the gate saw something; this says exactly which bytes
    crossed and under what handover. `include_payload=0` drops the payloads for
    a list view; the default keeps them because "exactly what left" is the
    question the endpoint exists to answer.
    """
    params = request.query_params
    try:
        limit = int(params.get("limit", "100"))
    except ValueError:
        limit = 100
    task_id = params.get("taskId") or None
    include_payload = (params.get("payload") or "").lower() not in ("0", "false", "no")
    path = gw.router.crossings.path
    records = await asyncio.to_thread(
        read_crossings, path, limit, task_id=task_id, include_payload=include_payload
    )
    return JSONResponse(
        {
            "records": records,
            "summary": summarise_crossings(records),
            "path": path,
            "enabled": gw.router.crossings.enabled,
        }
    )


def sse_event_frame(seq: int, payload: dict[str, Any]) -> str:
    """One SSE frame with a sequence id, so `Last-Event-ID` can resume."""
    return f"id: {seq}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


def handle_api_events(gw: Any, request: Request) -> Any:
    import asyncio

    queue: asyncio.Queue[str] = asyncio.Queue(maxsize=SSE_QUEUE_MAX)
    dropped = 0

    def frame(seq: int, ev: Any) -> str:
        return sse_event_frame(seq, {"kind": "event", "event": json.loads(ev.model_dump_json(by_alias=True))})

    def on_event(ev: Any) -> None:
        # `event_seq` is read synchronously inside the same emission that just
        # handed us `ev`, so the id labels exactly this event.
        nonlocal dropped
        if not enqueue_bounded(queue, frame(gw.router.event_seq, ev)):
            # A slow tab must not grow memory for the life of the connection.
            # The client can resume from its last id; tell it there was a hole.
            dropped += 1

    unsubscribe = gw.router.on_event(on_event)

    # Resume support: a browser EventSource reconnects automatically and sends
    # `Last-Event-ID` with the last id it saw. Without replay the dashboard
    # showed a silent hole after any drop-out. An explicit `?since=0` means
    # "everything you still have" — presence of the parameter is the signal.
    raw_last = request.headers.get("last-event-id") or request.query_params.get("since")
    has_last = False
    last_seq = 0
    if raw_last:
        has_last = True
        try:
            last_seq = int(raw_last)
        except ValueError:
            has_last = False
            last_seq = 0

    async def gen() -> Any:
        nonlocal dropped
        try:
            yield "retry: 2000\n\n"
            yield f"data: {json.dumps({'kind': 'snapshot', 'status': status_snapshot(gw.router)}, separators=(',', ':'))}\n\n"  # noqa: E501
            if has_last:
                for seq, ev in gw.router.events_since(last_seq):
                    yield frame(seq, ev)
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15)
                    yield item
                    if dropped:
                        yield f"data: {json.dumps({'kind': 'gap', 'dropped': dropped}, separators=(',', ':'))}\n\n"  # noqa: E501
                        dropped = 0
                except TimeoutError:
                    if dropped:
                        yield f"data: {json.dumps({'kind': 'gap', 'dropped': dropped}, separators=(',', ':'))}\n\n"  # noqa: E501
                        dropped = 0
                    yield ": ping\n\n"
        finally:
            unsubscribe()

    return StreamingResponse(gen(), media_type="text/event-stream", headers=SSE_HEADERS)
