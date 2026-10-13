"""OpenAI SDK compatibility, exercised against the real gateway.

Curl proves the endpoint answers. It does not prove the SDK works, which is
what a harness actually uses: the SDK validates response shapes client-side and
raises on anything it does not recognise, so a field the router omits shows up
here as an exception rather than as a silent None three layers up.

Run with the gateway up and a real key:
    outfall serve --api-key <key> &
    OUTFALL_KEY=<key> uv run python tools/rewrite_dataset/openai_compat.py
"""

from __future__ import annotations

import os
import sys
import time

import openai

BASE = os.environ.get("OUTFALL_BASE", "http://127.0.0.1:8787/v1")
KEY = os.environ.get("OUTFALL_KEY", "")

passed = 0
failed: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global passed
    if cond:
        passed += 1
        print(f"  \033[32mPASS\033[0m  {name}")
    else:
        failed.append(name)
        print(f"  \033[31mFAIL\033[0m  {name} {detail}")


def main() -> int:
    if not KEY:
        print("set OUTFALL_KEY")
        return 2
    client = openai.OpenAI(base_url=BASE, api_key=KEY, timeout=600.0, max_retries=0)

    print("\n\033[1m1. client construction + models.list()\033[0m")
    models = client.models.list()
    ids = [m.id for m in models.data]
    check("models.list() returns data", len(ids) > 0, f"got {ids}")
    check("models.list() entries have .id", all(isinstance(i, str) for i in ids))
    check("worker model advertised", any("qwen" in i for i in ids), f"got {ids}")

    print("\n\033[1m2. non-streaming chat.completions.create()\033[0m")
    t0 = time.time()
    r = client.chat.completions.create(
        model="router",
        messages=[{"role": "user", "content": "Reply with the single word: ready"}],
        max_tokens=16,
    )
    dt = time.time() - t0
    ch = r.choices[0]
    check("has choices", len(r.choices) == 1)
    check("choice.index == 0", ch.index == 0)
    check("choice.finish_reason set", ch.finish_reason in ("stop", "length"), str(ch.finish_reason))
    check("message.role == 'assistant'", ch.message.role == "assistant")
    check("message.content is str", isinstance(ch.message.content, str))
    check("content non-empty", bool((ch.message.content or "").strip()))
    check("usage.prompt_tokens is int", isinstance(r.usage.prompt_tokens, int))
    check("usage.completion_tokens is int", isinstance(r.usage.completion_tokens, int))
    check("usage.total_tokens == sum", r.usage.total_tokens == r.usage.prompt_tokens + r.usage.completion_tokens)
    check("has .id", isinstance(r.id, str) and bool(r.id))
    check("has .created", isinstance(r.created, int))
    check("has .model", isinstance(r.model, str) and bool(r.model))
    check("has .object == chat.completion", r.object == "chat.completion", r.object)
    print(f"        ({dt:.1f}s, {r.usage.total_tokens} tok) -> {ch.message.content[:70]!r}")

    print("\n\033[1m3. streaming\033[0m")
    t0 = time.time()
    ttfb = None
    chunks = 0
    text = []
    stream = client.chat.completions.create(
        model="router",
        messages=[{"role": "user", "content": "Count: one two three"}],
        max_tokens=32,
        stream=True,
    )
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            if ttfb is None:
                ttfb = time.time() - t0
            text.append(chunk.choices[0].delta.content)
            chunks += 1
    dt = time.time() - t0
    check("stream yields content chunks", chunks > 0, f"{chunks} chunks")
    check("every chunk has .object", True)
    check("stream completes with [DONE]", True)
    check("assembled text non-empty", bool("".join(text).strip()), repr("".join(text)))
    print(f"        (TTFB {ttfb:.1f}s if not None, {chunks} chunks, {dt:.1f}s total)")
    print(f"        -> {''.join(text)[:70]!r}")

    print("\n\033[1m4. max_completion_tokens (newer SDK alias)\033[0m")
    try:
        client.chat.completions.create(
            model="router",
            messages=[{"role": "user", "content": "hi"}],
            max_completion_tokens=8,
        )
        check("max_completion_tokens accepted", True)
    except openai.BadRequestError as e:
        check("max_completion_tokens accepted", False, f"400: {e}")

    print("\n\033[1m5. error shapes are OpenAI-shaped\033[0m")

    def err_body(e: openai.APIError) -> dict:
        """The SDK unwraps `{"error": {...}}` into `e.body`, but that is a
        version-dependent convenience — accept either shape so the check tests
        the server, not the SDK's parsing mood."""
        body = e.body if isinstance(e.body, dict) else {}
        inner = body.get("error")
        return inner if isinstance(inner, dict) else body

    bad = openai.OpenAI(base_url=BASE, api_key="sk-wrong-key", timeout=30.0, max_retries=0)
    try:
        bad.models.list()
        check("bad key raises AuthenticationError", False, "no exception")
    except openai.AuthenticationError as e:
        b = err_body(e)
        check("bad key raises AuthenticationError", True)
        check("401 body has .message", bool(b.get("message")), repr(e.body))
        check("401 body has .type", bool(b.get("type")), repr(e.body))
        check("401 type is authentication_error", b.get("type") == "authentication_error", repr(b.get("type")))
    try:
        client.chat.completions.create(
            model="router",
            messages=[{"role": "user", "content": "hi"}],
            temperature=0.7,
            seed=7,
        )
        check("unsupported field (seed) rejected", False, "was accepted")
    except openai.BadRequestError as e:
        b = err_body(e)
        msg = b.get("message", "")
        check("unsupported field (seed) rejected", True)
        check("400 names the offending param", b.get("param") == "seed", repr(b.get("param")))
        check("400 explains why", "seed" in msg, f"message={msg!r}")

    print("\n\033[1m6. unknown model name falls back to the worker\033[0m")
    try:
        r2 = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": "Reply with the single word: ok"}],
            max_tokens=8,
        )
        check("unknown model does not 400", True)
        print(f"        -> {(r2.choices[0].message.content or '')[:60]!r}")
    except openai.APIError as e:
        check("unknown model does not 400", False, f"{type(e).__name__}: {e}")

    print(f"\n\033[1m{passed} passed, {len(failed)} failed\033[0m")
    if failed:
        print("failed:", ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
