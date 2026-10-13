"""Control-plane endpoints — the Local Model Command Center backend.

Every runner operation the dashboard needs: unified snapshot (runners +
models + hardware + tasks + worker), ollama pulls, HuggingFace GGUF downloads,
unsloth conversions, browser uploads, and the smart-launch/stop that hot-swaps
the router's worker. Long ops run as background tasks with progress in the
ledger; the SPA polls the snapshot.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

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


async def handle_models_pull(gw: Any, request: Request) -> Any:
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    model = body.get("model")
    if not isinstance(model, str) or not model.strip():
        return JSONResponse(oai_error(400, "model is required"), status_code=400)
    asyncio.create_task(_rm(gw).pull_model(model.strip()))
    return JSONResponse({"ok": True, "task": "pull", "model": model.strip()})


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
            from outfall.core.runners.hardware import advise, probe

            hw = probe()
            st["advisory"] = advise(hw, candidate)
            st["hardware"] = hw.to_dict()
    return JSONResponse(st)


async def handle_setup_install(gw: Any, request: Request) -> Any:
    """Install a runner (ollama / llama.cpp / unsloth) on the host."""
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    provider = body.get("provider")
    if not isinstance(provider, str) or provider not in ("ollama", "llama.cpp", "unsloth"):
        return JSONResponse(oai_error(400, "provider must be ollama, llama.cpp, or unsloth"), status_code=400)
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
    out = await _rm(gw).launch(
        model.strip(),
        runner if isinstance(runner, str) else None,
        int(n_ctx) if isinstance(n_ctx, int) else None,
        int(n_gpu) if isinstance(n_gpu, int) else None,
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
    if not isinstance(runner, str) or runner not in ("ollama", "llama.cpp"):
        return JSONResponse(oai_error(400, "runner must be 'ollama' or 'llama.cpp'"), status_code=400)
    out = await _rm(gw).boot(runner)
    return JSONResponse(out, status_code=200 if out.get("ok") else 400)


async def handle_runner_daemon(gw: Any, request: Request) -> Any:
    """boot / stop / restart a runner daemon.

    `stop` kills a process other tools on this machine may be using, so it
    follows the same confirmation rule as provider removal: the UI must send
    `x-confirm-danger: true`, otherwise 409. Without that header a stray click
    (or a script replaying a request log) cannot take the daemon down.
    """
    ro = _read_only(gw)
    if ro:
        return ro
    body = await _body_json(request)
    if body is None:
        return JSONResponse(oai_error(400, "invalid request body"), status_code=400)
    runner = body.get("runner")
    action = body.get("action")
    if not isinstance(runner, str) or not isinstance(action, str):
        return JSONResponse(oai_error(400, "runner and action are required"), status_code=400)
    if action in ("stop", "restart") and request.headers.get("x-confirm-danger") != "true":
        return JSONResponse(
            oai_error(409, f"'{action}' stops the {runner} daemon — resend with x-confirm-danger: true"),
            status_code=409,
        )
    out = await _rm(gw).daemon(runner, action)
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
    runner = body.get("runner") or "ollama"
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
    """Tail the daemon log the runner wrote at boot.

    Read-only, so it works on a read-only gateway. Reading is also the
    diagnostic step for the common case: the daemon says it is running and
    requests hang, and the log is the only place the reason appears.
    """
    runner = request.query_params.get("runner") or "ollama"
    try:
        lines = int(request.query_params.get("lines") or 200)
    except ValueError:
        lines = 200
    if runner != "ollama":
        return JSONResponse({"runner": runner, "lines": [], "note": "no managed log for this runner"})
    return JSONResponse({"runner": "ollama", "lines": _rm(gw).ollama.tail_log(max(1, min(lines, 2000)))})


__all__ = [
    "handle_api_setup",
    "handle_models_convert",
    "handle_models_delete",
    "handle_models_download",
    "handle_models_download_url",
    "handle_models_list",
    "handle_models_pull",
    "handle_models_register",
    "handle_models_upload",
    "handle_runner_boot",
    "handle_runner_daemon",
    "handle_runner_launch",
    "handle_runner_log",
    "handle_runner_stop",
    "handle_runners_snapshot",
    "handle_setup_complete",
    "handle_setup_install",
    "handle_worker_connect",
]
