"""`outfall connect pi` — write the Outfall provider into pi's `models.json`.

`pi` (https://pi.dev) is a terminal coding agent that can drive any
OpenAI-compatible endpoint as a *provider*. Outfall needs no adapter, only a
provider block — but hand-writing that block is where an integration goes wrong:
the base URL must end in `/v1`, the key needs `authHeader: true`, and pi's
defaults send `store`, `developer` roles, `reasoning_effort` and
`stream_options`, all of which the router **rejects with a 400 rather than
dropping** (`docs/HARNESS-INTEGRATION.md` §3). The compat flags below are the
measured set that keeps pi's request inside the honoured surface.

The document is merged, never replaced: `models.json` also holds every other
provider the user configured. It contains an API key, so it is written through
`core/secure_io.write_private` (atomic, owner-only, 0600).
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from outfall.core.config import ConfigManager
from outfall.core.secure_io import SECRET_FILE_MODE, write_private

PI_PROVIDER_ID = "outfall"
PI_SCHEMA = "https://pi.dev/schemas/models.schema.json"
PI_AGENT_DIR_ENV = "PI_CODING_AGENT_DIR"
PI_DEFAULT_AGENT_DIR = "~/.pi/agent"
DEFAULT_GATEWAY_URL = "http://127.0.0.1:8787"

#: pi clamps `max_tokens` to `contextWindow - estimated prompt - CONTEXT_SAFETY`
#: (`clampMaxTokensToContext` in pi-ai, `CONTEXT_SAFETY_TOKENS = 4096`). An
#: exactly-honest window therefore makes pi ask for **1** output token on a task
#: near the worker's limit — and the router carries that cap to the remote, so
#: the specialist answers in one token. The headroom covers pi's safety reserve
#: *and* the output budget we ask it for (4096 + 4096), so a full-length answer
#: survives the clamp. It is pi's budgeting room only: the router still refuses
#: a turn that does not fit `local.nCtx` with a 400 that names both numbers,
#: rather than letting the runtime truncate the prompt.
PI_CONTEXT_HEADROOM = 8192

#: pi's *own* prompt is part of the same budget: a coding session includes the
#: project's AGENTS.md/CLAUDE.md, the tool schemas and the model documentation.
#: That prompt can be larger than the worker's whole window, and Outfall drops
#: the harness system prompt before the worker sees it — so a 12K window can
#: still clamp `max_tokens` to 1 even though the worker prompt is a few hundred
#: tokens. The window is only pi's budgeting hint; keep it large enough that the
#: project prompt cannot eat the answer. The router remains the real ceiling.
PI_MIN_WINDOW = 32768

#: pi reads these compat switches per provider.
#:
#: `developer` is now mapped to `system` and kept as bounded caller context, and
#: `stream_options.include_usage` is honoured — so those two stay on. The rest
#: would be a 400: `store: true` is refused (only false is accepted),
#: `reasoning_effort` is not honoured, and pi's `max_tokens` field is the
#: supported spelling.
PI_COMPAT: dict[str, Any] = {
    "supportsStore": False,
    "supportsDeveloperRole": True,
    "supportsReasoningEffort": False,
    "supportsUsageInStreaming": True,
    "maxTokensField": "max_tokens",
    "supportsFinishReason": True,
}

USAGE = """Usage:
  outfall connect pi [options]

