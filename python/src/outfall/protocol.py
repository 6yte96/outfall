"""Port of `src/shared/protocol.ts` — RouterEvent factory."""

from __future__ import annotations

from datetime import UTC, datetime

from outfall.contracts import EventType, RouterEvent


def create_event(type_: EventType, data: dict) -> RouterEvent:
    return RouterEvent(
        type=type_,
        timestamp=datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        data=data,
    )


__all__ = ["create_event"]
