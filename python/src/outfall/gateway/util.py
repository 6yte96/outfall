"""Port of `src/server/util.ts` — response helpers for the gateway."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import re
from collections.abc import AsyncIterator
from typing import Any

MAX_BODY_BYTES = 5_000_000

CORS_ALLOW_METHODS = "GET, POST, OPTIONS"
CORS_ALLOW_HEADERS = (
    "Content-Type, Authorization, x-api-key, anthropic-version, anthropic-dangerous-direct-browser-access"
)
_LOCAL_ORIGIN = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?$", re.IGNORECASE)


def is_local_origin(origin: str) -> bool:
    """True for a loopback browser origin. Harnesses and the CLI send none."""
    return bool(_LOCAL_ORIGIN.match(origin))


def origin_hostname(origin: str) -> str | None:
    """The hostname of an Origin header, or None when it is not a URL origin."""
    from urllib.parse import urlsplit

    try:
        parsed = urlsplit(origin)
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return parsed.hostname.lower()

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


#: The one refusal message for a private request that named the teacher path.
#: Shared so the three wire surfaces cannot drift on the wording.
PRIVATE_ASK_MESSAGE = "private mode forbids the teacher path"


def private_ask_refusal(private: bool, target: dict[str, Any]) -> str | None:
    """The 400 message when a private request asked for `guide`, else None.

    Each surface checks this after resolving the target and parsing the private
    marker, and before its non-stream branch or SSE generator: a refusal must
    be a JSON 400, never a 200 stream carrying an error frame.
    """
    if private and target.get("mode") == "ask":
        return PRIVATE_ASK_MESSAGE
    return None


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
    # A tool turn is answered by the local worker even when a hidden plan
    # crossed; the harness should not see the planner as the tool-call author.
    if getattr(result, "tool_calls", None):
        return router.local.model_id if router.local else "router"
    for ev in reversed(result.events):
        # A guide answer comes from the teacher, not the worker; naming the
        # worker there would be a quiet lie in the response's `model`.
        if ev.type in ("delegation_sent", "ask_sent"):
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
      rehydratedToolArgs / withheldToolArgs  which tool-call arguments the
               vault restored, or left as placeholders, for this request
    """
    route = "worker"
    provider: str | None = None
    model: str | None = router.local.model_id if router.local else None
    reason: str | None = None
    privacy: dict[str, Any] | None = None
    cost = 0.0
    # A guide crossing writes a prepared record and calls the teacher, but the
    # final ChatResult is assembled by `_user_ask`, which does not carry
    # `crossed`. The events are the record, so the summary reads them.
    crossed = False
    rehydrated: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    context: dict[str, Any] | None = None
    for ev in result.events:
        d = ev.data if isinstance(ev.data, dict) else {}
        if ev.type == "delegation_sent" and d.get("provider"):
            route = "remote"
            provider = str(d["provider"])
            model = str(d.get("model") or "")
        elif ev.type == "ask_sent" and d.get("provider"):
            # The consult path: a procedure came back from the frontier. It is
            # its own route so a guide turn never reads as a worker answer.
            route = "guide"
            provider = str(d["provider"])
            model = str(d.get("model") or "")
        elif ev.type == "context_compacted":
            # Counts and the budget only; the conversation itself never rides
            # in an event. A harness can see that its turn was compacted and
            # how much room the worker had.
            context = dict(d)
        elif ev.type == "privacy_sanitized" and privacy is None:
            privacy = {
                "outcome": str(d.get("outcome") or "clean"),
                "hits": list(d.get("hits") or []),
                "generalised": dict(d.get("generalised") or {}),
            }
        elif ev.type == "tool_args_rehydrated":
            rehydrated.extend(x for x in d.get("rehydrated") or [] if isinstance(x, dict))
            withheld.extend(x for x in d.get("withheld") or [] if isinstance(x, dict))
        elif ev.type == "delegation_result" and isinstance(d.get("cost"), (int, float)):
            cost += float(d["cost"])
        elif ev.type == "crossing_recorded":
            crossed = True
            provider = provider or (str(d["provider"]) if d.get("provider") else None)
            model = model or (str(d.get("model")) if d.get("model") else None)
        elif ev.type == "fallback" and route == "worker":
            route = "fallback"
            reason = str(d.get("reason") or "")
        elif ev.type == "error":
            route = "error"
            reason = str(d.get("error") or "")
    # A tool call is a tool turn even when a hidden plan crossed first. The
    # crossing is still reported below; the route names what answered the
    # harness, not what helped the worker.
    if getattr(result, "tool_calls", None):
        route = "tool"
        model = router.local.model_id if router.local else model
    gated = bool(router.sanitizer is not None and not getattr(router.config, "legacy_delegation", False))
    summary: dict[str, Any] = {
        "route": route,
        "provider": provider,
        "model": model,
        "reason": reason,
        "privacy": privacy,
        "gated": gated,
        "cost": cost,
        # The permission decision, not just the route. `crossed` is true only
        # when a prepared ledger record was written and the provider was called;
        # `handover` is that record's numbers, so a client can see how thin the
        # slice was and what a full send would have cost without reading the log.
        "taskId": result.task_id,
        "private": bool(result.private),
        "crossed": bool(result.crossed or crossed),
    }
    if getattr(result, "plan_delegated", False):
        summary["planDelegated"] = True
    crossing = result.crossing
    if isinstance(crossing, dict):
        summary["handover"] = {
            key: crossing.get(key)
            for key in (
                "attempt",
                "keptFraction",
                "taskChars",
                "crossedChars",
                "tokensCrossed",
                "tokensFull",
                "costCrossed",
                "costFull",
            )
            if crossing.get(key) is not None
        }
    if context is not None:
        summary["context"] = context
    if rehydrated:
        summary["rehydratedToolArgs"] = rehydrated
    if withheld:
        summary["withheldToolArgs"] = withheld
    return summary


def json_dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


# A live SSE connection accumulates frames for as long as its reader is slow.
# The replay history is capped (`EVENT_HISTORY_MAX`); this is the per-connection
# bound. A chat stream cancels when it is hit; `/api/events` reports a gap and
# the client resumes from its last event id.
SSE_QUEUE_MAX = 1000


def enqueue_bounded(queue: asyncio.Queue[str], item: str) -> bool:
    """Non-blocking put that reports overflow instead of growing without bound."""
    try:
        queue.put_nowait(item)
        return True
    except asyncio.QueueFull:
        return False


async def pump_until_done(queue: asyncio.Queue[str], task: asyncio.Task[Any]) -> AsyncIterator[str]:
    """Yield queued frames while `task` produces them, then stop.

    Both chat endpoints used to carry their own copy of this loop. It is subtle
    enough to be worth one implementation: a bare `queue.get()` starves the
    task, and polling the task starves the queue. Waiting on both at once and
    cancelling the losing getter keeps the generator leak-free.

    Frames queued after the task finishes are *not* drained here — the callers
    flush the tail themselves so they can order it against their final frame.
    """
    while not task.done():
        getter = asyncio.create_task(queue.get())
        done, _ = await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
        if getter in done:
            yield getter.result()
            while not queue.empty():
                yield queue.get_nowait()
        else:
            getter.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await getter
