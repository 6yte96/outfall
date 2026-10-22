"""Offline, scripted demo of the real gateway and privacy gate.

This is a demo harness, not the product. The two models are scripted so the
demo is fast and deterministic and needs no API key:

    demo-worker   always delegates, carrying the user's text into its brief
    demo-frontier returns a canned answer that mirrors the placeholders it saw

Everything between them is the real thing: the FastAPI gateway, the router, the
deterministic generalise -> redact -> rescan gate, the vault that rehydrates the
answer, the append-only audit log, and the dashboard. Run it, open the printed
dashboard URL, and ask something containing a path, an email or a password. The
terminal prints exactly what the frontier model received.

    cd python
    uv run python tools/demo_offline.py

Stop with Ctrl+C. The script writes its demo config and audit log under a fresh
temporary directory and prints the path, so it never touches an existing config.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import secrets
import socket
import sys
import tempfile
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from outfall.core.router import Outfall
from outfall.gateway.gateway import LlmGateway

PLACEHOLDERS = ("[file]", "[email]", "[host]", "[identity]", "[repo]", "[project]", "[ip]")


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _lan_ip() -> str | None:
    """The address a LAN client would use, without sending a packet."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect(("8.8.8.8", 80))
            return str(sock.getsockname()[0])
        except OSError:
            return None


