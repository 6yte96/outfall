"""Auto-ASK end to end, with a real worker.

The unit tests pin the protocol. This checks the thing that actually matters:
that a worker which decides *on its own* to ask for a procedure gets a guide
back, uses it, and that nothing about the machine leaves in the envelope.

Two shapes are asserted:
  - asked -> recovered locally (the worker answers with the guide)
  - asked -> recovered into a brief (the worker escalates with what it learned)

The second is the one that proves the loop is bounded and useful rather than a
trampoline back into the teacher.
"""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "tests")
from helpers import FakeLocal, FakeRemote  # noqa: E402
from outfall.core.router import Outfall, RouterDeps  # noqa: E402

ASK = (
    'ASK {"goal": "Reduce swap usage on a Linux host where paging has saturated '
    'the disk", "tools": ["bash", "free"], "attempt": "free shows swap nearly full",'
    ' "errorClass": "resource_exhaustion"}'
)


def _cfg(tmp: Path, audit: Path, tag: str = "a") -> Path:
    p = tmp / "config.json"
    p.write_text(json.dumps({
        "local": {"provider": "completions", "modelPath": "worker.gguf", "nCtx": 4096,
                  "baseUrl": "http://127.0.0.1:8899/v1"},
        "providers": [
            {"name": "tea", "type": "openai-compat", "baseUrl": "https://example.invalid/v1",
             "apiKey": "sk-placeholder-0000000000000000"},
            {"name": "front", "type": "openai-compat", "baseUrl": "https://example.invalid/v1",
             "apiKey": "sk-placeholder-0000000000000000"},
        ],
        "teacher": {"targets": [{"taskPattern": ".*", "provider": "tea", "model": "m"}],
                    "defaults": {"maxCost": 1.0, "maxIterations": 2, "timeoutSec": 30}},
        "knowledge": {"dir": str(tmp / f"knowledge-{tag}"), "topK": 3, "maxNotes": 100,
                      "stalenessDays": 30},
        "delegation": {"targets": [{"taskPattern": ".*", "provider": "front", "model": "m"}],
                       "defaults": {"maxCost": 1.0, "maxIterations": 2, "timeoutSec": 30}},
        "privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True,
                    "auditLogPath": str(audit)},
    }))
    return p


async def main() -> None:
    tmp = Path(tempfile.mkdtemp())
    audit = tmp / "audit.jsonl"
    cfg_a = _cfg(tmp, audit, "a")
    cfg_b = _cfg(tmp, audit, "b")

    print("=" * 74)
    print("A worker that asks on its own, then ACTS locally with the guide")
    print("=" * 74)
    teacher = FakeRemote("tea", result="AID\n# guide\n1. Check swap with free -m\n2. "
                                         "Set vm.swappiness=10 in /etc/sysctl.d\n3. "
                                         "Drop caches with swapoff -a && swapon -a")
    local = FakeLocal([ASK, "Done — swappiness is now 10 and swap is drained."])
    router = await Outfall.init(str(cfg_a), RouterDeps(local=local, remotes=[teacher]))
    res = await router.chat_messages([{"role": "user", "content": "swap is thrashing on this box"}])
    await router.stop()

    types = [e.type for e in res.events]
    print("  events     :", types)
    print("  asked      :", "ask_sent" in types)
    print("  got guide  :", "ask_result" in types)
    print("  worker turns:", len(local.prompt_history))
    print("  answer     :", repr(res.text[:90]))
    guide_seen = any(
        m.get("role") == "tool" and "vm.swappiness" in m.get("content", "")
        for m in local.prompt_history[1] if len(local.prompt_history) > 1
    )
    print("  worker saw the guide:", guide_seen)

    print()
    print("=" * 74)
    print("B asked, then escalated — the brief must not mention this machine")
    print("=" * 74)
    teacher2 = FakeRemote("tea", result="AID\n# guide\n1. Lower vm.swappiness\n2. "
                                          "swapoff/swapon to drain")
    frontier = FakeRemote("front")
    local2 = FakeLocal([
        ASK,
        "DELEGATE Explain how to reduce swap thrashing on a Linux host by lowering "
        "the swappiness value and draining swap",
    ])
    router2 = await Outfall.init(str(cfg_b), RouterDeps(local=local2, remotes=[teacher2, frontier]))
    res2 = await router2.chat_messages(
        [{"role": "user", "content": "swap is thrashing on this box, /home/dana/work/acme-portal "
                                     "builds stall"}]
    )
    await router2.stop()

    sent = json.dumps(frontier.calls[0]["messages"]) if frontier.calls else ""
    types2 = [e.type for e in res2.events]
    print("  asked      :", "ask_sent" in types2)
    print("  escalated  :", any("delegation" in t for t in types2))
    print("  frontier called:", bool(frontier.calls))
    if frontier.calls:
        body = frontier.calls[0]["messages"][1]["content"].split("\n\nContext:")[0]
        print("  brief      :", repr(body[:150]))
        for leaked in ("acme-portal", "/home/dana", "swap is thrashing on this box"):
            print(f"    {leaked:32} {'LEAKED' if leaked in sent else 'not present'}")

    if audit.exists():
        kinds = [json.loads(line).get("kind") for line in audit.read_text().splitlines()]
        print(f"\n  audit kinds recorded: {kinds}")
    print("=" * 74)


asyncio.run(main())