Writes (or updates) the `outfall` provider in pi's models.json, keeping every
other provider in the file. Options:

  --url URL            Gateway base URL (default http://127.0.0.1:8787)
  --api-key KEY        Literal key to store in the file
  --api-key-env VAR    Store "$VAR" instead, so the key stays in the environment
  --model ID           Model id to expose (repeatable; default: router)
  --context N          Worker context window (default: local.nCtx). pi is told
                       max(N + 8192, 32768): it reserves 4096 for safety and
                       clamps the output to what it thinks is left, and its own
                       project prompt must not eat the answer.
  --pi-window N        Override the context window advertised to pi.
  --max-tokens N       Output cap pi should ask for
                       (default: min(4096, max(1024, nCtx)))
  --pi-config PATH     models.json path (default $PI_CODING_AGENT_DIR/models.json)
  --print              Print the merged document; write nothing
  --no-backup          Skip the timestamped backup of an existing models.json
"""


class PiConfigError(Exception):
    """pi's config cannot be read or written without losing something."""


def pi_agent_dir(env: Mapping[str, str] | None = None) -> Path:
    """Where pi keeps its per-user state, honouring its own env override."""
    source = os.environ if env is None else env
    raw = source.get(PI_AGENT_DIR_ENV) or PI_DEFAULT_AGENT_DIR
    return Path(os.path.expanduser(raw))


def pi_models_path(env: Mapping[str, str] | None = None) -> Path:
    return pi_agent_dir(env) / "models.json"


def normalise_base_url(url: str) -> str:
    """pi appends `/chat/completions` to `baseUrl`; the `/v1` must be there."""
    base = url.strip().rstrip("/")
    if not base:
        raise PiConfigError("the gateway URL is empty")
    if not base.endswith("/v1"):
        base = f"{base}/v1"
    return base


def pi_window_for(context_window: int) -> int:
    """The context window advertised to pi for a worker of this size."""
    return max(context_window + PI_CONTEXT_HEADROOM, PI_MIN_WINDOW)


def provider_block(
    *,
    base_url: str,
    api_key: str | None = None,
    api_key_env: str | None = None,
    models: Sequence[str] = ("router",),
    context_window: int,
    max_tokens: int,
    pi_window: int | None = None,
) -> dict[str, Any]:
    """The provider entry pi needs to reach the router."""
    if not api_key and not api_key_env:
        raise PiConfigError("a provider block needs an API key or an env reference")
    ids = list(dict.fromkeys(m.strip() for m in models if m.strip()))
    if not ids:
        raise PiConfigError("at least one model id is required")
    labels = {
        "router": "Outfall router (worker-first)",
        "local": "Outfall local (worker only)",
        "guide": "Outfall guide (frontier consult)",
    }
    return {
        "name": "Outfall",
        "baseUrl": normalise_base_url(base_url),
        "api": "openai-completions",
        "apiKey": f"${api_key_env}" if api_key_env else api_key,
        "authHeader": True,
        "compat": dict(PI_COMPAT),
        "models": [
            {
                "id": model,
                "name": labels.get(model, f"Outfall {model}"),
                "reasoning": False,
                "input": ["text"],
                "contextWindow": pi_window if pi_window is not None else pi_window_for(context_window),
                "maxTokens": max_tokens,
                # The router's cost is the worker's (local) or the provider's
                # (reported by /api/status); pi only needs a number it can
                # divide by, and zero keeps it from inventing a price.
                "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
            }
            for model in ids
        ],
    }


def merge_models(
    existing: Mapping[str, Any],
    block: Mapping[str, Any],
    *,
    provider_id: str = PI_PROVIDER_ID,
) -> dict[str, Any]:
    """Return `existing` with one provider replaced, everything else intact."""
    document: dict[str, Any] = dict(existing)
    providers = document.get("providers", {})
    if providers is None:
        providers = {}
    if not isinstance(providers, dict):
        raise PiConfigError("models.json: `providers` is not an object")
    merged = dict(providers)
    merged[provider_id] = dict(block)
    document["providers"] = merged
    if "$schema" not in document:
        document = {"$schema": PI_SCHEMA, **document}
    return document


def read_models(path: Path) -> dict[str, Any]:
    """Read pi's document; refuse a broken one instead of overwriting it."""
    if not path.exists():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise PiConfigError(f"cannot read {path}: {err}") from err
    if not isinstance(raw, dict):
        raise PiConfigError(f"{path}: root must be a JSON object")
    return raw


def write_models(
    path: Path,
    document: Mapping[str, Any],
    *,
    backup: bool = True,
) -> Path | None:
    """Write the document owner-only, after a timestamped backup."""
    backup_path: Path | None = None
    if backup and path.exists():
        stamp = time.strftime("%Y%m%d-%H%M%S")
        backup_path = path.with_name(f"{path.name}.bak-{stamp}")
        try:
            shutil.copyfile(path, backup_path)
            os.chmod(backup_path, SECRET_FILE_MODE)
        except OSError as err:
            raise PiConfigError(f"cannot back up {path}: {err}") from err
    try:
        write_private(path, json.dumps(document, indent=2) + "\n")
    except OSError as err:
        raise PiConfigError(f"cannot write {path}: {err}") from err
    return backup_path


def _option(args: list[str], i: int, name: str) -> tuple[str | None, int]:
    a = args[i]
    if a == name and i + 1 < len(args):
        return args[i + 1], i + 2
    if a.startswith(f"{name}="):
        return a[len(name) + 1 :], i + 1
    return None, i


def _fail(msg: str) -> None:
    print(f"outfall connect: {msg}", file=sys.stderr)
    sys.exit(2)


async def main(args: list[str], config_path: str | None = None) -> None:
    if not args or args[0] in ("--help", "-h", "help"):
        print(USAGE)
        return
    harness = args[0]
    if harness != "pi":
        _fail(f"unknown harness {harness!r} (supported: pi)")

    # Resolved after the existing models.json is read: rerunning without --url
    # must keep the provider's base URL (a tunnel, a remote gateway), not
    # silently point Pi at localhost.
    url: str | None = None
    api_key: str | None = None
    api_key_env: str | None = None
    models: list[str] = []
    context: int | None = None
    max_tokens: int | None = None
    models_path: Path | None = None
    pi_window: int | None = None
    print_only = False
    backup = True

    i = 1
    while i < len(args):
        a = args[i]
        value, nxt = _option(args, i, "--url")
        if value is not None:
            url = value
            i = nxt
            continue
        value, nxt = _option(args, i, "--api-key")
        if value is not None:
            api_key = value
            i = nxt
            continue
        value, nxt = _option(args, i, "--api-key-env")
        if value is not None:
            api_key_env = value
            i = nxt
            continue
        value, nxt = _option(args, i, "--model")
        if value is not None:
            models.append(value)
            i = nxt
            continue
        value, nxt = _option(args, i, "--context")
        if value is not None:
            try:
                context = int(value)
            except ValueError:
                _fail(f"--context must be an integer, got {value!r}")
            i = nxt
            continue
        value, nxt = _option(args, i, "--max-tokens")
        if value is not None:
            try:
                max_tokens = int(value)
            except ValueError:
                _fail(f"--max-tokens must be an integer, got {value!r}")
            i = nxt
            continue
        value, nxt = _option(args, i, "--pi-window")
        if value is not None:
            try:
                parsed_window = int(value)
            except ValueError:
                _fail(f"--pi-window must be an integer, got {value!r}")
                parsed_window = 0
            if parsed_window <= 0:
                _fail("--pi-window must be positive")
            pi_window = parsed_window
            i = nxt
            continue
        value, nxt = _option(args, i, "--pi-config")
        if value is not None:
            models_path = Path(os.path.expanduser(value))
            i = nxt
            continue
        if a == "--print":
            print_only = True
            i += 1
            continue
        if a == "--no-backup":
            backup = False
            i += 1
            continue
        _fail(f"unknown option {a!r}\n\n{USAGE}")
        return

    if api_key and api_key_env:
        _fail("pass --api-key or --api-key-env, not both")
    if not api_key and not api_key_env:
        if os.environ.get("OUTFALL_API_KEY"):
            api_key_env = "OUTFALL_API_KEY"
        else:
            _fail(
                "no API key: pass --api-key, or --api-key-env VAR, or set OUTFALL_API_KEY "
                "(the key `outfall serve` printed at startup)"
            )

    manager = await ConfigManager.load(config_path)
    n_ctx = context if context is not None else manager.local.n_ctx
    if n_ctx <= 0:
        _fail(f"context window must be positive, got {n_ctx}")
    if max_tokens is None:
        # The worker turn is capped by the router to the room its own context
        # has left; this is the *remote* answer budget, and a small cap here
        # truncates a specialist answer mid-sentence (pi asks for exactly this).
        max_tokens = min(4096, max(1024, n_ctx))

    path = models_path or pi_models_path()
    existing = read_models(path)
    kept_url = False
    if url is None:
        current = ((existing.get("providers") or {}).get(PI_PROVIDER_ID) or {}).get("baseUrl")
        url = current or DEFAULT_GATEWAY_URL
        kept_url = bool(current)
    block = provider_block(
        base_url=url,
        api_key=api_key,
        api_key_env=api_key_env,
        models=models or ["router", "local", "guide"],
        context_window=n_ctx,
        max_tokens=max_tokens,
        pi_window=pi_window,
    )
    document = merge_models(existing, block)
    window = pi_window if pi_window is not None else pi_window_for(n_ctx)

    if print_only:
        print(json.dumps(document, indent=2))
        return

    backup_path = write_models(path, document, backup=backup)

    key_line = f"${api_key_env} (from the environment)" if api_key_env else "literal (stored in that file)"
    lines = [
        f"pi config:  {path} (owner-only)",
        f"provider:   {PI_PROVIDER_ID}",
        f"base url:   {block['baseUrl']}{' (kept; pass --url to change)' if kept_url else ''}",
        f"key:        {key_line}",
        f"models:     {', '.join(m['id'] for m in block['models'])}"
        f" (worker ctx {n_ctx}, pi window {window}, max out {max_tokens})",
    ]
    if backup_path is not None:
        lines.append(f"backup:     {backup_path}")
    lines.append(f"next:       pi --provider {PI_PROVIDER_ID} --model {block['models'][0]['id']}")
    print("\n".join(lines))
    if not api_key_env:
        print(
            "note: the key is stored in models.json — pass --api-key-env OUTFALL_API_KEY "
            "to keep it in the environment instead",
            file=sys.stderr,
        )


__all__ = [
    "PI_PROVIDER_ID",
    "PiConfigError",
    "merge_models",
    "normalise_base_url",
    "pi_agent_dir",
    "pi_models_path",
    "provider_block",
    "read_models",
    "write_models",
]