def _last_user(messages: list[dict[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            return str(message.get("content") or "")
    return ""


def _all_user_text(messages: list[dict[str, Any]]) -> str:
    return "\n".join(str(message.get("content") or "") for message in messages if message.get("role") == "user")


def _scripted_reply(model: str, messages: list[dict[str, Any]]) -> str:
    if model == "demo-worker":
        print("[demo] worker delegated (scripted; the gate runs next)", flush=True)
        brief = _last_user(messages).replace("\r", " ").replace("\n", " ").strip()
        return f"DELEGATE {brief[:600] or 'answer the request'}"

    text = _all_user_text(messages)
    seen = [placeholder for placeholder in PLACEHOLDERS if placeholder in text]
    print(f"[demo] frontier received: {text.strip()[:500]}", flush=True)
    if seen:
        return (
            "Scripted frontier answer. I worked on "
            + ", ".join(seen)
            + ". Those values were restored on this machine after my answer came back."
        )
    return (
        "Scripted frontier answer. I received a brief describing the problem, not "
        "the original conversation. This demo does not call a real model."
    )


def _chunks(text: str, size: int = 18) -> list[str]:
    return [text[i : i + size] for i in range(0, len(text), size)] or [""]


def build_provider() -> FastAPI:
    app = FastAPI(title="outfall scripted demo provider", docs_url=None, redoc_url=None)

    @app.get("/v1/models")
    async def models() -> dict[str, Any]:
        return {
            "object": "list",
            "data": [
                {"id": "demo-worker", "object": "model"},
                {"id": "demo-remote", "object": "model"},
            ],
        }

    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Any:
        body = await request.json()
        model = str(body.get("model") or "demo-remote")
        messages = body.get("messages") if isinstance(body.get("messages"), list) else []
        text = _scripted_reply(model, messages)
        completion_id = "chatcmpl-demo"
        usage = {"prompt_tokens": 32, "completion_tokens": len(text.split())}

        if body.get("stream") is True:
            base = {"id": completion_id, "object": "chat.completion.chunk", "model": model}

            async def stream() -> Any:
                for piece in _chunks(text):
                    frame = {
                        **base,
                        "choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}],
                    }
                    yield f"data: {json.dumps(frame)}\n\n"
                yield (
                    "data: "
                    + json.dumps(
                        {
                            **base,
                            "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                            "usage": usage,
                        }
                    )
                    + "\n\n"
                )
                yield "data: [DONE]\n\n"

            return StreamingResponse(stream(), media_type="text/event-stream")

        return JSONResponse(
            {
                "id": completion_id,
                "object": "chat.completion",
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": text},
                        "finish_reason": "stop",
                    }
                ],
                "usage": usage,
            }
        )

    return app


def write_config(root: Path, provider_port: int) -> Path:
    base = f"http://127.0.0.1:{provider_port}/v1"
    config = {
        "local": {
            "provider": "openai",
            "modelPath": "demo-worker",
            "nCtx": 4096,
            "baseUrl": base,
            "apiKey": "demo-local",
        },
        "providers": [
            {
                "type": "openai-compat",
                "name": "demo-frontier",
                "apiKey": "demo-remote",
                "baseUrl": base,
                "models": ["demo-remote"],
                "defaultModel": "demo-remote",
                "pricing": {"inputPerMtok": 1.0, "outputPerMtok": 2.0},
                "enabled": True,
            }
        ],
        "delegation": {
            "targets": [{"taskPattern": ".*", "provider": "demo-frontier", "model": "demo-remote"}],
            "fallback": [],
            "defaults": {"maxCost": 1.0, "maxIterations": 3, "timeoutSec": 30},
        },
        "privacy": {
            "enabled": True,
            "mode": "redact",
            "blockOnCritical": True,
            "auditLogPath": str(root / "audit.jsonl"),
        },
        "knowledge": {"dir": str(root / "knowledge")},
        "requestLog": {"enabled": True, "path": str(root / "requests.jsonl")},
    }
    path = root / "outfall.config.json"
    path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return path


async def run(port: int, token: str, host: str) -> None:
    root = Path(tempfile.mkdtemp(prefix="outfall-demo-"))
    provider_port = _free_port()
    config_path = write_config(root, provider_port)

    provider = uvicorn.Server(
        uvicorn.Config(
            build_provider(),
            host="127.0.0.1",
            port=provider_port,
            log_level="warning",
            access_log=False,
        )
    )
    provider_task = asyncio.create_task(provider.serve())
    router: Outfall | None = None
    gateway: LlmGateway | None = None

    try:
        router = await Outfall.init(str(config_path))
        gateway = LlmGateway(router, port=port, host=host, auth_token=token)
        actual_port = await gateway.start()

        wildcard = host in ("0.0.0.0", "::", "")
        local_url = f"http://127.0.0.1:{actual_port}/dashboard?token={token}"
        lan_ip = _lan_ip() if wildcard else None
        lan_url = f"http://{lan_ip}:{actual_port}/dashboard?token={token}" if lan_ip else None
        public_url = lan_url or (f"http://{host}:{actual_port}/dashboard?token={token}" if host else local_url)

        print()
        print("  outfall — offline scripted demo")
        print("  " + "-" * 54)
        print(f"  dashboard   {public_url}")
        if wildcard and lan_url:
            print(f"  local       {local_url}")
        print(f"  api key     {token}")
        print(f"  config      {config_path}")
        print(f"  audit       {root / 'audit.jsonl'}")
        print()
        if wildcard or host not in ("127.0.0.1", "::1", "localhost"):
            print("  Bound beyond loopback: anyone who can reach this port and")
            print("  has the token can use the demo control plane. Stop with Ctrl+C.")
            print()
        sys.stdout.flush()
        print("  The worker and frontier model are scripted; the gateway, router,")
        print("  privacy gate, vault, audit and dashboard are the real implementation.")
        print("  Try: Refactor /home/you/project/auth.py and email alice@corp.com")
        print("  The terminal prints what the frontier model actually received.")
        print("  Ctrl+C to stop.")
        print()

        await asyncio.Event().wait()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        if gateway is not None:
            await gateway.close()
        provider.should_exit = True
        await provider_task
        if router is not None:
            await router.stop()


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline scripted demo of the outfall gateway")
    parser.add_argument("--port", type=int, default=8787, help="gateway port (default: 8787)")
    parser.add_argument("--host", default="127.0.0.1", help="bind host (use 0.0.0.0 for a LAN demo)")
    parser.add_argument(
        "--token",
        default=None,
        help="API key (default: demo-token on loopback, random for a non-loopback bind)",
    )
    args = parser.parse_args()
    token = args.token or (
        "demo-token" if args.host in ("127.0.0.1", "::1", "localhost") else secrets.token_urlsafe(12)
    )
    try:
        with contextlib.suppress(KeyboardInterrupt):
            asyncio.run(run(args.port, token, args.host))
    except RuntimeError as exc:
        print(f"outfall demo: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
