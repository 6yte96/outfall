"""The opt-in worker readback after a delegated answer (`delegation.handback`).

A delegated turn normally returns the specialist's answer as the answer. With
the flag on, the worker gets one short turn to read it back, so the person who
asked sees the brief, the remote result and what the worker understood. The
remote text is never rewritten; the readback is appended under its own heading.
"""

from __future__ import annotations

import json

from outfall.core.router import Outfall, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _config(tmp_path, *, handback: bool) -> str:  # noqa: ANN001
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "delegation": {
                    "targets": [],
                    "fallback": [],
                    "defaults": {"maxCost": 0.1, "maxIterations": 2, "timeoutSec": 30},
                    "handback": handback,
                }
            }
        )
    )
    return str(path)


async def test_handback_appends_the_workers_read_without_rewriting_the_answer(tmp_path) -> None:  # noqa: ANN001
    local = FakeLocal(
        [
            "DELEGATE write a haiku about testing",
            "The specialist gave a test-themed haiku. You can paste it into the README.",
        ]
    )
    remote = FakeRemote("claude", result="Tests run in the dark\none failing assertion glows\nfix it before dawn")
    router = await Outfall.init(_config(tmp_path, handback=True), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat("poem please")

    assert "Tests run in the dark" in result.text
    assert "**Worker's read**" in result.text
    assert "paste it into the README" in result.text
    # The remote answer still precedes the readback, unchanged.
    assert result.text.index("Tests run in the dark") < result.text.index("**Worker's read**")
    assert len(remote.calls) == 1


async def test_handback_is_off_by_default(tmp_path) -> None:  # noqa: ANN001
    local = FakeLocal(["DELEGATE write a haiku about testing"])
    remote = FakeRemote("claude", result="A remote haiku")
    router = await Outfall.init(_config(tmp_path, handback=False), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat("poem please")

    assert result.text == "A remote haiku"
    assert "Worker's read" not in result.text
