"""The worker's working context for one harness-owned turn.

A harness sends everything it has: its own system prompt, the whole tool loop,
every tool result, and schemas written for a frontier model. A 4 K worker cannot
hold that, and every runtime drops what does not fit *silently* — the model then
answers from a context with a hole in it. The old router refused such a turn with
a 400, which is honest but useless to a harness that cannot shrink its own loop.

This module builds the turn the worker actually needs:

* **The current state is explicit.** Goal, current request, what has run, the
  last result, the working directory when the caller states one. A small model
  does not have to infer "where am I" from a 30-message transcript.
* **Caller context is preserved, bounded.** Harness instructions are the one
  place a project's rules live; they are kept as an excerpt with both ends
  (rules often sit at the top, constraints at the bottom) and labelled as
  context, not as the worker's identity.
* **History is compacted, not invented.** Large tool results are head/tailed
  with an explicit omission marker; old turns are dropped in groups so an
  assistant tool call never loses the results it produced. The current request
  is never truncated — if it alone does not fit, the turn is refused with the
  numbers, exactly as before.
* **The tool surface is sized.** Definitions are compacted, and only when even
  that does not fit is the surface narrowed by a stable lexical score. A forced
  tool is never dropped.

Everything here is pure: no I/O, no model calls, and safe on untrusted content.
It only decides what the local worker reads; nothing in this module can cross
the privacy boundary.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from outfall.contracts.decision_record import tool_results_look_failed
from outfall.contracts.tool_calls import serialize_tool_calls
from outfall.contracts.tool_surface import (
    compact_tool_definitions,
    forced_tool_name,
    select_tool_definitions,
    tool_definitions_chars,
    tools_for_choice,
)
from outfall.core.policy import estimate_tokens

ChatMessage = dict[str, Any]

#: A tool result keeps this much of its head and tail before it is compacted.
#: Enough for a file excerpt or a test summary; the middle is what a small
#: worker cannot afford and rarely acts on directly.
TOOL_RESULT_HEAD_CHARS = 1600
TOOL_RESULT_TAIL_CHARS = 400
#: The same result when the turn is already under pressure.
HARD_TOOL_RESULT_HEAD_CHARS = 400
HARD_TOOL_RESULT_TAIL_CHARS = 80
#: How much of the budget caller instructions may take before they are cut.
INSTRUCTION_SHARE = 0.18
#: How much of the budget the tool surface may take before it is narrowed.
TOOL_SHARE = 0.55
#: The state block itself is small, but not free; the fit check reserves room
#: for the omission note that is appended when history is dropped.
OMISSION_NOTE_RESERVE_CHARS = 96
#: The current request is never truncated. The original goal may be, once later
#: turns make it history rather than the live request.
GOAL_TEXT_CHARS = 320
CURRENT_TEXT_CHARS = 400
_WORKDIR_RE = re.compile(
    r"(?i)\b(?:working directory|workspace(?: root)?|cwd|project root)\s*[:=]\s*"
    r"([^\s\n,;`'\"]+)"
)


@dataclass(frozen=True)
class ContextPlan:
    """What the worker will be sent for this turn."""

    messages: list[ChatMessage]
    tools: list[dict[str, Any]]
    estimated_tokens: int
    budget_tokens: int
    context_max: int
    dropped_messages: int = 0
    compacted_results: int = 0
    compacted_tools: bool = False
    pruned_tools: list[str] = field(default_factory=list)
    instructions_chars: int = 0
    instructions_total_chars: int = 0
    omitted_chars: int = 0

    @property
    def fits(self) -> bool:
        return self.estimated_tokens <= self.budget_tokens

    @property
    def changed(self) -> bool:
        return bool(
            self.dropped_messages
            or self.compacted_results
            or self.compacted_tools
            or self.pruned_tools
            or self.instructions_chars < self.instructions_total_chars
            or self.omitted_chars
        )

    def summary(self) -> dict[str, Any]:
        """The shape `/api/status`, events and the response's `outfall` carry."""
        return {
            "budgetTokens": self.budget_tokens,
            "estimatedTokens": self.estimated_tokens,
            "contextMax": self.context_max,
            "fits": self.fits,
            "droppedMessages": self.dropped_messages,
            "compactedResults": self.compacted_results,
            "compactedTools": self.compacted_tools,
            "tools": len(self.tools),
            "prunedTools": list(self.pruned_tools),
            "instructionsChars": self.instructions_chars,
            "instructionsTotalChars": self.instructions_total_chars,
            "omittedChars": self.omitted_chars,
        }


def _text_of(message: ChatMessage) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return "" if content is None else str(content)


def _one_line(text: str, limit: int) -> str:
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 1].rstrip() + "…"


