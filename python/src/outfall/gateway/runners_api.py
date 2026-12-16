"""Control-plane endpoints — the Local Model Command Center backend.

Every runner operation the dashboard needs: unified snapshot (runners +
models + hardware + tasks + worker), HuggingFace GGUF downloads,
unsloth conversions, browser uploads, and the smart-launch/stop that hot-swaps
the router's worker. Long ops run as background tasks with progress in the
ledger; the SPA polls the snapshot.
"""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any

import httpx
from fastapi import Request, UploadFile
from fastapi.responses import JSONResponse

from outfall.core.runners.llamacpp import validate_download_url
from outfall.core.runners.manager import RunnerManager
from outfall.gateway.util import oai_error

MAX_UPLOAD_BYTES = 40 * 1024 * 1024 * 1024  # 40 GB


def _rm(gw: Any) -> RunnerManager:
    return gw.runners  # type: ignore[no-any-return]


async def handle_runners_snapshot(gw: Any) -> Any:
    snap = await _rm(gw).snapshot_async()
    snap["readOnly"] = bool(gw.read_only)
    return JSONResponse(snap)


async def handle_models_list(gw: Any) -> Any:
    snap = await _rm(gw).snapshot_async()
    return JSONResponse({"models": snap["models"]})


def _read_only(gw: Any) -> JSONResponse | None:
    if gw.read_only:
        return JSONResponse(oai_error(403, "Runners are read-only on this gateway", "read_only_error"), status_code=403)
    return None


async def _body_json(request: Request) -> dict | None:
    try:
        body = json.loads(await request.body() or b"{}")
    except json.JSONDecodeError:
        return None
    return body if isinstance(body, dict) else None


