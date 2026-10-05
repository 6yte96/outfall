"""alone-router CLI (port of `src/cli/index.ts`)."""

from __future__ import annotations

import asyncio
import sys

from alone_router.core.config import ConfigError

from .validate import validate_issues

HELP = """alone-router — local-first AI routing core

Usage:
  alone-router <command> [options]

Commands:
  chat [message]      Interactive chat with the router (or a one-shot message)
  status              Worker, providers, tools, privacy, quotas and cost summary
  audit [--limit N]   Tail the privacy audit log (--outcome, --q, --limit)
  config [--json]     Show the merged config (secrets redacted) and validate
  usage [--path P]    Usage analytics from the request log (per-provider + trend)
  serve [--port N]    Run the OpenAI/Anthropic gateway + dashboard
  kill [--force]      Stop running serve instances (SIGTERM, then SIGKILL)
  validate            Print config validation issues (exit code 1 when found)
  help                Show this help

Global options:
  --config <path>     Config file path for every command
  --help, -h          Show help
"""


def _fail(msg: str) -> None:
    print(f"alone-router: {msg}", file=sys.stderr)
    print("run `alone-router help` for usage", file=sys.stderr)
    sys.exit(1)


def _extract_global(args: list[str]) -> tuple[str | None, list[str]]:
    rest: list[str] = []
    config: str | None = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--config":
            if i + 1 < len(args):
                config = args[i + 1]
                i += 2
                continue
        elif a.startswith("--config="):
            config = a[len("--config=") :]
            i += 1
            continue
        elif a not in ("--help", "-h"):
            rest.append(a)
            i += 1
            continue
        i += 1
    return config, rest


async def _run(cmd: str, args: list[str], config: str | None) -> None:
    if cmd == "chat":
        from . import chat

        await chat.main(args, config)
    elif cmd == "status":
        from . import status

        await status.main(config)
    elif cmd == "audit":
        from . import audit

        await audit.main(args, config)
    elif cmd == "config":
        from alone_router.cli import config as config_cmd

        await config_cmd.main(args, config)
    elif cmd == "usage":
        from . import usage

        await usage.main(args, config)
    elif cmd == "serve":
        from . import serve

        await serve.main(args, config)
    elif cmd == "kill":
        from . import kill

        await kill.main(args)
    elif cmd == "validate":
        from alone_router.core.router import AloneRouter

        router = await AloneRouter.init(config)
        try:
            issues = validate_issues(router)
            if issues:
                for iss in issues:
                    print(f"! {iss}")
                sys.exit(1)
            print("config OK")
        finally:
            await router.stop()
    else:
        _fail(f"unknown command: {cmd}")


def main(argv: list[str] | None = None) -> None:
    args = list(sys.argv[1:] if argv is None else argv)
    config, rest = _extract_global(args)

    if not rest or rest[0] == "help":
        print(HELP)
        return

    has_help = "--help" in rest or "-h" in rest
    if has_help and rest[0] != "chat":
        print(HELP)
        return

    cmd = rest[0]
    cmd_args = rest[1:]
    try:
        asyncio.run(_run(cmd, cmd_args, config))
    except ConfigError as err:
        print(f"alone-router: {err}", file=sys.stderr)
        print("fix the config, or pass --config <path> to use a different one", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