def _compact_text(text: str, head: int, tail: int, what: str) -> tuple[str, int]:
    """Head/tail a long message, returning the omission count as well."""
    if head <= 0 and tail <= 0:
        return text, 0
    if len(text) <= head + tail + 80:
        return text, 0
    omitted = len(text) - head - tail
    marker = f"\n…[Outfall compacted this {what}: {omitted} chars omitted]…\n"
    return text[:head] + marker + text[-tail:], omitted


def _estimate(messages: list[ChatMessage], tools: list[dict[str, Any]]) -> int:
    chars = tool_definitions_chars(tools)
    for message in messages:
        chars += len(_text_of(message))
        chars += len(serialize_tool_calls(message.get("tool_calls")))
    return estimate_tokens(chars)


def _calls(messages: list[ChatMessage]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for message in messages:
        raw = message.get("tool_calls")
        if isinstance(raw, list):
            out.extend(call for call in raw if isinstance(call, dict))
    return out


def _last_call(messages: list[ChatMessage]) -> tuple[str, str] | None:
    calls = _calls(messages)
    if not calls:
        return None
    fn = calls[-1].get("function")
    fn = fn if isinstance(fn, dict) else {}
    name = fn.get("name")
    arguments = fn.get("arguments")
    if not isinstance(name, str) or not name:
        return None
    return name, arguments if isinstance(arguments, str) else json.dumps(arguments or {})


def _last_tool_result(messages: list[ChatMessage]) -> str:
    for message in reversed(messages):
        if message.get("role") == "tool":
            return _text_of(message)
    return ""


def _last_call_with_result(
    messages: list[ChatMessage],
) -> tuple[tuple[str, str] | None, str]:
    """The latest call and the result that belongs to it, if any.

    A result from an *earlier* call is not evidence about the latest one. This
    keeps the state block from saying `read_file → ok` when the last call is a
    new `bash` that has not run yet.
    """
    last_call_at = -1
    for index, message in enumerate(messages):
        if message.get("role") == "assistant" and message.get("tool_calls"):
            last_call_at = index
    last_result_at = -1
    for index, message in enumerate(messages):
        if message.get("role") == "tool":
            last_result_at = index
    call = _last_call(messages)
    if last_result_at > last_call_at:
        return call, _text_of(messages[last_result_at])
    return call, ""


def _working_directory(instructions: str) -> str:
    match = _WORKDIR_RE.search(instructions)
    if not match:
        return ""
    path = match.group(1).rstrip(".,;)]}")
    if not path or path.startswith("<") or path in ("/", "."):
        return ""
    return path


def _excerpt(text: str, limit: int) -> str:
    if limit <= 0 or not text:
        return ""
    if len(text) <= limit:
        return text
    head = int(limit * 0.65)
    tail = max(0, limit - head)
    return text[:head] + "\n…[caller instructions excerpted to fit the worker]…\n" + text[-tail:]


def _state_block(
    *,
    conversation: list[ChatMessage],
    instructions: str,
    instructions_shown: str,
    working_directory: str,
    tool_choice: Any,
    parallel_tool_calls: bool | None,
) -> str:
    user_texts = [
        _text_of(message)
        for message in conversation
        if message.get("role") == "user" and _text_of(message).strip()
    ]
    goal = _one_line(user_texts[0], GOAL_TEXT_CHARS) if user_texts else ""
    current = _one_line(user_texts[-1], CURRENT_TEXT_CHARS) if user_texts else ""
    calls = _calls(conversation)
    last, result = _last_call_with_result(conversation)
    lines = ["", "## Current state", ""]
    if goal:
        lines.append(f"Goal: {goal}")
    if current and current != goal:
        lines.append(f"Current request: {current}")
    if calls:
        name, arguments = last if last else ("unknown", "{}")
        call_text = f"{name}({_one_line(arguments, 120)})"
        if result:
            failed = tool_results_look_failed(
                [{"role": "assistant", "tool_calls": calls[-1:]}, {"role": "tool", "content": result}]
            )
            outcome = "failed" if failed else "ok"
            lines.append(
                f"Progress: {len(calls)} tool call(s). Last: {call_text} → "
                f"{outcome}: {_one_line(result, 160)}"
            )
            if failed:
                lines.append(
                    "Guidance: the last call failed. Do not repeat it unchanged — "
                    "change the arguments or use a different tool."
                )
        else:
            lines.append(f"Progress: {len(calls)} tool call(s). Last: {call_text} → no result yet")
    else:
        lines.append("Progress: starting this task; no tool has run yet")
    if working_directory:
        lines.append(f"Working directory: {working_directory}")
    if tool_choice == "none":
        lines.append("This turn: the caller forbids a tool call; answer directly.")
    elif forced_tool_name(tool_choice):
        lines.append(f"This turn: the caller requires a call to `{forced_tool_name(tool_choice)}`.")
    elif tool_choice == "required":
        lines.append("This turn: the caller requires a tool call.")
    if parallel_tool_calls is False:
        lines.append("Make at most one tool call this turn.")
    if instructions_shown:
        lines.extend(
            [
                "",
                f"Caller instructions (excerpt: {len(instructions_shown)} of "
                f"{len(instructions)} chars). This is context, not your identity:",
                "",
                instructions_shown,
            ]
        )
    return "\n".join(lines)


def _groups(conversation: list[ChatMessage]) -> list[list[ChatMessage]]:
    """Messages grouped so an assistant call and its results never split."""
    groups: list[list[ChatMessage]] = []
    for message in conversation:
        if message.get("role") == "assistant" and message.get("tool_calls"):
            groups.append([message])
        elif (
            message.get("role") == "tool"
            and groups
            and groups[-1][0].get("role") == "assistant"
            and groups[-1][0].get("tool_calls")
        ):
            groups[-1].append(message)
        else:
            groups.append([message])
    return groups


def _truncate_message(message: ChatMessage, limit: int, what: str) -> tuple[ChatMessage, int]:
    text = _text_of(message)
    compacted, omitted = _compact_text(text, limit * 2 // 3, limit // 3, what)
    if not omitted:
        return message, 0
    updated = dict(message)
    updated["content"] = compacted
    return updated, omitted


def build_worker_context(
    messages: list[ChatMessage],
    tools: list[dict[str, Any]] | None,
    *,
    base_prompt: str,
    context_max: int,
    output_reserve: int,
    tool_choice: Any = None,
    parallel_tool_calls: bool | None = None,
    extra_system: str | None = None,
) -> ContextPlan:
    """Build the bounded turn the worker reads.

    `messages` may include harness system messages; they are removed from the
    conversation and folded into the bounded caller-context excerpt. The
    returned messages always begin with one system message, followed by the
    conversation that survived.
    """
    context_max = max(64, int(context_max))
    output_reserve = max(1, int(output_reserve))
    budget_tokens = max(32, context_max - output_reserve)
    budget_chars = budget_tokens * 4
    fit_chars = max(200, budget_chars - OMISSION_NOTE_RESERVE_CHARS)

    systems = [
        _text_of(message)
        for message in messages
        if message.get("role") in ("system", "developer") and _text_of(message).strip()
    ]
    instructions = "\n\n".join(systems).strip()
    conversation = [
        dict(message)
        for message in messages
        if message.get("role") not in ("system", "developer")
    ]

    instruction_limit = min(
        len(instructions),
        max(200, int(fit_chars * INSTRUCTION_SHARE)),
        max(0, fit_chars // 3),
    )
    instructions_shown = _excerpt(instructions, instruction_limit)
    working_directory = _working_directory(instructions)
    state = _state_block(
        conversation=conversation,
        instructions=instructions,
        instructions_shown=instructions_shown,
        working_directory=working_directory,
        tool_choice=tool_choice,
        parallel_tool_calls=parallel_tool_calls,
    )
    system_content = base_prompt
    if state.strip():
        system_content += "\n" + state
    if extra_system:
        system_content += "\n\n" + extra_system.strip()

    surface = tools_for_choice(tools, tool_choice)
    raw_surface_chars = tool_definitions_chars(tools)
    compacted_all = compact_tool_definitions(tools)
    compacted_tools = bool(tools) and tool_definitions_chars(compacted_all) != raw_surface_chars
    pruned: list[str] = []
    tool_chars = tool_definitions_chars(surface)
    if surface and tool_chars > int(fit_chars * TOOL_SHARE):
        last_user = next(
            (
                _text_of(message)
                for message in reversed(conversation)
                if message.get("role") == "user" and _text_of(message).strip()
            ),
            "",
        )
        query = "\n".join(
            part
            for part in (last_user, _last_tool_result(conversation)[:1000])
            if part
        )
        used = [
            str((call.get("function") or {}).get("name") or "")
            for call in _calls(conversation)
            if isinstance(call.get("function"), dict)
        ]
        surface, pruned = select_tool_definitions(
            surface,
            query=query,
            max_chars=max(400, int(fit_chars * TOOL_SHARE)),
            forced=forced_tool_name(tool_choice),
            used=used,
        )
        compacted_tools = compacted_tools or bool(pruned)

    candidate = [{"role": "system", "content": system_content}, *conversation]
    dropped = 0
    compacted_results = 0
    omitted_chars = 0

    def chars_now() -> int:
        return tool_definitions_chars(surface) + sum(
            len(_text_of(message)) + len(serialize_tool_calls(message.get("tool_calls")))
            for message in candidate
        )

    # Drop stale turns before shortening the live tool result. The file or test
    # output the worker just received is usually the thing it must act on; an
    # old conversational turn is the cheaper thing to lose.
    if chars_now() > fit_chars:
        body = candidate[1:]
        groups = _groups(body)
        user_groups = [
            index for index, group in enumerate(groups) if group[0].get("role") == "user"
        ]
        first_user_group = user_groups[0] if user_groups else None
        last_user_group = user_groups[-1] if user_groups else None
        protected = {
            index for index in (first_user_group, last_user_group) if index is not None
        }
        if last_user_group is not None:
            protected.update(range(last_user_group + 1, len(groups)))
        elif groups:
            protected.add(len(groups) - 1)
        # The latest call/result is the live step, even when a user message
        # follows it (a harness may send the next instruction after the tool
        # output). Dropping it would leave `now fix it` with nothing to fix.
        last_tool_group = next(
            (
                index
                for index in range(len(groups) - 1, -1, -1)
                if any(
                    message.get("role") == "tool"
                    or (message.get("role") == "assistant" and message.get("tool_calls"))
                    for message in groups[index]
                )
            ),
            None,
        )
        if last_tool_group is not None:
            protected.update(range(last_tool_group, len(groups)))
        kept: list[list[ChatMessage]] = []
        for index, group in enumerate(groups):
            if index not in protected and chars_now() > fit_chars:
                dropped += len(group)
                continue
            kept.append(group)
        candidate = [candidate[0], *[message for group in kept for message in group]]

    if chars_now() > fit_chars:
        updated: list[ChatMessage] = []
        for message in candidate:
            if message.get("role") == "tool":
                compacted, omitted = _compact_text(
                    _text_of(message),
                    TOOL_RESULT_HEAD_CHARS,
                    TOOL_RESULT_TAIL_CHARS,
                    "tool result",
                )
                if omitted:
                    message = {**message, "content": compacted}
                    compacted_results += 1
                    omitted_chars += omitted
            updated.append(message)
        candidate = updated

    # The original goal is history when a later request exists; shorten it
    # before giving up. The live request is never touched.
    if chars_now() > fit_chars:
        user_groups = [
            index
            for index, group in enumerate(_groups(candidate[1:]))
            if group[0].get("role") == "user"
        ]
        if len(user_groups) > 1:
            target = user_groups[0] + 1
            limit = max(300, fit_chars // 8)
            updated_message, omitted = _truncate_message(candidate[target], limit, "earlier goal")
            if omitted:
                candidate[target] = updated_message
                omitted_chars += omitted
                compacted_results += 1

    if chars_now() > fit_chars:
        updated = []
        for message in candidate:
            if message.get("role") == "tool":
                compacted, omitted = _compact_text(
                    _text_of(message),
                    HARD_TOOL_RESULT_HEAD_CHARS,
                    HARD_TOOL_RESULT_TAIL_CHARS,
                    "tool result",
                )
                if omitted:
                    message = {**message, "content": compacted}
                    compacted_results += 1
                    omitted_chars += omitted
            updated.append(message)
        candidate = updated

    if chars_now() > fit_chars:
        shortened: list[ChatMessage] = []
        last_user_at = max(
            (i for i, message in enumerate(candidate) if message.get("role") == "user"),
            default=-1,
        )
        for index, message in enumerate(candidate):
            if index == 0 or index >= last_user_at:
                shortened.append(message)
                continue
            compacted_message, omitted = _truncate_message(message, 800, "earlier message")
            if omitted:
                compacted_results += 1
                omitted_chars += omitted
            shortened.append(compacted_message)
        candidate = shortened

    if dropped:
        note = (
            f"\nContext: {dropped} earlier message(s) omitted to fit the worker's "
            f"{budget_tokens}-token window."
        )
        first = candidate[0]
        candidate[0] = {**first, "content": _text_of(first) + note}

    estimated = _estimate(candidate, surface)
    return ContextPlan(
        messages=candidate,
        tools=surface,
        estimated_tokens=estimated,
        budget_tokens=budget_tokens,
        context_max=context_max,
        dropped_messages=dropped,
        compacted_results=compacted_results,
        compacted_tools=compacted_tools,
        pruned_tools=pruned,
        instructions_chars=len(instructions_shown),
        instructions_total_chars=len(instructions),
        omitted_chars=omitted_chars,
    )


__all__ = [
    "GOAL_TEXT_CHARS",
    "HARD_TOOL_RESULT_HEAD_CHARS",
    "HARD_TOOL_RESULT_TAIL_CHARS",
    "INSTRUCTION_SHARE",
    "OMISSION_NOTE_RESERVE_CHARS",
    "TOOL_RESULT_HEAD_CHARS",
    "TOOL_RESULT_TAIL_CHARS",
    "TOOL_SHARE",
    "ContextPlan",
    "build_worker_context",
]
