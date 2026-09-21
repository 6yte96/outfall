"""Port of `src/cli/serve.ts` — run the OpenAI/Anthropic gateway + dashboard."""

from __future__ import annotations

import asyncio
import secrets
import signal
import sys

from alone_router.core.router import AloneRouter
from alone_router.gateway.gateway import LlmGateway

from .util import opt_num, opt_str


async def main(args: list[str], config_path: str | None = None) -> None:
    port = 8787
    host = "127.0.0.1"
    auth_token: str | None = None
    read_only = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--port" and i + 1 < len(args):
            port = opt_num(args[i + 1], 8787)
            i += 2
        elif a.startswith("--port="):
            port = opt_num(a[len("--port=") :], 8787)
            i += 1
        elif a == "--host" and i + 1 < len(args):
            host = args[i + 1]
            i += 2
        elif a.startswith("--host="):
            host = a[len("--host=") :]
            i += 1
        elif a == "--api-key" and i + 1 < len(args):
            auth_token = opt_str(args[i + 1])
            i += 2
        elif a.startswith("--api-key="):
            auth_token = opt_str(a[len("--api-key=") :])
            i += 1
        elif a == "--read-only":
            read_only = True
            i += 1
        elif a == "--config" and i + 1 < len(args):
            config_path = args[i + 1]
            i += 2
        elif a.startswith("--config="):
            config_path = a[len("--config=") :]
            i += 1
        else:
            i += 1

    generated_key = False
    if not auth_token:
        auth_token = secrets.token_urlsafe(24)
        generated_key = True

    router = await AloneRouter.init(config_path)
    gateway = LlmGateway(router, port=port, host=host, auth_token=auth_token, read_only=read_only)

    try:
        actual = await gateway.start()
    except Exception as err:
        msg = str(err)
        if "address already in use" in msg or "EADDRINUSE" in msg:
            print(f"[alone-router] port {port} is already in use — is another instance running?", file=sys.stderr)
            print(f"[alone-router]   check: ss -ltnp | grep :{port}", file=sys.stderr)
            print(f"[alone-router]   stop it, or serve on another port: --port {port + 1}", file=sys.stderr)
        else:
            print(f"[alone-router] failed to start the gateway: {msg}", file=sys.stderr)
        await router.stop()
        return

    print(f"[alone-router] gateway listening on {gateway.url}")
    print(f"[alone-router] openai:    POST {gateway.url}/v1/chat/completions")
    print(f"[alone-router] anthropic: POST {gateway.url}/v1/messages")
    print(f"[alone-router] dashboard: {gateway.url}/dashboard")
    if generated_key:
        print(f"[alone-router] api key:   {auth_token}  (generated — pass --api-key to set your own)", file=sys.stderr)
    else:
        print("[alone-router] api key:   (from --api-key) — paste it in the dashboard, do not put it in the URL")
    worker = router.local.model_id if router.local else "none — configure at /dashboard → CONFIG → LOCAL WORKER"
    remotes = ", ".join(router.remotes.list()) or "none"
    print(f"[alone-router] workers:   {worker} | remotes: {remotes}")
    print(f"[alone-router] config:    {'read-only' if read_only else 'editable (danger changes need confirmation)'}")
    print("[alone-router] ctrl+c to stop · or stop it from anywhere with: alone-router kill")
    print(f"started on port {actual}")

    stopping = False
    loop = asyncio.get_running_loop()
    stop_event = asyncio.Event()

    async def _stop(sig: str) -> None:
        nonlocal stopping
        if stopping:
            return
        stopping = True
        print(f"[alone-router] {sig} received — closing gateway…")
        try:
            await gateway.close()
        except Exception as err:  # noqa: BLE001
            print(f"[alone-router] shutdown error: {err}", file=sys.stderr)
        finally:
            await router.stop()
        print("[alone-router] bye")
        stop_event.set()

    def _sigint() -> None:
        loop.create_task(_stop("SIGINT"))

    def _sigterm() -> None:
        loop.create_task(_stop("SIGTERM"))

    loop.add_signal_handler(signal.SIGINT, _sigint)
    loop.add_signal_handler(signal.SIGTERM, _sigterm)

    gateway.on_quit = lambda: loop.create_task(_stop("dashboard quit"))

    await stop_event.wait()


__all__ = ["main"]
