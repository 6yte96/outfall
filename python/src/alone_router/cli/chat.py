"""Port of `src/cli/chat.ts` — one-shot and interactive chat."""

from __future__ import annotations

import asyncio
import sys
from collections.abc import AsyncIterator, Callable
from typing import Any

from alone_router.core.router import AloneRouter, ChatMessagesOptions, ChatOptions


def describe(ev: Any) -> str | None:
    t = ev.type
    d = ev.data if isinstance(ev.data, dict) else {}
    if t == "tool_call":
        return f"[tool] {d.get('name')}"
    if t == "tool_result":
        return f"[tool] {d.get('name')} done"
    if t == "delegation_sent":
        return f"[delegate] {d.get('reason') or d.get('provider') or 'sent'}"
    if t == "privacy_sanitized":
        hits = d.get("hits") or []
        labels = ", ".join(str(h.get("label")) for h in hits if isinstance(h, dict)) if hits else ""
        return f"[privacy] {d.get('outcome')}{' (' + labels + ')' if labels else ''}"
    if t == "delegation_result":
        return f"[remote] {d.get('summary') or 'done'}"
    if t == "ask_sent":
        return f"[ask] {d.get('goal')} -> {d.get('provider')}/{d.get('model')}"
    if t == "ask_result":
        if d.get("cache"):
            return "[ask] served from session cache"
        where = f"{d.get('provider')}/{d.get('model')}" if d.get("provider") else "knowledge"
        return f"[teacher] {where}: {d.get('goal')}"
    if t == "ask_rejected":
        return f"[ask] rejected: {d.get('reason')}"
    if t == "knowledge_hit":
        return f"[knowledge] {d.get('signature')} (uses {d.get('uses')})"
    if t == "error":
        return f"[error] {d.get('error')}"
    return None


def _on_event(cb: Callable[[str], None]) -> Callable[[Any], None]:
    def handler(ev: Any) -> None:
        line = describe(ev)
        if line:
            cb(line)

    return handler


def _ask_args(message: str) -> tuple[str, bool] | None:
    """Parse `?ask …` / `?ask force …` syntax. Returns (body, force) or None."""
    if not message.startswith("?ask"):
        return None
    body = message[len("?ask") :].strip()
    force = False
    if body.startswith("force "):
        force = True
        body = body[len("force ") :].strip()
    return (body, force) if body else None


async def chat_once(router: AloneRouter, message: str) -> None:
    ask = _ask_args(message)
    if ask is not None:
        body, force = ask
        result = await router.chat_messages(
            [{"role": "user", "content": body}],
            ChatMessagesOptions(
                target={"mode": "ask", "force": force},
                on_event=_on_event(lambda s: print(s, file=sys.stderr)),
            ),
        )
        print(result.text)
        return
    result = await router.chat(message, ChatOptions(on_event=_on_event(lambda s: print(s, file=sys.stderr))))
    print(result.text)
    print(router.cost_tracker.breakdown(), file=sys.stderr)


def _read_line(prompt: str) -> str:
    print(prompt, end="", flush=True)
    return input()


async def prompt_loop() -> AsyncIterator[str]:
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, lambda: _read_line("you> "))
        yield line


async def prompt_loop_step(prompt: str) -> str:
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, lambda: _read_line(prompt))


async def interactive(router: AloneRouter) -> None:
    print("alone-router chat — type your message, Ctrl+C or `exit` to quit\n", file=sys.stderr)
    try:
        async for line in prompt_loop():
            msg = line.strip()
            if not msg:
                continue
            if msg in ("exit", "quit"):
                break
            ask = _ask_args(msg)
            if ask is not None:
                body, force = ask
                result = await router.chat_messages(
                    [{"role": "user", "content": body}],
                    ChatMessagesOptions(
                        target={"mode": "ask", "force": force},
                        on_event=_on_event(lambda s: print(s, file=sys.stderr)),
                    ),
                )
                if not force and any(ev.type == "knowledge_hit" for ev in result.events):
                    print(f"\nworker> {result.text}\n", end="")
                    line = await prompt_loop_step("ask the teacher anyway? [y/N] ")
                    if line.strip().lower() not in ("y", "yes"):
                        continue
                    result = await router.chat_messages(
                        [{"role": "user", "content": body}],
                        ChatMessagesOptions(
                            target={"mode": "ask", "force": True},
                            on_event=_on_event(lambda s: print(s, file=sys.stderr)),
                        ),
                    )
                print(f"\nworker> {result.text}\n")
                continue
            result = await router.chat(msg, ChatOptions(on_event=_on_event(lambda s: print(s, file=sys.stderr))))
            print(f"\nworker> {result.text}\n")
        print(router.cost_tracker.breakdown(), file=sys.stderr)
    finally:
        await router.stop()


async def main(args: list[str], config_path: str | None = None) -> None:
    positional: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--config" and i + 1 < len(args):
            config_path = args[i + 1]
            i += 2
        elif a.startswith("--config="):
            config_path = a[len("--config=") :]
            i += 1
        else:
            positional.append(a)
            i += 1

    router = await AloneRouter.init(config_path)
    message = " ".join(positional).strip()
    if message:
        try:
            await chat_once(router, message)
        finally:
            await router.stop()
    else:
        await interactive(router)


__all__ = ["describe", "main"]
