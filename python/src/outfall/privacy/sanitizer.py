"""The privacy gate between the local worker and any remote AI.

Nothing leaves the perimeter without passing through here, in two deterministic
stages:

1. **Generalise** (`generalise.py`) — remove what identifies the *machine*: file
   paths, hostnames, repository and organisation names, internal addresses, ticket
   ids. None of that is a secret, so the credential detector never sees it, and
   it is the part that actually profiles the user.
2. **Redact** (`detector.py`) — replace credential-shaped values (keys, tokens,
   emails, card numbers) with labelled placeholders, then rescan and block
   anything critical that survives.

No model is involved at either stage. An LLM handed already-redacted text can
only paraphrase what is left, so it cannot improve on this — while costing a
generation on the critical path of every delegation and opening a
prompt-injection surface where untrusted content is fed to a model whose output
gets forwarded.

The worker prompt asks for a generalised task and a fine-tuned worker produces
one. This floor exists because an untrained worker will not: it restates the
user's context in its DELEGATE line, and that must not be what decides whether
the machine leaks.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from outfall.contracts import PrivacyConfig
from outfall.contracts.tool_calls import serialize_tool_calls
from outfall.providers.local.base import ILocalProvider

from .audit import AuditLogger
from .detector import DetectOptions, detect_critical_info, redact_text
from .generalise import generalise, machine_identifiers, needs_generalisation
from .types import AuditEntry, DetectorHit, SanitizeOutcome, SanitizeRequest, SanitizeResult

if TYPE_CHECKING:
    from .vault import PlaceholderVault

# A wire message: role/content plus, in agentic turns, `tool_calls` and
# `tool_call_id`. Only the shapes below are understood; everything else rides
# through untouched.
Message = dict[str, Any]


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _message_texts(m: Message) -> list[str]:
    """Every byte of this message the gate must look at.

    Tool-call arguments are outbound content too: a path or an email inside
    them profiles the machine exactly like one in prose, and a harness's tool
    result is untrusted input that can carry anything.
    """
    texts: list[str] = []
    content = m.get("content")
    if isinstance(content, str) and content:
        texts.append(content)
    calls_text = serialize_tool_calls(m.get("tool_calls"))
    if calls_text:
        texts.append(calls_text)
    return texts


def _chars(messages: list[Message], tools: list[dict[str, Any]] | None = None) -> int:
    return sum(len(text) for m in messages for text in _message_texts(m)) + sum(
        len(text) for text in _tool_texts(tools)
    )


# Tool definitions are outbound content too. Harness schemas routinely carry a
# repo path in a description, an enum of internal hostnames, or a default URL —
# none of it is scanned if only `content` is. Names and JSON-schema keywords are
# NOT touched: the model must call the tool by the name the harness offered.
_TOOL_TEXT_KEYS = {"description", "title"}
_TOOL_VALUE_KEYS = {"enum", "default"}


def _transform_tool_node(value: Any, fn: Callable[[str], str]) -> Any:
    """Sanitize the textual values of one tool definition, never its names.

    `description` / `title` are prose. `enum` and `default` values are data the
    model may echo, so a path or host there profiles the machine exactly like
    prose does. Dict keys — tool name, parameter names, schema keywords — are
    copied verbatim.
    """
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if key in _TOOL_TEXT_KEYS and isinstance(item, str):
                out[key] = fn(item)
            elif key in _TOOL_VALUE_KEYS and isinstance(item, (str, list, dict)):
                out[key] = _transform_leaves(item, fn)
            else:
                out[key] = _transform_tool_node(item, fn)
        return out
    if isinstance(value, list):
        return [_transform_tool_node(item, fn) for item in value]
    return value


def _transform_tools(tools: list[dict[str, Any]] | None, fn: Callable[[str], str]) -> list[dict[str, Any]] | None:
    if not tools:
        return tools
    return [_transform_tool_node(tool, fn) for tool in tools]


def _tool_texts(tools: list[dict[str, Any]] | None) -> list[str]:
    """Every string in a tool definition the gate should look at."""
    if not tools:
        return []
    out: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in _TOOL_TEXT_KEYS and isinstance(item, str):
                    out.append(item)
                elif key in _TOOL_VALUE_KEYS:
                    collect(item)
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    def collect(value: Any) -> None:
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, dict):
            for item in value.values():
                collect(item)

    for tool in tools:
        walk(tool)
    return out


def _transform_leaves(value: Any, fn: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, list):
        return [_transform_leaves(v, fn) for v in value]
    if isinstance(value, dict):
        return {k: _transform_leaves(v, fn) for k, v in value.items()}
    return value


def _transform_arguments(value: Any, fn: Callable[[str], str]) -> Any:
    """Sanitize tool-call arguments without breaking their JSON shape.

    On the OpenAI wire `arguments` is a JSON *string*; sanitizing that blob
    directly could corrupt it if a replacement introduced a quote. Parse it,
    sanitize every string leaf, re-serialize. Text that is not JSON is
    sanitized verbatim — the harness will reject it anyway.
    """
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (json.JSONDecodeError, TypeError):
            return fn(value)
        return json.dumps(_transform_leaves(parsed, fn), ensure_ascii=False)
    return _transform_leaves(value, fn)


def _transform_message(m: Message, fn: Callable[[str], str]) -> Message:
    """Apply `fn` to a message's text — content and tool-call arguments — while
    keeping every other field (role, id, tool_call_id, …) intact.

    Dropping the non-content fields was fine while messages were plain prose;
    for an agentic turn it would silently break the harness's protocol history.
    """
    out = dict(m)
    content = out.get("content")
    if isinstance(content, str) and content:
        out["content"] = fn(content)
    calls = out.get("tool_calls")
    if isinstance(calls, list) and calls:
        new_calls: list[Any] = []
        for c in calls:
            if isinstance(c, dict) and isinstance(c.get("function"), dict):
                c2 = dict(c)
                f2 = dict(c["function"])
                f2["arguments"] = _transform_arguments(f2.get("arguments"), fn)
                c2["function"] = f2
                new_calls.append(c2)
            else:
                new_calls.append(c)
        out["tool_calls"] = new_calls
    return out


def _make_audit(
    req: SanitizeRequest,
    outcome: str,
    hits: list[DetectorHit],
    messages_in: list[Message],
    messages_out: list[Message],
    tools_in: list[dict[str, Any]] | None = None,
    tools_out: list[dict[str, Any]] | None = None,
) -> AuditEntry:
    return AuditEntry(
        timestamp=_utc_now(),
        task_id=req.task_id,
        target_provider=req.target_provider,
        target_model=req.target_model,
        outcome=outcome,  # type: ignore[arg-type]
        hits=hits,
        messages_in=len(messages_in),
        messages_out=len(messages_out),
        chars_in=_chars(messages_in, tools_in),
        chars_out=_chars(messages_out, tools_out),
        definitions=len(tools_in or []),
    )


class PrivacySanitizer:
    def __init__(
        self,
        config: PrivacyConfig,
        worker: ILocalProvider | None = None,
        audit: AuditLogger | None = None,
    ) -> None:
        """`worker` is accepted for call-site compatibility and ignored.

        Redaction no longer runs a model in the loop, so the gate has no use for
        a local provider. Kept as a positional no-op rather than removed so
        existing callers (`Outfall._rebuild_privacy`, tests) do not change.
        """
        self._config = config
        self._identifiers = machine_identifiers(config.deny_list)
        self._audit = audit or AuditLogger(
            config.audit_log_path, raw_matches=bool(config.audit_raw_matches)
        )

    @property
    def config(self) -> PrivacyConfig:
        return self._config

    @property
    def audit(self) -> AuditLogger:
        return self._audit

    def reconfigure(self, config: PrivacyConfig, worker: ILocalProvider | None = None) -> None:
        """`worker` is accepted for compatibility and ignored — see `__init__`."""
        self._config = config
        self._identifiers = machine_identifiers(config.deny_list)
        self._audit.set_raw_matches(bool(config.audit_raw_matches))

    @property
    def _block_on_critical(self) -> bool:
        return self._config.block_on_critical is not False

    def _scan(self, messages: list[Message], tools: list[dict[str, Any]] | None = None) -> list[DetectorHit]:
        all_hits: list[DetectorHit] = []
        texts = [text for m in messages for text in _message_texts(m)]
        texts.extend(_tool_texts(tools))
        for text in texts:
            all_hits.extend(detect_critical_info(text, DetectOptions(custom=self._config.patterns)))
        return all_hits

    async def sanitize(
        self,
        messages: list[Message],
        req: SanitizeRequest,
        vault: PlaceholderVault | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> SanitizeResult:
        """Generalise machine context, redact credentials, block what survives.

        Two different jobs, in this order:

        1. **Generalise.** Remove what identifies the machine and its owner —
           paths, hostnames, repo and org names, internal addresses, ticket ids.
           These are not secrets, so the credential detector never flagged them,
           and they are what actually profiles the user. Deterministic, by rule.

           This is the **floor**. The worker prompt asks for a generalised task,
           and a fine-tuned worker produces one — but an untrained 3B worker will
           restate the user's context in its DELEGATE line, and that must not be
           the thing that decides whether the machine leaks.

        2. **Redact.** Replace credential-shaped values (keys, tokens, emails)
           with labelled placeholders, then rescan.

        Neither step involves a model, so untrusted content cannot influence the
        verdict, and a model that "refuses to sanitise" changes nothing.
        """
        chars_in = _chars(messages, tools)
        tool_defs = tools or None

        # --- 1. generalise machine context -------------------------------
        removed: dict[str, int] = {}

        def _generalise(text: str) -> str:
            if not needs_generalisation(text, self._identifiers):
                return text
            res = generalise(text, vault, identifiers=self._identifiers)
            for kind, n in res.removed.items():
                removed[kind] = removed.get(kind, 0) + n
            return res.text

        out: list[Message] = [_transform_message(m, _generalise) for m in messages]
        out_tools = _transform_tools(tool_defs, _generalise)

        # --- 2. detect + redact credentials ------------------------------
        all_hits = self._scan(out, out_tools)

        if not all_hits:
            outcome: SanitizeOutcome = "generalised" if removed else "pass"
            audit = _make_audit(req, outcome, [], messages, out, tool_defs, out_tools)
            await self._audit.record(audit, strict=True)
            return SanitizeResult(
                messages=out,
                outcome=outcome,
                hits=[],
                audit=audit,
                generalised=removed,
                tools=out_tools,
            )

        def _redact(text: str) -> str:
            return redact_text(text, all_hits)

        out = [_transform_message(m, _redact) for m in out]
        out_tools = _transform_tools(out_tools, _redact)

        # Rescan what actually survived redaction. A hit here means the detector
        # found something the first pass did not fully cover, so redact again and
        # re-verify rather than assuming the first pass was complete.
        remaining = self._scan(out, out_tools)
        if remaining:

            def _redact_remaining(text: str) -> str:
                return redact_text(text, remaining)

            out = [_transform_message(m, _redact_remaining) for m in out]
            out_tools = _transform_tools(out_tools, _redact_remaining)

        still_critical = self._scan(out, out_tools)
        if any(h.severity == "critical" for h in still_critical) and self._block_on_critical:
            return await self._block(messages, remaining or all_hits, req, chars_in, len(tool_defs or []))

        audit = _make_audit(req, "redacted", all_hits, messages, out, tool_defs, out_tools)
        await self._audit.record(audit)
        return SanitizeResult(
            messages=out,
            outcome="redacted",
            hits=all_hits,
            audit=audit,
            generalised=removed,
            tools=out_tools,
        )

    async def _block(
        self,
        messages: list[Message],
        hits: list[DetectorHit],
        req: SanitizeRequest,
        chars_in: int,
        definitions: int = 0,
    ) -> SanitizeResult:
        audit = AuditEntry(
            timestamp=_utc_now(),
            task_id=req.task_id,
            target_provider=req.target_provider,
            target_model=req.target_model,
            outcome="blocked",
            hits=hits,
            messages_in=len(messages),
            messages_out=0,
            chars_in=chars_in,
            chars_out=0,
            definitions=definitions,
        )
        await self._audit.record(audit)
        return SanitizeResult(messages=[], outcome="blocked", hits=hits, audit=audit)


__all__ = ["PrivacySanitizer"]
