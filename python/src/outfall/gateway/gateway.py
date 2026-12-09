"""Port of `src/server/gateway.ts` — dual-protocol LLM gateway on FastAPI/uvicorn."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import inspect
import ipaddress
import os
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse

from outfall.core.router import ChatMessagesOptions, TargetHint
from outfall.providers.model_profiles import profile_for

from .anthropic import (
    ANTHROPIC_NOOP,
    ANTHROPIC_SUPPORTED,
    handle_anthropic_count_tokens,
    handle_anthropic_messages,
)
from .api import (
    handle_api_audit,
    handle_api_config,
    handle_api_connect,
    handle_api_crossings,
    handle_api_decisions,
    handle_api_events,
    handle_api_model_profiles,
    handle_api_status,
    handle_api_usage,
    handle_api_usage_reset,
    handle_dashboard,
    handle_dashboard_asset,
    sanitized_config,
)
from .openai import (
    IGNORED_FIELD_NOTES,
    NOOP_PARAMS,
    SUPPORTED_PARAMS,
    handle_openai_chat,
)
from .providers_api import (
    handle_providers_get,
    handle_providers_key,
    handle_providers_key_delete,
    handle_providers_models,
    handle_providers_test,
)
from .responses import RESPONSES_NOOP, RESPONSES_SUPPORTED, handle_responses
from .runners_api import (
    handle_api_setup,
    handle_codespace_down,
    handle_codespace_log,
    handle_codespace_status,
    handle_codespace_up,
    handle_models_convert,
    handle_models_delete,
    handle_models_download,
    handle_models_download_url,
    handle_models_list,
    handle_models_register,
    handle_models_upload,
    handle_runner_boot,
    handle_runner_launch,
    handle_runner_log,
    handle_runner_stop,
    handle_runners_snapshot,
    handle_runtime_acquire,
    handle_setup_complete,
    handle_setup_install,
    handle_worker_connect,
    handle_worker_host,
    handle_worker_pull,
)
from .util import anthropic_error, cors_headers_for, is_local_origin, oai_error, origin_hostname

_BEARER_RE = re.compile(r"^Bearer\s+(.+)$", re.IGNORECASE)
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
_WILDCARD_HOSTS = {"0.0.0.0", "::", ""}
_JSON_CONTENT_TYPES = {"application/json"}


def _host_only(value: str | None) -> str:
    """Lowercase hostname from a Host header, dropping an optional port."""
    if not value:
        return ""
    v = value.strip().lower()
    if v.startswith("["):
        end = v.find("]")
        return v[1:end] if end != -1 else v
    if ":" in v:
        name, _, port = v.rpartition(":")
        if port.isdigit():
            v = name
    return v.rstrip(".")


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


# Scopes. One token used to authorise everything at once — the dashboard's
# control plane and the LLM surface. That is fine on loopback and too coarse as
# soon as the gateway is reachable from a tailnet or LAN, where a key pasted
# into third-party code should not be able to edit config or quit the process.
SCOPE_LLM = "llm"
SCOPE_READ = "read"
SCOPE_CONTROL = "control"
FULL_SCOPES = frozenset({SCOPE_LLM, SCOPE_READ, SCOPE_CONTROL})


@dataclass(frozen=True)
class ApiKey:
    """A token with the scopes it may exercise.

    `llm` covers `/v1/*` (chat, models, capabilities). `read` covers GET
    `/api/*` (status, runners, models, audit, events). `control` covers
    everything that mutates: config, runner ops, provider keys, quit.
    """

    token: str
    scopes: frozenset[str] = FULL_SCOPES


# Routes reachable without a token. Everything else is gated by the auth
# middleware. The dashboard HTML is public because it contains no secrets and no
# data — every `/api/*` and `/v1/*` endpoint it calls still requires the token.
# `health` is a liveness probe.
PUBLIC_PATHS = (
    "/health",
    "/healthz",
    "/dashboard",
)

# Public by exact match, read methods only. The bare root lands a human on the
# dashboard instead of a JSON 401 that reads as "the gateway is down". It
# cannot live in PUBLIC_PATHS: the prefix match there would make every path
# public. GET/HEAD only, so a future POST / never inherits the exemption.
PUBLIC_LANDING = ("/",)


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
        api_keys: list[ApiKey] | None = None,
    ) -> None:
        self.router = router
        self.port = port
        self.host = host
        self.auth_token = auth_token
        # `auth_token` is the shorthand for a full-scope key (back-compat with
        # every existing serve invocation and test); `api_keys` adds scoped
        # ones on top.
        self.api_keys: list[ApiKey] = list(api_keys or [])
        if auth_token:
            self.api_keys.insert(0, ApiKey(auth_token, FULL_SCOPES))
        self.read_only = read_only
        self.on_quit = on_quit
        self._server: uvicorn.Server | None = None
        self._serve_task: asyncio.Task | None = None
        self._listen_socket: socket.socket | None = None
        # Host allow-list: loopback names plus this machine's own names. A
        # browser page on another origin cannot choose the Host header, so
        # rejecting anything else stops DNS rebinding from reaching the
        # control plane even when no token is configured.
        self._allowed_hosts: set[str] = set(_LOOPBACK_HOSTS) | {"testserver"}
        configured = _host_only(host)
        if configured not in _WILDCARD_HOSTS:
            self._allowed_hosts.add(configured)
        for name in (socket.gethostname(), socket.getfqdn()):
            name = _host_only(name)
            if name:
                self._allowed_hosts.add(name)
        # A reverse proxy or tunnel fronts the gateway under a public name, and
        # the browser sends that name in both Host and Origin. The operator
        # names it explicitly here; nothing is wildcarded, so DNS rebinding
        # still has no host it can use unless it is one of these names.
        for name in os.environ.get("OUTFALL_ALLOWED_HOSTS", "").replace(";", ",").split(","):
            name = _host_only(name)
            if name:
                self._allowed_hosts.add(name)
        if configured in _WILDCARD_HOSTS:
            with contextlib.suppress(OSError):
                self._allowed_hosts.update(
                    address.lower() for address in socket.gethostbyname_ex(socket.gethostname())[2]
                )
        from outfall.core.runners.manager import RunnerManager

        # Persist the runner task ledger so a restart does not silently vaporise
        # an in-flight multi-GB download — it shows as `interrupted` instead.
        self.runners = RunnerManager(
            router,
            state_path=os.environ.get("OUTFALL_TASKS_PATH") or "~/.outfall/runner-tasks.json",
        )
        from outfall.core.runners.setup import SetupManager

        self.setup = SetupManager(self.runners)
        self.app = self._build_app()

    @property
    def url(self) -> str:
        p = self._bound_port()
        return f"http://{self.host}:{p}"

    def _bind_listen_socket(self) -> socket.socket:
        """Bind before uvicorn starts.

        uvicorn calls `sys.exit()` when its bind fails, and asyncio re-raises
        `SystemExit` from a task into the loop, so a `try/except` around
        `server.serve()` cannot catch it. Binding here keeps a busy port a
        normal exception and removes the race between a preflight check and
        the server's own bind. `port=0` also resolves here, so the returned
        socket is the source of truth for the bound port.
        """
        infos = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM, flags=socket.AI_PASSIVE)
        if not infos:
            raise RuntimeError(f"gateway could not resolve {self.host}")
        family, socktype, proto, _, address = infos[0]
        sock = socket.socket(family, socktype, proto)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(address)
            sock.listen(2048)
            sock.setblocking(False)
        except OSError as exc:
            sock.close()
            raise RuntimeError(f"gateway could not bind {self.host}:{self.port}: {exc}") from exc
        return sock

    def _bound_port(self) -> int:
        if self._server and self._server.servers and self._server.servers[0].sockets:
            sock = self._server.servers[0].sockets[0]
            return int(sock.getsockname()[1])
        if self._listen_socket is not None:
            return int(self._listen_socket.getsockname()[1])
        return self.port

    def _host_allowed(self, header: str | None) -> bool:
        host = _host_only(header)
        if host in self._allowed_hosts:
            return True
        # A wildcard bind is an explicit "serve on every interface" choice.
        # Accept the IP literal the client used, even when this host's name
        # resolves only to 127.0.1.1 (common on Linux) or the LAN address is
        # not in DNS. DNS names stay restricted: that is what blocks rebinding.
        return self.host in _WILDCARD_HOSTS and _is_ip_literal(host)

    def _origin_allowed(self, origin: str | None, request: Request) -> bool:
        """Reject cross-origin writes from a page this gateway did not serve.

        CORS only stops a page from *reading* the response; the browser still
        sends a simple cross-origin POST. Comparing Origin to the (already
        validated) Host is what closes that, and it leaves same-origin LAN
        dashboards working.
        """
        if not origin:
            return True
        if is_local_origin(origin):
            return True
        host = origin_hostname(origin)
        if host is None:
            return False
        return host == _host_only(request.headers.get("host")) or host in self._allowed_hosts

    def _content_type_ok(self, request: Request) -> bool:
        """Mutating API calls must be JSON (or the upload endpoint's form).

        A browser cannot send `application/json` cross-origin without a
        preflight, and the preflight already fails, so this alone stops the
        `text/plain` CSRF trick. It also makes a mis-typed client fail loudly
        instead of being parsed by a handler that assumes JSON.
        """
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return True
        path = request.url.path
        if not (path.startswith("/api/") or path.startswith("/v1/")):
            return True
        main = (request.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
        if path == "/api/models/upload":
            return main in ("multipart/form-data", "")
        if main in _JSON_CONTENT_TYPES or main.endswith("+json"):
            return True
        if not main:
            # A body-less DELETE is legitimate; the handler answers 400.
            return request.headers.get("content-length") in (None, "0")
        return False

    def _build_app(self) -> FastAPI:
        app = FastAPI(title="outfall", docs_url=None, redoc_url=None, openapi_url=None)

        @app.middleware("http")
        async def _cors(request: Request, call_next: Callable) -> Any:
            response = await call_next(request)
            for k, v in cors_headers_for(request.headers.get("origin")).items():
                response.headers.setdefault(k, v)
            return response

        # Single auth gate. Previously every route repeated the same three-line
        # guard, which meant a new route that forgot it was silently public.
        # Anything not in PUBLIC_PATHS must present the token; there is no
        # per-route opt-out, so forgetting is not possible.
        #
        # Scopes are enforced here too: `llm` for /v1/*, `read` for GET /api/*,
        # `control` for everything mutating. A scoped key that reaches for
        # something outside its surface gets 403 — the token is valid, the
        # request is not.
        @app.middleware("http")
        async def _auth(request: Request, call_next: Callable) -> Any:
            path = request.url.path
            if not self._host_allowed(request.headers.get("host")):
                return JSONResponse(
                    oai_error(403, "Invalid Host header — this gateway only answers its own names", "forbidden"),
                    status_code=403,
                )
            origin = request.headers.get("origin")
            if origin and not self._origin_allowed(origin, request):
                return JSONResponse(
                    oai_error(403, "Cross-origin requests are not allowed", "forbidden"),
                    status_code=403,
                )
            # The bare root is a human landing spot, not an API surface — see
            # PUBLIC_LANDING. Opening `http://host:8787/` (or the tailnet name
            # with no path) used to answer a JSON 401, which reads as "the
            # gateway is down". Everything else stays gated.
            landing = path in PUBLIC_LANDING and request.method in ("GET", "HEAD")
            gated = not landing and not any(path == p or path.startswith(p) for p in PUBLIC_PATHS)
            if gated:
                scopes = self.scopes_for(request)
                anthropic_style = "x-api-key" in request.headers
                if scopes is None:
                    # Answer in the caller's dialect: a client using x-api-key
                    # expects Anthropic's error shape.
                    if anthropic_style:
                        return JSONResponse(
                            anthropic_error(401, "Invalid API key provided", "authentication_error"),
                            status_code=401,
                        )
                    return JSONResponse(
                        oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401
                    )
                needed = self._required_scope(request)
                if needed is not None and needed not in scopes:
                    msg = f"This key lacks the '{needed}' scope required for {request.method} {path}"
                    if anthropic_style:
                        return JSONResponse(
                            anthropic_error(403, msg, "permission_error"),
                            status_code=403,
                        )
                    return JSONResponse(oai_error(403, msg, "permission_error"), status_code=403)
                if not self._content_type_ok(request):
                    return JSONResponse(
                        oai_error(
                            415,
                            "Content-Type must be application/json for this endpoint",
                            "unsupported_media_type",
                        ),
                        status_code=415,
                    )
            return await call_next(request)

        @app.get("/health")
        async def health() -> Any:
            return {"ok": True, "service": "outfall"}

        @app.get("/healthz")
        async def healthz() -> Any:
            return {"ok": True, "service": "outfall"}

        @app.get("/")
        async def root(request: Request) -> Any:
            """Land a bare-host visit on the dashboard.

            The query string rides along, so the one-link login
            (`http://host:8787/?token=…`) still authenticates after the hop.
            """
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(url=f"/dashboard{query}", status_code=307)

        @app.get("/v1/capabilities")
        async def capabilities(request: Request) -> Any:
            """Machine-readable contract for an external agent harness.

            A harness that speaks OpenAI will otherwise assume the full schema —
            tools, stop sequences, seed — and discover the gaps only as silently
            wrong behaviour. This states exactly what the router honours, and
            where the privacy gate sits, so an adapter can be written against
            the real surface instead of a guess.
            """
            return {
                "service": "outfall",
                "role": "privacy-gated router",
                "chat_completions": {
                    "path": "/v1/chat/completions",
                    "protocols": ["openai", "anthropic"],
                    "streaming": True,
                    "supports": sorted(SUPPORTED_PARAMS),
                    "rejects_unknown_params": True,
                    "unsupported": dict(sorted(IGNORED_FIELD_NOTES.items())),
                    "accepted_noop": dict(sorted(NOOP_PARAMS.items())),
                },
                "tools": {
                    "supported": True,
                    "path": "/v1/chat/completions (OpenAI tools) and /v1/messages "
                    "(Anthropic tool_use/tool_result); both relay, neither executes",
                    "relay": "tool definitions are forwarded to the local worker and its tool calls "
                    "are relayed back verbatim; the router executes nothing",
                    "route": "tool turns always run locally. The harness conversation is the "
                    "private task, so there is no worker-authored handover to send; an explicit "
                    "remote target on a tool turn is rejected with 400",
                    "history": "assistant.tool_calls / assistant tool_use and role 'tool' / "
                    "tool_result messages are preserved and paired for the local worker",
                    "system_prompt": "the harness's system/developer prompt is kept as a bounded "
                    "caller-context excerpt, while Outfall's worker prompt supplies identity. "
                    "The worker also gets a deterministic current-state block: goal, current "
                    "request, tool progress, last result and working directory when stated",
                    "context": "large tool results are head/tailed and old turns are dropped in "
                    "call/result groups to fit local.nCtx; schemas are compacted and, only if "
                    "still too large, narrowed by a stable relevance score. Counts ride in "
                    "`outfall.context`; the live request is never truncated — it is a 400 if it "
                    "alone does not fit",
                    "choice": "tool_choice auto/none/required/named is passed to the worker "
                    "and reflected in its state; the completion host enforces required/named "
                    "with its grammar. parallel_tool_calls:false caps a completion-host turn "
                    "at one call and directs a chat-shaped host to one",
                },
                "responses": {
                    "path": "/v1/responses",
                    "streaming": True,
                    "supports": sorted(RESPONSES_SUPPORTED),
                    "rejects_unknown_params": True,
                    "accepted_noop": dict(sorted(RESPONSES_NOOP.items())),
                    "tools": "function tools are relayed; OpenAI-hosted tools (web search, "
                    "file search, code interpreter, computer use, hosted MCP) cannot be "
                    "executed by this router and are reported in outfall.ignoredTools + "
                    "x-outfall-ignored-tools. Responses custom tools (Codex apply_patch) are "
                    "exposed to the worker as a one-string function and returned as "
                    "custom_tool_call items",
                    "state": "stateless: store is always false; previous_response_id is "
                    "accepted but ignored, so send the full input on every turn",
                },
                "anthropic_messages": {
                    "path": "/v1/messages",
                    "streaming": True,
                    "supports": sorted(ANTHROPIC_SUPPORTED),
                    "rejects_unknown_params": True,
                    "accepted_noop": dict(sorted(ANTHROPIC_NOOP.items())),
                    "tools": "Anthropic tools / tool_use / tool_result are converted to the "
                    "internal relay shape; worker calls return as tool_use content blocks "
                    "(streamed as input_json_delta) and the harness executes them",
                    "stop_sequences": "applied to local worker generation; never forwarded on "
                    "a delegated prose turn, where the outbound payload is the worker-authored "
                    "brief. Tool turns are local, so they always apply",
                    "count_tokens": "/v1/messages/count_tokens returns the router's advisory "
                    "~4-chars-per-token estimate; it makes no model call and is not the hard "
                    "context check",
                },
                "handover": {
                    "policy": "the local worker holds the task and authors the only content "
                    "that may cross: a DELEGATE brief. No brief means no crossing — there is no "
                    "fallback to the conversation",
                    "guard": "empty, whole-task and over-long briefs (4,000 chars) are refused; "
                    "attachments are capped at 25% of the private context",
                    "record": "every crossing writes a prepared record with the exact payload "
                    "before the provider call; an unwritable record blocks the crossing",
                    "ledger": "GET /api/crossings (auth required) or `outfall crossings`",
                },
                "private": {
                    "marker": "x-outfall-private: true header and/or {\"outfall\": "
                    "{\"private\": true}} body",
                    "effect": "no sanitizer, no teacher, no provider — the task stays local "
                    "even if the worker fails or a specialist is available",
                    "config": "privacy.defaultPrivate marks every request private",
                },
                "wire_notes": {
                    "store": "always false — outfall persists no completion; `store: true` is rejected",
                    "stream_options": {
                        "include_usage": "always honoured; usage rides the final chunk"
                    },
                    "stop": "applied to local worker generation. It is not forwarded on a "
                    "delegated prose turn: a caller's stop text is not part of the "
                    "worker-authored brief and must not cross the privacy boundary unrecorded. "
                    "Tool turns are local, so their stop sequences always apply",
                    "seed": "forwarded where the wire supports it; determinism is the "
                    "runtime's, not a router guarantee",
                    "response_format": '{"type":"text"} is accepted as a no-op; '
                    '{"type":"json_object"} and json_schema are refused because the worker '
                    "does not guarantee structured output",
                },
                "models": {
                    "router": "worker-first: the local worker answers what it can, "
                    "escalates the rest through the privacy gate. In an agentic turn "
                    "(tools present) the turn runs locally: the harness conversation is "
                    "the private task, so there is no worker-authored handover to send",
                    "local": "force the local worker only; never delegates, even when a "
                    "tool turn is stuck (it gets a nudge, not a hidden plan)",
                    "provider/model": "force one remote provider for a prose turn, still "
                    "privacy-gated; a remote target on a tools turn is rejected with 400",
                },
                "privacy": {
                    "redaction": "deterministic — detect, redact, rescan, block if still critical",
                    "applies_to": "every outbound delegation and teacher ask; the gate runs "
                    "whenever privacy.enabled is true — legacyDelegation no longer bypasses it",
                    "audit": "append-only JSONL of every outbound call",
                },
                "auth": ["Authorization: Bearer <token>", "x-api-key: <token>"],
            }

        @app.get("/v1/models")
        async def models(request: Request) -> Any:
            anthropic_style = "x-api-key" in request.headers
            entries = self.model_catalog()

            def profile_fields(entry: dict) -> dict:
                if "strengths" not in entry:
                    return {}
                return {"strengths": entry["strengths"], "weaknesses": entry["weaknesses"]}

            if anthropic_style:
                return {
                    "data": [
                        {
                            "type": "model",
                            "id": e["id"],
                            "display_name": f"{e['provider']} / {e['id']}",
                            "created_at": "2024-01-01T00:00:00.000Z",
                            **profile_fields(e),
                        }
                        for e in entries
                    ]
                }
            return {
                "object": "list",
                "data": [
                    {
                        "id": e["id"],
                        "object": "model",
                        "created": 0,
                        "owned_by": e["provider"],
                        **profile_fields(e),
                    }
                    for e in entries
                ],
            }

        @app.get("/dashboard")
        async def dashboard(request: Request) -> Any:
            return handle_dashboard(self, request)

        @app.get("/dashboard/{asset_path:path}")
        async def dashboard_asset(asset_path: str) -> Any:
            return handle_dashboard_asset(asset_path)

        @app.get("/api/status")
        async def api_status(request: Request) -> Any:
            return await handle_api_status(self)

        @app.get("/api/runners")
        async def api_runners(request: Request) -> Any:
            return await handle_runners_snapshot(self)

        @app.get("/api/models")
        async def api_models(request: Request) -> Any:
            return await handle_models_list(self)

        @app.post("/api/models/download")
        async def api_models_download(request: Request) -> Any:
            return await handle_models_download(self, request)

        @app.post("/api/models/convert")
        async def api_models_convert(request: Request) -> Any:
            return await handle_models_convert(self, request)

        @app.post("/api/models/upload")
        async def api_models_upload(request: Request) -> Any:
            return await handle_models_upload(self, request)

        @app.post("/api/runner/launch")
        async def api_runner_launch(request: Request) -> Any:
            return await handle_runner_launch(self, request)

        @app.post("/api/runners/boot")
        async def api_runners_boot(request: Request) -> Any:
            return await handle_runner_boot(self, request)

        @app.post("/api/runtime/acquire")
        async def api_runtime_acquire(request: Request) -> Any:
            return await handle_runtime_acquire(self, request)

        @app.post("/api/runner/stop")
        async def api_runner_stop(request: Request) -> Any:
            return await handle_runner_stop(self, request)

        @app.get("/api/runners/log")
        async def api_runners_log(request: Request) -> Any:
            return await handle_runner_log(self, request)

        @app.post("/api/models/delete")
        async def api_models_delete(request: Request) -> Any:
            return await handle_models_delete(self, request)

        @app.post("/api/models/download-url")
        async def api_models_download_url(request: Request) -> Any:
            return await handle_models_download_url(self, request)

        @app.post("/api/models/register")
        async def api_models_register(request: Request) -> Any:
            return await handle_models_register(self, request)

        @app.post("/api/worker/connect")
        async def api_worker_connect(request: Request) -> Any:
            return await handle_worker_connect(self, request)

        @app.get("/api/worker/host")
        async def api_worker_host() -> Any:
            return await handle_worker_host(self)

        @app.post("/api/worker/pull")
        async def api_worker_pull(request: Request) -> Any:
            return await handle_worker_pull(self, request)

        @app.get("/api/codespace")
        async def api_codespace(request: Request) -> Any:
            return await handle_codespace_status(self)

        @app.post("/api/codespace/up")
        async def api_codespace_up(request: Request) -> Any:
            return await handle_codespace_up(self, request)

        @app.post("/api/codespace/down")
        async def api_codespace_down(request: Request) -> Any:
            return await handle_codespace_down(self, request)

        @app.get("/api/codespace/log")
        async def api_codespace_log(request: Request) -> Any:
            return await handle_codespace_log(self, request)

        @app.get("/api/setup")
        async def api_setup(request: Request) -> Any:
            return await handle_api_setup(self, request)

        @app.post("/api/setup/install")
        async def api_setup_install(request: Request) -> Any:
            return await handle_setup_install(self, request)

        @app.post("/api/setup/complete")
        async def api_setup_complete(request: Request) -> Any:
            return await handle_setup_complete(self, request)

        @app.get("/api/providers")
        async def api_providers(request: Request) -> Any:
            return await handle_providers_get(self, request)

        @app.post("/api/providers/key")
        async def api_providers_key(request: Request) -> Any:
            return await handle_providers_key(self, request)

        @app.delete("/api/providers/key")
        async def api_providers_key_delete(request: Request) -> Any:
            return await handle_providers_key_delete(self, request)

        @app.post("/api/providers/models")
        async def api_providers_models(request: Request) -> Any:
            return await handle_providers_models(self, request)

        @app.post("/api/providers/test")
        async def api_providers_test(request: Request) -> Any:
            return await handle_providers_test(self, request)

        @app.post("/api/quit")
        async def api_quit(request: Request) -> Any:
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
            return JSONResponse(sanitized_config(self.router))

        @app.post("/api/config")
        async def api_config_post(request: Request) -> Any:
            return await handle_api_config(self, request)

        @app.get("/api/audit")
        async def api_audit(request: Request) -> Any:
            return await handle_api_audit(self, request)

        @app.get("/api/usage")
        async def api_usage(request: Request) -> Any:
            return handle_api_usage(self, request)

        @app.get("/api/model-profiles")
        async def api_model_profiles() -> Any:
            return handle_api_model_profiles(self)

        @app.post("/api/usage/reset")
        async def api_usage_reset(request: Request) -> Any:
            return await handle_api_usage_reset(self, request)

        @app.get("/api/connect")
        async def api_connect() -> Any:
            return handle_api_connect(self)

        @app.get("/api/decisions")
        async def api_decisions(request: Request) -> Any:
            return await handle_api_decisions(self, request)

        @app.get("/api/crossings")
        async def api_crossings(request: Request) -> Any:
            return await handle_api_crossings(self, request)

        @app.get("/api/events")
        async def api_events(request: Request) -> Any:
            return handle_api_events(self, request)

        @app.post("/v1/chat/completions")
        async def openai_chat(request: Request) -> Any:
            return await handle_openai_chat(self, request)

        @app.post("/v1/responses")
        async def openai_responses(request: Request) -> Any:
            return await handle_responses(self, request)

        @app.post("/v1/messages")
        async def anthropic_messages(request: Request) -> Any:
            return await handle_anthropic_messages(self, request)

        @app.post("/v1/messages/count_tokens")
        async def anthropic_count_tokens(request: Request) -> Any:
            return await handle_anthropic_count_tokens(self, request)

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
        top_p: float | None = None,
        top_k: int | None = None,
        stop: list[str] | None = None,
        seed: int | None = None,
        on_token: Callable[[str], None] | None = None,
        tools: list[dict[str, Any]] | None = None,
        tool_choice: Any = None,
        parallel_tool_calls: bool | None = None,
        private: bool = False,
    ) -> ChatMessagesOptions:
        return ChatMessagesOptions(
            target=target,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
            top_k=top_k,
            stop=stop,
            seed=seed,
            on_token=on_token,
            tools=tools,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            private=private,
        )

    def authorized(self, request: Request) -> bool:
        """Back-compat helper: does any configured key authenticate this request?"""
        return self.scopes_for(request) is not None

    def scopes_for(self, request: Request) -> frozenset[str] | None:
        """The scopes of the key on this request, or None when it has none.

        No keys configured means auth is off entirely (loopback-only binding is
        enforced in `start()`), so every scope is granted.
        """
        if not self.api_keys:
            return FULL_SCOPES
        candidates: list[str] = []
        key = request.headers.get("x-api-key")
        if key is not None:
            candidates.append(key)
        auth = request.headers.get("authorization")
        if auth:
            m = _BEARER_RE.match(auth)
            if m:
                candidates.append(m.group(1))
        for api_key in self.api_keys:
            for candidate in candidates:
                if _tokens_equal(candidate, api_key.token):
                    return api_key.scopes
        return None

    def _required_scope(self, request: Request) -> str | None:
        """Which scope this request needs, or None when none is required."""
        path = request.url.path
        if path.startswith("/v1/"):
            return SCOPE_LLM
        if path.startswith("/api/"):
            return SCOPE_READ if request.method in ("GET", "HEAD") else SCOPE_CONTROL
        return None

    def model_catalog(self) -> list[dict]:
        out: list[dict] = [{"id": "router", "provider": "router", "local": False}]
        out.append({"id": "guide", "provider": "outfall", "local": False})
        if self.router.local and self.router.local.model_id:
            out.append({"id": self.router.local.model_id, "provider": "local", "local": True})
        for p in self.router.config.providers:
            if not p.enabled:
                continue
            for mdl in p.models:
                out.append({"id": mdl, "provider": p.name, "local": False})
            if p.default_model and p.default_model not in p.models:
                out.append({"id": p.default_model, "provider": p.name, "local": False})
        # First occurrence wins: the capability ids come first, so a worker or
        # provider literally named `guide` cannot duplicate it in the catalog.
        seen: set[str] = set()
        unique: list[dict] = []
        for entry in out:
            if entry["id"] in seen:
                continue
            seen.add(entry["id"])
            unique.append(entry)
        out = unique
        for entry in out:
            profile = profile_for(str(entry["id"]))
            if profile is not None:
                entry["strengths"] = list(profile.strengths)
                entry["weaknesses"] = list(profile.weaknesses)
        return out

    async def start(self) -> int:
        if self._server:
            return self._bound_port()
        if not self.api_keys and self.host not in _LOOPBACK_HOSTS:
            raise ValueError("auth_token is required when binding to a non-loopback address; pass --api-key")
        listen_socket = self._bind_listen_socket()
        self._listen_socket = listen_socket
        config = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            lifespan="off",
        )
        server = uvicorn.Server(config)
        self._server = server
        task = asyncio.create_task(server.serve(sockets=[listen_socket]))
        self._serve_task = task
        while not server.started:
            if task.done():
                # uvicorn logs a bind failure and exits its task. Without this
                # check the loop below waits forever and `outfall serve` hangs
                # instead of telling the user the port is taken.
                exc = None if task.cancelled() else task.exception()
                self._server = None
                self._serve_task = None
                if self._listen_socket is not None:
                    self._listen_socket.close()
                    self._listen_socket = None
                raise RuntimeError(f"gateway could not bind {self.host}:{self.port}") from exc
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
        if self._listen_socket is not None:
            self._listen_socket.close()
            self._listen_socket = None
        with contextlib.suppress(Exception):
            await self.runners.aclose()


__all__ = ["LlmGateway"]
