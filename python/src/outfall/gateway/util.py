"""Port of `src/server/util.ts` — response helpers for the gateway."""

from __future__ import annotations

import json
import math
import re
from typing import Any

MAX_BODY_BYTES = 5_000_000

CORS_ALLOW_METHODS = "GET, POST, OPTIONS"
CORS_ALLOW_HEADERS = (
    "Content-Type, Authorization, x-api-key, anthropic-version, anthropic-dangerous-direct-browser-access"
)
_LOCAL_ORIGIN = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$", re.IGNORECASE)

# Kept for callers that still import the name; origin is never "*".
CORS_HEADERS = {
    "Access-Control-Allow-Methods": CORS_ALLOW_METHODS,
    "Access-Control-Allow-Headers": CORS_ALLOW_HEADERS,
}


def cors_headers_for(origin: str | None) -> dict[str, str]:
    headers = {
        "Access-Control-Allow-Methods": CORS_ALLOW_METHODS,
        "Access-Control-Allow-Headers": CORS_ALLOW_HEADERS,
    }
    if origin and _LOCAL_ORIGIN.match(origin):
        headers["Access-Control-Allow-Origin"] = origin
        headers["Vary"] = "Origin"
    return headers


SSE_HEADERS = {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def oai_error(
    status: int,
    message: str,
    error_type: str = "invalid_request_error",
    param: str | None = None,
    code: str | None = None,
) -> dict:
    return {"error": {"message": message, "type": error_type, "param": param, "code": code}}


def anthropic_error(status: int, message: str, error_type: str = "invalid_request_error") -> dict:
    return {"type": "error", "error": {"type": error_type, "message": message}}


def split_chunks(text: str, size: int = 32) -> list[str]:
    if size <= 0:
        return [text]
    chunks = re.findall(rf".{{1,{size}}}", text, re.DOTALL)
    return chunks if chunks else [text]


def num(v: Any) -> int | float | None:
    return v if isinstance(v, (int, float)) and math.isfinite(v) else None


def tokens_before(router: Any) -> dict[str, int]:
    t = router.cost_tracker.summary().total
    return {"in": t.tokens_in, "out": t.tokens_out}


def tokens_delta(router: Any, before: dict[str, int]) -> dict[str, int]:
    t = router.cost_tracker.summary().total
    prompt = max(0, t.tokens_in - before["in"])
    completion = max(0, t.tokens_out - before["out"])
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}


def actual_model(result: Any, router: Any) -> str:
    for ev in reversed(result.events):
        if ev.type == "delegation_sent":
            d = ev.data
            if isinstance(d, dict) and d.get("model"):
                return str(d["model"])
            break
    return router.local.model_id if router.local else "router"


def finish_reason(result: Any) -> str:
    """Why the turn ended, for the wire.

    `tool_calls` wins — that is what the harness acts on. Otherwise the model's
    own reason travels: `length` means the runtime hit the output cap, and
    calling a truncated answer a `stop` is the kind of quiet lie a harness only
    discovers much later.
    """
    if result.tool_calls:
        return "tool_calls"
    return result.finish_reason or "stop"


def result_error(result: Any) -> str | None:
    for ev in result.events:
        if ev.type == "error":
            d = ev.data
            if isinstance(d, dict):
                return str(d.get("error") or "routing failed")
    for ev in reversed(result.events):
        if ev.type == "delegation_result":
            d = ev.data
            if isinstance(d, dict) and d.get("success") is False:
                return str(d.get("error") or "upstream provider error")
    return None


def route_summary(result: Any, router: Any) -> dict[str, Any]:
    """The route a request actually took, derived from the router's own events.

    Every client — the dashboard, a harness, a curl — otherwise has to
    reconstruct this by correlating the global event stream with the request it
    just made, which is exactly the kind of guesswork that goes stale the moment
    two requests overlap. The events are the router's record of what happened, so
    summarizing them here cannot describe a route the router did not take.

    Keys:
      route    "worker" | "remote" | "fallback" | "error"
      provider / model  who answered (worker model, or remote provider/model)
      reason   why it fell back or errored, when it did
      privacy  {outcome, hits} from the gate; None when the gate never ran
      gated    whether the privacy gate is on this install
      cost     remote spend for this request (worker is always $0)
    """
    route = "worker"
    provider: str | None = None
    model: str | None = router.local.model_id if router.local else None
    reason: str | None = None
    privacy: dict[str, Any] | None = None
    cost = 0.0
    for ev in result.events:
        d = ev.data if isinstance(ev.data, dict) else {}
        if ev.type == "delegation_sent" and d.get("provider"):
            route = "remote"
            provider = str(d["provider"])
            model = str(d.get("model") or "")
        elif ev.type == "privacy_sanitized" and privacy is None:
            privacy = {
                "outcome": str(d.get("outcome") or "clean"),
                "hits": list(d.get("hits") or []),
                "generalised": dict(d.get("generalised") or {}),
            }
        elif ev.type == "delegation_result" and isinstance(d.get("cost"), (int, float)):
            cost += float(d["cost"])
        elif ev.type == "fallback" and route == "worker":
            route = "fallback"
            reason = str(d.get("reason") or "")
        elif ev.type == "error":
            route = "error"
            reason = str(d.get("error") or "")
    gated = bool(router.sanitizer is not None and not getattr(router.config, "legacy_delegation", False))
    return {
        "route": route,
        "provider": provider,
        "model": model,
        "reason": reason,
        "privacy": privacy,
        "gated": gated,
        "cost": cost,
    }


def json_dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
