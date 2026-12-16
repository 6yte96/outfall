"""outfall CLI (port of `src/cli/index.ts`)."""

from __future__ import annotations

import asyncio
import sys

from outfall.core.config import ConfigError
from outfall.core.errors import SourceCheckoutRequired

from .validate import validate_issues

HELP = """outfall — local-first AI agent with a frontier boundary

Usage:
  outfall <command> [options]

Commands:
  init                Set up a local worker (Ollama or llama.cpp; server, model, config)
  chat [message]      Interactive chat with the router (or a one-shot message)
  status              Worker, providers, privacy, quotas and cost summary
  audit [--limit N]   Tail the privacy audit log (--outcome, --q, --limit)
  crossings           Read the crossing ledger (--limit, --task, --payload, --json)
  config [--json]     Show the merged config (secrets redacted) and validate
  usage [--path P]    Usage analytics from the request log (per-provider + trend)
  connect pi          Add the router to pi's models.json (url, key, compat)
  (no command)        Find a worker, start the gateway, print how to use it
  up                  Same as running `outfall` with no command
  serve [--port N]    Run the OpenAI/Anthropic gateway + dashboard
                      (--launch starts the worker, --connect-pi writes pi's provider)
  kill [--force]      Stop running serve instances (SIGTERM, then SIGKILL)
  validate            Print config validation issues (exit code 1 when found)
  train [stages]      Fine-tune the worker (plan/data/fit/eval/gguf/register)
  help                Show this help

Global options:
  --config <path>     Config file path for every command
  --help, -h          Show help
"""


def _fail(msg: str) -> None:
    print(f"outfall: {msg}", file=sys.stderr)
    print("run `outfall help` for usage", file=sys.stderr)
    sys.exit(1)


def _extract_global(args: list[str]) -> tuple[str | None, list[str], bool]:
    """Pull out the global options; report whether help was asked for.

    `--help` used to be dropped here without a trace, which made the
    `has_help` check downstream dead code: `outfall status --help` ran status,
    and `outfall chat --help` dropped you into an interactive session that then
    died on EOF. The flag is now reported to the caller instead of swallowed.
    """
    rest: list[str] = []
    config: str | None = None
    help_requested = False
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
        elif a in ("--help", "-h"):
            help_requested = True
            i += 1
            continue
        rest.append(a)
        i += 1
    return config, rest, help_requested


async def _run(cmd: str, args: list[str], config: str | None) -> None:
    if cmd == "up":
        from . import up

        await up.main(args, config)
    elif cmd == "init":
        from . import init

        await init.main(args, config)
    elif cmd == "chat":
        from . import chat

        await chat.main(args, config)
    elif cmd == "status":
        from . import status

        await status.main(config)
    elif cmd == "audit":
        from . import audit

        await audit.main(args, config)
    elif cmd == "crossings":
        from . import crossings

        await crossings.main(args, config)
    elif cmd == "config":
        from outfall.cli import config as config_cmd

        await config_cmd.main(args, config)
    elif cmd == "usage":
        from . import usage

        await usage.main(args, config)
    elif cmd == "serve":
        from . import serve

        await serve.main(args, config)
    elif cmd == "connect":
        from . import connect

        await connect.main(args, config)
    elif cmd == "train":
        from . import train as train_cmd

        await train_cmd.main(args, config)
    elif cmd == "kill":
        from . import kill

        await kill.main(args)
    elif cmd == "validate":
        from outfall.core.router import Outfall

        router = await Outfall.init(config)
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
    config, rest, has_help = _extract_global(args)

    if rest and rest[0] == "help":
        print(HELP)
        return

    if not rest:
        # No subcommand is the product: find a worker, start, explain. `--help`
        # still asks for help rather than starting a server.
        if has_help:
            print(HELP)
            return
        try:
            asyncio.run(_run("up", [], config))
        except ConfigError as err:
            print(f"outfall: {err}", file=sys.stderr)
            sys.exit(2)
        return

    cmd = rest[0]
    cmd_args = rest[1:]

    # `chat` and `train` carry their own usage text, so their `--help` is passed
    # through rather than replaced by the global one. `connect` has its own usage
    # text too, but it takes a positional harness, so the flag is answered here.
    if has_help and cmd not in ("chat", "train"):
        if cmd == "connect":
            from .connect import USAGE as CONNECT_USAGE

            print(CONNECT_USAGE)
            return
        print(HELP)
        return
        print(HELP)
        return
    try:
        asyncio.run(_run(cmd, cmd_args, config))
    except ConfigError as err:
        print(f"outfall: {err}", file=sys.stderr)
        print("fix the config, or pass --config <path> to use a different one", file=sys.stderr)
        sys.exit(2)
    except SourceCheckoutRequired as err:
        # The command exists but this install cannot run it. A message, not a
        # traceback — and a distinct exception type, so a real failure inside
        # the command keeps its traceback.
        print(f"outfall: {err}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        print(file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