async def handle_models_download(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    repo = body.get("repo")
    file = body.get("file")
    if not isinstance(repo, str) or not repo.strip() or not isinstance(file, str) or not file.strip():
        return JSONResponse(oai_error(400, "repo and file are required"), status_code=400)
    if "@" in repo or ".." in repo or ".." in file:
        return JSONResponse(oai_error(400, "invalid repo/file"), status_code=400)
    asyncio.create_task(_rm(gw).download_model(repo.strip("/"), file.strip("/")))
    return JSONResponse({"ok": True, "task": "download", "repo": repo, "file": file})


async def handle_models_convert(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    repo = body.get("repo")
    if not isinstance(repo, str) or not repo.strip():
        return JSONResponse(oai_error(400, "repo is required"), status_code=400)
    quant = str(body.get("quant") or "q4_k_m")
    asyncio.create_task(_rm(gw).convert_model(repo.strip("/"), quant))
    return JSONResponse({"ok": True, "task": "convert", "repo": repo, "quant": quant})


async def handle_models_upload(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    form = await request.form()
    raw_file = form.get("file")
    if not isinstance(raw_file, UploadFile) or not raw_file.filename:
        return JSONResponse(oai_error(400, "multipart field 'file' is required"), status_code=400)
    saved = _rm(gw).save_upload(raw_file.filename, raw_file.file)
    if saved is None:
        return JSONResponse(oai_error(500, "upload failed"), status_code=500)
    return JSONResponse({"ok": True, "model": saved})


async def handle_models_download_url(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    url = body.get("url")
    if not isinstance(url, str) or not url.strip():
        return JSONResponse(oai_error(400, "url is required"), status_code=400)
    url = url.strip()
    # Validate here as well as in the downloader, so an unsafe target is refused
    # with a reason the caller can read instead of failing silently in the
    # background. This endpoint is auth-gated but fetches server-side, which is
    # a request-forgery primitive without this check.
    refusal = validate_download_url(url)
    if refusal:
        return JSONResponse(oai_error(400, f"refusing to fetch URL: {refusal}", param="url"), status_code=400)
    asyncio.create_task(_rm(gw).download_model_url(url))
    return JSONResponse({"ok": True, "task": "download", "url": url})


async def handle_models_register(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    path = body.get("path")
    if not isinstance(path, str) or not path.strip():
        return JSONResponse(oai_error(400, "path is required"), status_code=400)
    out = _rm(gw).register_model_file(path.strip())
    return JSONResponse(out, status_code=200 if out.get("ok") else 400)


async def handle_worker_host(gw: Any) -> Any:
    """Which host the worker is on, and which models it could switch to.

    The host is identified by what answers, not by the config literal alone:
    `openai` is Ollama when `/api/tags` answers, vLLM when `/version` answers,
    and a generic OpenAI-compatible endpoint otherwise. Only Ollama can be
    pulled/switched through this endpoint; a vLLM host is fixed and lists the
    models it is serving.
    """
    local = gw.router.config.local
    provider = local.provider
    host = "llama.cpp" if provider == "completions" else "openai"
    models: list[str] = []
    switchable = False
    if provider == "openai" and local.base_url:
        root = local.base_url.rstrip("/")
        api_base = root
        if root.endswith("/v1"):
            root = root[: -len("/v1")]
        api_key = getattr(local, "api_key", None)
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
        try:
            async with httpx.AsyncClient(timeout=3, headers=headers) as client:
                try:
                    res = await client.get(f"{root}/api/tags")
                    if res.status_code == 200:
                        data = res.json()
                        models = [
                            str(m.get("name"))
                            for m in (data.get("models") or [])
                            if isinstance(m, dict) and m.get("name")
                        ]
                        host = "ollama"
                        switchable = True
                except Exception:
                    pass
                if host != "ollama":
                    try:
                        mres = await client.get(f"{api_base}/models")
                        if mres.status_code == 200:
                            data = mres.json()
                            models = [
                                str(m.get("id"))
                                for m in (data.get("data") or [])
                                if isinstance(m, dict) and m.get("id")
                            ]
                    except Exception:
                        models = []
                    try:
                        version = await client.get(f"{root}/version")
                        if version.status_code == 200:
                            meta = version.json()
                            if isinstance(meta, dict) and isinstance(meta.get("version"), str):
                                host = "vllm"
                    except Exception:
                        pass
        except Exception:
            pass
    elif provider == "completions":
        models = [str(m.get("id")) for m in _rm(gw).llamacpp.list_models() if m.get("id")]
    return JSONResponse(
        {
            "host": host,
            "provider": provider,
            "current": local.model_path,
            "models": models,
            "baseUrl": local.base_url,
            "switchable": switchable,
        }
    )


async def handle_worker_pull(gw: Any, request: Request) -> Any:
    """Ask the host to pull a model, in the background.

    A pull is minutes of downloading, so this returns accepted and the dashboard
    polls `/api/worker/host` until the model appears. Only the Ollama host can
    pull by name; llama.cpp GGUFs are downloaded through the models endpoints.
    """
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        return JSONResponse(oai_error(400, "model is required"), status_code=400)
    local = gw.router.config.local
    if local.provider != "openai" or not local.base_url:
        return JSONResponse(
            oai_error(400, "this worker host cannot pull models by name"), status_code=400
        )
    root = local.base_url.rstrip("/")
    if root.endswith("/v1"):
        root = root[: -len("/v1")]

    async def _pull() -> None:
        try:
            async with httpx.AsyncClient(timeout=None) as client, client.stream(
                "POST", f"{root}/api/pull", json={"model": model.strip(), "stream": True}
            ) as res:
                async for _line in res.aiter_lines():
                    pass
        except Exception as err:  # noqa: BLE001 — reported through the log, not a request
            print(f"[outfall] pull {model} failed: {err}", file=sys.stderr)

    asyncio.create_task(_pull())
    return JSONResponse({"ok": True, "started": model.strip()})


async def handle_worker_connect(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    base_url = body.get("baseUrl")
    model = body.get("model")
    api_key = body.get("apiKey")
    n_ctx = body.get("nCtx")
    if not isinstance(base_url, str) or not isinstance(model, str):
        return JSONResponse(oai_error(400, "baseUrl and model are required"), status_code=400)
    out = await _rm(gw).connect_endpoint(
        base_url.strip(),
        model.strip(),
        api_key if isinstance(api_key, str) else None,
        int(n_ctx) if isinstance(n_ctx, int) else None,
    )
    if out.get("ok"):
        # Picking a worker is a decision, not a temporary launch: persist it, or
        # the next restart silently reverts to whatever the file last said. The
        # generic launch paths still leave the file alone on purpose — this is
        # the one place a user *chose* the model.
        await gw.router.config.save()
    return JSONResponse(out, status_code=200 if out.get("ok") else 400)


async def handle_api_setup(gw: Any, request: Request | None = None) -> Any:
    """First-run wizard payload: provider detection + model catalogs."""
    st = await gw.setup.state()
    st["readOnly"] = bool(gw.read_only)
    # `?model=` lets the wizard preview viability for a model the user is
    # considering before committing to it.
    if request is not None:
        candidate = request.query_params.get("model")
        if candidate:
            from outfall.core.runners.hardware import advise, probe_async

            hw = await probe_async()
            st["advisory"] = advise(hw, candidate)
            st["hardware"] = hw.to_dict()
    return JSONResponse(st)


async def handle_setup_install(gw: Any, request: Request) -> Any:
    """Install a runner (llama.cpp / unsloth) on the host."""
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    provider = body.get("provider")
    if not isinstance(provider, str) or provider not in ("llama.cpp", "unsloth"):
        return JSONResponse(oai_error(400, "provider must be llama.cpp or unsloth"), status_code=400)
    # The installer downloads and runs a vendor script as this user. It is
    # reachable from the same control plane as config, so it gets the same
    # explicit confirmation — a cross-origin page must not be able to start it.
    if request.headers.get("x-confirm-danger") != "true":
        return JSONResponse(
            {
                "error": {
                    "message": "Installing a runner runs a vendor script on this machine. Confirm to apply.",
                    "type": "danger_zone_required",
                    "dangerous_changes": [f"installs the {provider} runner and its dependencies"],
                }
            },
            status_code=409,
        )
    asyncio.create_task(gw.setup.install(provider))
    return JSONResponse({"ok": True, "task": f"setup::{provider}", "provider": provider})


async def handle_setup_complete(gw: Any, request: Request) -> Any:
    """Record the first-run choice (or skip) so the wizard does not return."""
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    out = await gw.setup.complete(body.get("provider"), body.get("model"), bool(body.get("skipped")))
    return JSONResponse(out)


async def handle_runner_launch(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        return JSONResponse(oai_error(400, "model is required"), status_code=400)
    runner = body.get("runner")
    if runner is not None and not isinstance(runner, str):
        return JSONResponse(oai_error(400, "runner must be a string"), status_code=400)
    n_ctx = body.get("nCtx")
    n_gpu = body.get("nGpuLayers")
    tool_parser = body.get("toolParser")
    if tool_parser is not None and not isinstance(tool_parser, str):
        return JSONResponse(oai_error(400, "toolParser must be a string"), status_code=400)
    kv_dtype = body.get("kvDtype")
    if kv_dtype is not None and not isinstance(kv_dtype, str):
        return JSONResponse(oai_error(400, "kvDtype must be a string"), status_code=400)
    tensor_parallel = body.get("tensorParallel")
    if tensor_parallel is not None and (
        isinstance(tensor_parallel, bool) or not isinstance(tensor_parallel, int) or tensor_parallel < 1
    ):
        return JSONResponse(oai_error(400, "tensorParallel must be a positive integer"), status_code=400)
    extra: dict[str, Any] = {}
    if tool_parser is not None:
        extra["tool_parser"] = tool_parser
    if kv_dtype is not None:
        extra["kv_dtype"] = kv_dtype
    if tensor_parallel is not None:
        extra["tensor_parallel"] = tensor_parallel
    out = await _rm(gw).launch(
        model.strip(),
        runner if isinstance(runner, str) else None,
        int(n_ctx) if isinstance(n_ctx, int) else None,
        int(n_gpu) if isinstance(n_gpu, int) else None,
        **extra,
    )
    status = 200 if out.get("ok") else 400
    return JSONResponse(out, status_code=status)


async def handle_runner_stop(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    _ = request
    return JSONResponse(await _rm(gw).stop())


async def handle_runner_boot(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    runner = body.get("runner")
    if not isinstance(runner, str) or runner not in ("llama.cpp", "vllm"):
        return JSONResponse(oai_error(400, "runner must be 'vllm' or 'llama.cpp'"), status_code=400)
    out = await _rm(gw).boot(runner)
    return JSONResponse(out, status_code=200 if out.get("ok") else 400)


async def handle_runtime_acquire(gw: Any, request: Request) -> Any:
    """Get a `llama-server` this machine can run, and adopt it.

    Unknown fields are refused rather than dropped — the same rule the
    codespace endpoints follow, because a silently ignored `accelerator` would
    hand back a CPU build and look like success.
    """
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)

    allowed = {"accelerator", "build", "download"}
    unknown = sorted(set(body) - allowed)
    if unknown:
        return JSONResponse(
            oai_error(400, f"unknown field(s): {', '.join(unknown)}; allowed: {', '.join(sorted(allowed))}"),
            status_code=400,
        )

    accelerator = body.get("accelerator")
    if accelerator is not None and (
        not isinstance(accelerator, str) or accelerator not in ("cuda", "vulkan", "metal", "cpu")
    ):
        return JSONResponse(
            oai_error(400, "accelerator must be one of cuda, vulkan, metal, cpu"),
            status_code=400,
        )
    build = body.get("build")
    if build is not None and not isinstance(build, str):
        return JSONResponse(oai_error(400, "build must be a string"), status_code=400)
    download = body.get("download")
    if download is not None and not isinstance(download, bool):
        return JSONResponse(oai_error(400, "download must be a boolean"), status_code=400)

    out = await _rm(gw).acquire_runtime(body)
    return JSONResponse(out, status_code=200 if out.get("ok") else 400)


async def handle_models_delete(gw: Any, request: Request) -> Any:
    """Delete a downloaded model. Irreversible, so it is danger-confirmed."""
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    model = body.get("model")
    runner = body.get("runner") or "llama.cpp"
    if not isinstance(model, str) or not model.strip():
        return JSONResponse(oai_error(400, "model is required"), status_code=400)
    if request.headers.get("x-confirm-danger") != "true":
        return JSONResponse(
            oai_error(409, f"deleting '{model}' cannot be undone — resend with x-confirm-danger: true"),
            status_code=409,
        )
    out = await _rm(gw).delete_model(model.strip(), str(runner))
    return JSONResponse(out, status_code=200 if out.get("ok") else 400)


async def handle_runner_log(gw: Any, request: Request) -> Any:
    """Tail the log the managed `llama-server` wrote.

    Read-only, so it works on a read-only gateway. Reading is also the
    diagnostic step for the common case — the server says it is running and
    requests hang — and the log is the only place the reason appears. It
    survives the process: a server that died is exactly when this is wanted.
    """
    runner = request.query_params.get("runner") or "llama.cpp"
    try:
        lines = int(request.query_params.get("lines") or 200)
    except ValueError:
        lines = 200
    count = max(1, min(lines, 2000))
    if runner == "llama.cpp":
        return JSONResponse({"runner": "llama.cpp", "lines": _rm(gw).llamacpp.tail_log(count)})
    if runner == "vllm":
        vllm = getattr(_rm(gw), "vllm", None)
        return JSONResponse({"runner": "vllm", "lines": vllm.tail_log(count) if vllm is not None else []})
    return JSONResponse({"runner": runner, "lines": [], "note": "no managed log for this runner"})


# ---------------------------------------------------------------------------
# Codespace worker host — the four endpoints behind the "run the worker in the
# cloud" panel. Status and log are read-only; up/down are not.
# ---------------------------------------------------------------------------

#: Exact accepted fields. Unknown keys are refused rather than dropped: a
#: misspelled `modelUrl` silently training nothing is the kind of failure this
#: codebase refuses to have.
_CODESPACE_UP_KEYS: dict[str, type] = {
    "codespace": str,
    "repo": str,
    "machine": str,
    "idleTimeout": str,
    "modelUrl": str,
    "modelId": str,
    "llamaBuild": str,
    "llamaTarball": str,
    "nCtx": int,
    "remotePort": int,
    "localPort": int,
    "create": bool,
}


def _codespace_field_error(key: str, expected: type) -> str:
    if expected is bool:
        want = "a boolean"
    elif expected is int:
        want = "a positive integer"
    else:
        want = "a non-empty string"
    return f"'{key}' must be {want}"


async def handle_codespace_status(gw: Any) -> Any:
    """Live codespace inventory: `gh`, the codespaces it can see, the tunnel.

    Deliberately not part of the runners snapshot: this is a round trip to
    GitHub, and the snapshot is polled every couple of seconds.
    """
    out = await _rm(gw).codespace_status(fresh=True)
    out["readOnly"] = bool(gw.read_only)
    return JSONResponse(out)


async def handle_codespace_up(gw: Any, request: Request) -> Any:
    """Start (or reuse) a codespace worker host. Minutes, so: a task + ledger."""
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    unknown = sorted(set(body) - set(_CODESPACE_UP_KEYS))
    if unknown:
        allowed = ", ".join(sorted(_CODESPACE_UP_KEYS))
        return JSONResponse(
            oai_error(400, f"unknown field(s): {', '.join(unknown)} (allowed: {allowed})"),
            status_code=400,
        )
    for key, value in body.items():
        expected = _CODESPACE_UP_KEYS[key]
        if expected is bool:
            valid = type(value) is bool
        elif expected is int:
            valid = type(value) is int and value > 0
        else:
            valid = isinstance(value, str) and bool(value.strip())
        if not valid:
            return JSONResponse(oai_error(400, _codespace_field_error(key, expected)), status_code=400)
    if "modelUrl" in body and not body["modelUrl"].startswith(("http://", "https://")):
        return JSONResponse(oai_error(400, "modelUrl must be http:// or https://"), status_code=400)
    if "llamaTarball" in body and not body["llamaTarball"].startswith(("http://", "https://")):
        # The URL is fetched *inside* the codespace, so it is not a local path.
        return JSONResponse(oai_error(400, "llamaTarball must be http:// or https://"), status_code=400)
    asyncio.create_task(_rm(gw).codespace_up(body))
    return JSONResponse({"ok": True, "task": "codespace"})


async def handle_codespace_down(gw: Any, request: Request) -> Any:
    """Tear the tunnel down and, unless told otherwise, stop the codespace.

    Stopping is not destructive (the model stays in `$HOME` and the next `up`
    is a restart), so it needs no confirmation. Deleting does, and it is the
    only thing here that can lose the 2.4 GB that was downloaded.
    """
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    unknown = sorted(set(body) - {"stop", "delete"})
    if unknown:
        return JSONResponse(oai_error(400, f"unknown field(s): {', '.join(unknown)}"), status_code=400)
    for key in ("stop", "delete"):
        if key in body and type(body[key]) is not bool:
            return JSONResponse(oai_error(400, f"'{key}' must be a boolean"), status_code=400)
    if body.get("delete") and request.headers.get("x-confirm-danger") != "true":
        return JSONResponse(
            oai_error(409, "deleting the codespace cannot be undone — resend with x-confirm-danger: true"),
            status_code=409,
        )
    out = await _rm(gw).codespace_down(body)
    return JSONResponse(out, status_code=200 if out.get("ok") else 400)


async def handle_codespace_log(gw: Any, request: Request) -> Any:
    """The codespace's llama-server log plus the runner's own command trace."""
    try:
        lines = int(request.query_params.get("lines") or 120)
    except ValueError:
        lines = 120
    return JSONResponse(await _rm(gw).codespace_logs(max(1, min(lines, 2000))))


__all__ = [
    "handle_api_setup",
    "handle_codespace_down",
    "handle_codespace_log",
    "handle_codespace_status",
    "handle_codespace_up",
    "handle_models_convert",
    "handle_models_delete",
    "handle_models_download",
    "handle_models_download_url",
    "handle_models_list",
    "handle_models_register",
    "handle_models_upload",
    "handle_runner_boot",
    "handle_runner_launch",
    "handle_runner_log",
    "handle_runner_stop",
    "handle_runners_snapshot",
    "handle_setup_complete",
    "handle_setup_install",
    "handle_worker_connect",
]
