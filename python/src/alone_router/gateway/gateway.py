"""Port of `src/server/gateway.ts` — dual-protocol LLM gateway on FastAPI/uvicorn."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import inspect
import re
from collections.abc import Callable
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from alone_router.core.router import ChatMessagesOptions, TargetHint

from .anthropic import handle_anthropic_messages
from .api import (
    handle_api_audit,
    handle_api_config,
    handle_api_events,
    handle_api_status,
    handle_dashboard,
    handle_dashboard_asset,
    sanitized_config,
)
from .openai import (
    IGNORED_FIELD_NOTES,
    SUPPORTED_PARAMS,
    handle_openai_chat,
)
from .providers_api import (
    handle_providers_get,
    handle_providers_key,
    handle_providers_key_delete,
    handle_providers_test,
)
from .runners_api import (
    handle_api_setup,
    handle_models_convert,
    handle_models_download,
    handle_models_download_url,
    handle_models_list,
    handle_models_pull,
    handle_models_register,
    handle_models_upload,
    handle_runner_boot,
    handle_runner_launch,
    handle_runner_stop,
    handle_runners_snapshot,
    handle_setup_complete,
    handle_setup_install,
    handle_worker_connect,
)
from .util import cors_headers_for, oai_error

_BEARER_RE = re.compile(r"^Bearer\s+(.+)$", re.IGNORECASE)
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def _tokens_equal(got: str, expected: str) -> bool:
    g = got.encode("utf-8")
    e = expected.encode("utf-8")
    if len(g) != len(e):
        hmac.compare_digest(e, e)
        return False
    return hmac.compare_digest(g, e)


class LlmGateway:
    def __init__(
        self,
        router: Any,
        port: int = 8787,
        host: str = "127.0.0.1",
        auth_token: str | None = None,
        read_only: bool = False,
        on_quit: Callable[[], Any] | None = None,
    ) -> None:
        self.router = router
        self.port = port
        self.host = host
        self.auth_token = auth_token
        self.read_only = read_only
        self.on_quit = on_quit
        self._server: uvicorn.Server | None = None
        self._serve_task: asyncio.Task | None = None
        from alone_router.core.runners.manager import RunnerManager

        self.runners = RunnerManager(router)
        from alone_router.core.runners.setup import SetupManager

        self.setup = SetupManager(self.runners)
        self.app = self._build_app()

    @property
    def url(self) -> str:
        p = self._bound_port()
        return f"http://{self.host}:{p}"

    def _bound_port(self) -> int:
        if self._server and self._server.servers and self._server.servers[0].sockets:
            sock = self._server.servers[0].sockets[0]
            return int(sock.getsockname()[1])
        return self.port

    def _build_app(self) -> FastAPI:
        app = FastAPI(title="alone-router", docs_url=None, redoc_url=None, openapi_url=None)

        @app.middleware("http")
        async def _cors(request: Request, call_next: Callable) -> Any:
            response = await call_next(request)
            for k, v in cors_headers_for(request.headers.get("origin")).items():
                response.headers.setdefault(k, v)
            return response

        @app.get("/health")
        async def health() -> Any:
            return {"ok": True, "service": "alone-router"}

        @app.get("/healthz")
        async def healthz() -> Any:
            return {"ok": True, "service": "alone-router"}

        @app.get("/v1/capabilities")
        async def capabilities(request: Request) -> Any:
            """Machine-readable contract for an external agent harness.

            A harness that speaks OpenAI will otherwise assume the full schema —
            tools, stop sequences, seed — and discover the gaps only as silently
            wrong behaviour. This states exactly what the router honours, and
            where the privacy gate sits, so an adapter can be written against
            the real surface instead of a guess.
            """
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return {
                "service": "alone-router",
                "role": "privacy-gated router",
                "chat_completions": {
                    "path": "/v1/chat/completions",
                    "protocols": ["openai", "anthropic"],
                    "streaming": True,
                    "supports": sorted(SUPPORTED_PARAMS),
                    "rejects_unknown_params": True,
                    "unsupported": dict(sorted(IGNORED_FIELD_NOTES.items())),
                },
                "tools": {
                    "supported": False,
                    "note": "the router executes nothing on the caller's behalf; "
                    "the calling harness owns the tool loop and the agent loop",
                },
                "models": {
                    "router": "worker-first: the local worker answers what it can, "
                    "escalates the rest through the privacy gate",
                    "local": "force the local worker; no delegation",
                    "provider/model": "force one remote provider, still privacy-gated",
                },
                "privacy": {
                    "redaction": "deterministic — detect, redact, rescan, block if still critical",
                    "applies_to": "every outbound delegation; nothing reaches a remote ungated "
                    "unless legacyDelegation is enabled",
                    "audit": "append-only JSONL of every outbound call",
                },
                "auth": ["Authorization: Bearer <token>", "x-api-key: <token>"],
            }

        @app.get("/v1/models")
        async def models(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            anthropic_style = "x-api-key" in request.headers
            entries = self.model_catalog()
            if anthropic_style:
                return {
                    "data": [
                        {
                            "type": "model",
                            "id": e["id"],
                            "display_name": f"{e['provider']} / {e['id']}",
                            "created_at": "2024-01-01T00:00:00.000Z",
                        }
                        for e in entries
                    ]
                }
            return {
                "object": "list",
                "data": [{"id": e["id"], "object": "model", "created": 0, "owned_by": e["provider"]} for e in entries],
            }

        @app.get("/dashboard")
        async def dashboard(request: Request) -> Any:
            return handle_dashboard(self, request)

        @app.get("/dashboard/{asset_path:path}")
        async def dashboard_asset(asset_path: str) -> Any:
            return handle_dashboard_asset(asset_path)

        @app.get("/api/status")
        async def api_status(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return handle_api_status(self)

        @app.get("/api/runners")
        async def api_runners(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_runners_snapshot(self)

        @app.get("/api/models")
        async def api_models(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_models_list(self)

        @app.post("/api/models/pull")
        async def api_models_pull(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_models_pull(self, request)

        @app.post("/api/models/download")
        async def api_models_download(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_models_download(self, request)

        @app.post("/api/models/convert")
        async def api_models_convert(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_models_convert(self, request)

        @app.post("/api/models/upload")
        async def api_models_upload(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_models_upload(self, request)

        @app.post("/api/runner/launch")
        async def api_runner_launch(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_runner_launch(self, request)

        @app.post("/api/runners/boot")
        async def api_runners_boot(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_runner_boot(self, request)

        @app.post("/api/runner/stop")
        async def api_runner_stop(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_runner_stop(self, request)

        @app.post("/api/models/download-url")
        async def api_models_download_url(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_models_download_url(self, request)

        @app.post("/api/models/register")
        async def api_models_register(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_models_register(self, request)

        @app.post("/api/worker/connect")
        async def api_worker_connect(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_worker_connect(self, request)

        @app.get("/api/setup")
        async def api_setup(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_api_setup(self, request)

        @app.post("/api/setup/install")
        async def api_setup_install(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_setup_install(self, request)

        @app.post("/api/setup/complete")
        async def api_setup_complete(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_setup_complete(self, request)

        @app.get("/api/providers")
        async def api_providers(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_providers_get(self, request)

        @app.post("/api/providers/key")
        async def api_providers_key(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_providers_key(self, request)

        @app.delete("/api/providers/key")
        async def api_providers_key_delete(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_providers_key_delete(self, request)

        @app.post("/api/providers/test")
        async def api_providers_test(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_providers_test(self, request)

        @app.post("/api/quit")
        async def api_quit(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            if self.on_quit is None:
                return JSONResponse(
                    oai_error(
                        400,
                        "quit is not available on this gateway (not started by `serve`)",
                        "quit_unavailable",
                    ),
                    status_code=400,
                )

            async def _run_quit() -> None:
                if self.on_quit is None:
                    return
                out = self.on_quit()
                if inspect.isawaitable(out):
                    await out

            asyncio.create_task(_run_quit())
            return JSONResponse({"ok": True, "note": "gateway is shutting down"})

        @app.get("/api/config")
        async def api_config_get(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return JSONResponse(sanitized_config(self.router))

        @app.post("/api/config")
        async def api_config_post(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_api_config(self, request)

        @app.get("/api/audit")
        async def api_audit(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return await handle_api_audit(self, request)

        @app.get("/api/events")
        async def api_events(request: Request) -> Any:
            if not self.authorized(request):
                return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
            return handle_api_events(self, request)

        @app.post("/v1/chat/completions")
        async def openai_chat(request: Request) -> Any:
            return await handle_openai_chat(self, request)

        @app.post("/v1/messages")
        async def anthropic_messages(request: Request) -> Any:
            return await handle_anthropic_messages(self, request)

        @app.api_route("/{full_path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
        async def not_found(request: Request) -> Any:
            if request.method == "OPTIONS":
                return JSONResponse("", status_code=204, headers=cors_headers_for(request.headers.get("origin")))
            return JSONResponse(
                oai_error(404, f"No route: {request.method} {request.url.path}", "not_found_error"),
                status_code=404,
            )

        return app

    def opts_for(
        self,
        target: TargetHint,
        temperature: float | None = None,
        max_tokens: int | None = None,
        on_token: Callable[[str], None] | None = None,
    ) -> ChatMessagesOptions:
        return ChatMessagesOptions(target=target, temperature=temperature, max_tokens=max_tokens, on_token=on_token)

    def authorized(self, request: Request) -> bool:
        token = self.auth_token
        if not token:
            return True
        key = request.headers.get("x-api-key")
        if key is not None and _tokens_equal(key, token):
            return True
        auth = request.headers.get("authorization")
        if auth:
            m = _BEARER_RE.match(auth)
            if m and _tokens_equal(m.group(1), token):
                return True
        return False

    def model_catalog(self) -> list[dict]:
        out: list[dict] = [{"id": "router", "provider": "router", "local": False}]
        if self.router.local and self.router.local.model_id:
            out.append({"id": self.router.local.model_id, "provider": "local", "local": True})
        for p in self.router.config.providers:
            if not p.enabled:
                continue
            for mdl in p.models:
                out.append({"id": mdl, "provider": p.name, "local": False})
            if p.default_model and p.default_model not in p.models:
                out.append({"id": p.default_model, "provider": p.name, "local": False})
        return out

    async def start(self) -> int:
        if self._server:
            return self._bound_port()
        if not self.auth_token and self.host not in _LOOPBACK_HOSTS:
            raise ValueError("auth_token is required when binding to a non-loopback address; pass --api-key")
        config = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            lifespan="off",
        )
        server = uvicorn.Server(config)
        self._server = server
        self._serve_task = asyncio.create_task(server.serve())
        while not server.started:
            await asyncio.sleep(0.01)
        return self._bound_port()

    async def close(self) -> None:
        server = self._server
        task = self._serve_task
        if server:
            server.should_exit = True
        if task:
            try:
                await asyncio.wait_for(task, timeout=10)
            except TimeoutError:
                task.cancel()
        self._server = None
        self._serve_task = None
        with contextlib.suppress(Exception):
            await self.runners.aclose()


__all__ = ["LlmGateway"]
