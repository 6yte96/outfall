"""Minimal SSE (Server-Sent Events) parser over an async text stream.

Handles arbitrary chunk boundaries (line-split streams from real sockets or
single fully-buffered chunks from mocks) with an incremental event buffer.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterable, AsyncIterator


def _extract_data(block: str) -> str:
    data_lines = [line[6:] for line in block.splitlines() if line.startswith("data:")]
    return "\n".join(data_lines)


async def iter_sse_data(text_stream: AsyncIterable[str]) -> AsyncIterator[str]:
    buf = ""
    async for chunk in text_stream:
        buf += chunk.replace("\r\n", "\n")
        while True:
            idx = buf.find("\n\n")
            if idx == -1:
                break
            block, buf = buf[:idx], buf[idx + 2 :]
            payload = _extract_data(block)
            if payload:
                yield payload
    if buf.strip():
        payload = _extract_data(buf)
        if payload:
            yield payload


async def iter_sse_json(text_stream: AsyncIterable[str]) -> AsyncIterator[dict]:
    """Iterate parsed JSON objects, skipping non-JSON control events (e.g. [DONE])."""
    async for payload in iter_sse_data(text_stream):
        if not payload or payload == "[DONE]":
            continue
        try:
            yield json.loads(payload)
        except json.JSONDecodeError:
            continue


__all__ = ["iter_sse_data", "iter_sse_json"]
