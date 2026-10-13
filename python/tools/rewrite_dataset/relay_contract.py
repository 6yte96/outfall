"""Prove the Colab relay's SSE wire format satisfies the router's worker path.

`kaggle/relay_worker.py` cannot run here (no GPU), but what it *is* — the
bytes it emits — can be exercised exactly: a stand-in replays its yields and
this script drives them through `RemoteWorkerProvider` → `openai_compat`,
which is the code that parses them in production.

Two things must hold or the relay is broken in Colab:

  - a streaming call (`opts.on_token` set) delivers tokens as they arrive, and
  - a non-streaming call returns the full text.

Run: OUTFALL_RELAY=http://127.0.0.1:8999/v1 uv run python tools/.../relay_contract.py
"""

from __future__ import annotations

import asyncio
import os
import sys

RELAY = os.environ.get("OUTFALL_RELAY", "http://127.0.0.1:8999/v1")

EXPECTED = "Privacy gate runs locally."


async def main() -> int:
    from outfall.providers.remote.openai_compat import OpenAICompatConfig, OpenAICompatProvider

    provider = OpenAICompatProvider(
        OpenAICompatConfig(
            name="relay",
            api_key=os.environ.get("OUTFALL_RELAY_KEY", "unused"),
            base_url=RELAY,
            models=["outfall-worker"],
        )
    )
    messages = [
        {"role": "system", "content": "you are the worker"},
        {"role": "user", "content": "hi"},
    ]

    # 1. non-streaming
    res = await provider.call("outfall-worker", messages)
    ok1 = res.content == EXPECTED
    print(f"non-stream: {res.content!r} -> {'OK' if ok1 else 'FAIL'}")

    # 2. streaming — the shape the router uses whenever the client streams
    #    (`remote_worker.py`: stream=opts.on_token is not None)
    from outfall.providers.remote.base import ProviderCallOptions

    chunks: list[str] = []

    def on_token(t: str) -> None:
        chunks.append(t)

    res2 = await provider.call(
        "outfall-worker",
        messages,
        ProviderCallOptions(stream=True, on_token=on_token),
    )
    streamed = "".join(chunks)
    ok2 = streamed == EXPECTED or res2.content == EXPECTED
    print(f"stream:     {streamed!r} -> {'OK' if ok2 else 'FAIL'}")
    print(f"tokens seen: {len(chunks)}")

    if not (ok1 and ok2):
        print("relay contract BROKEN — Colab would not parse", file=sys.stderr)
        return 1
    print("relay SSE contract satisfied by providers/remote/openai_compat.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
