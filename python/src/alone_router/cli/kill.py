"""Port of `src/cli/kill.ts` — stop running `alone-router serve` instances."""

from __future__ import annotations

import os
import time
from pathlib import Path

PROC = Path("/proc")


def _cmdline(pid: int) -> str:
    try:
        return (PROC / str(pid) / "cmdline").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _is_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:
        stat = (PROC / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
        state = stat[stat.rfind(")") + 1 :].lstrip()[:1]
        return state != "Z"
    except OSError:
        return True


def find_serve_pids() -> list[int]:
    out: list[int] = []
    try:
        entries = os.listdir(PROC)
    except OSError:
        return out
    me = os.getpid()
    for e in entries:
        if not e.isdigit():
            continue
        pid = int(e)
        if pid == me:
            continue
        argv = [a for a in _cmdline(pid).split("\0") if a]
        if len(argv) < 2:
            continue

        def _is_bin(a: str) -> bool:
            name = Path(a).name
            return (
                name.startswith("alone-router")
                or name.startswith("alone_router")
                or (name.startswith("python") and "alone_router" in a)
            )

        idx = next((j for j, a in enumerate(argv) if _is_bin(a)), -1)
        if idx == -1:
            continue
        if idx + 1 < len(argv) and argv[idx + 1] == "serve":
            out.append(pid)
    return sorted(out)


def _signal(pid: int, sig: int) -> bool:
    try:
        os.kill(pid, sig)
        return True
    except OSError:
        return False


async def main(args: list[str]) -> None:
    force = "--force" in args or "-9" in args
    pids = find_serve_pids()

    if not pids:
        print("[alone-router] no serve instance is running")
        return

    shown = []
    for pid in pids:
        cmd = _cmdline(pid).split("\0")[0]
        shown.append(f"{pid} ({cmd})" if cmd else str(pid))

    if force:
        killed = [pid for pid in pids if _signal(pid, 9)]
        print(f"[alone-router] force-killed {len(killed)} instance(s):")
        for line in shown:
            print(f"  {line}")
        return

    term = [pid for pid in pids if _signal(pid, 15)]
    stuck: list[int] = []
    deadline = time.monotonic() + 2.0
    alive = set(term)
    while alive and time.monotonic() < deadline:
        alive = {pid for pid in alive if _is_alive(pid)}
        if alive:
            time.sleep(0.05)
    stuck = list(alive)
    for pid in stuck:
        _signal(pid, 9)

    stopped = len(term) - len(stuck) + len(stuck)
    print(f"[alone-router] stopped {stopped} of {len(pids)} instance(s):")
    for line in shown:
        print(f"  {line}")
    if stuck:
        print(f"[alone-router]   ({len(stuck)} did not exit on SIGTERM — escalated to SIGKILL)")


__all__ = ["find_serve_pids", "main"]
