#!/usr/bin/env node
import { str } from "./util.js"

const COMMANDS = ["chat", "status", "audit", "config", "serve", "usage", "kill"] as const

const HELP = `alone-router — local-first AI routing core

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
  help                Show this help

Global options:
  --config <path>     Config file path for every command
  --help, -h          Show help
`

function fail(msg: string): never {
  console.error(`alone-router: ${msg}`)
  console.error("run `alone-router help` for usage")
  process.exit(1)
}

function extractGlobal(args: string[]): { config?: string; rest: string[] } {
  const rest: string[] = []
  let config: string | undefined
  for (let i = 0; i < args.length; i++) {
    const a = args[i]
    if (a === "--config") {
      config = args[++i]
    } else if (a.startsWith("--config=")) {
      config = a.slice("--config=".length)
    } else if (a !== "--help" && a !== "-h") {
      rest.push(a)
    }
  }
  return { config, rest }
}

async function main(): Promise<void> {
  const { config, rest } = extractGlobal(process.argv.slice(2))

  if (rest.length === 0 || rest[0] === "help") {
    console.log(HELP)
    return
  }

  const cmd = rest[0]
  const args = rest.slice(1)

  switch (cmd) {
    case "chat": {
      const { main: chatMain } = await import("./chat.js")
      await chatMain(args, str(config))
      return
    }
    case "status": {
      const { main: statusMain } = await import("./status.js")
      await statusMain(str(config))
      return
    }
    case "audit": {
      const { main: auditMain } = await import("./audit.js")
      await auditMain(args, str(config))
      return
    }
    case "config": {
      const { main: configMain } = await import("./config.js")
      await configMain(args, str(config))
      return
    }
    case "usage": {
      const { main: usageMain } = await import("./usage.js")
      await usageMain(args, str(config))
      return
    }
    case "serve": {
      const { main: serveMain } = await import("./serve.js")
      await serveMain(args, str(config))
      return
    }
    case "kill": {
      const { main: killMain } = await import("./kill.js")
      await killMain(args)
      return
    }
    default:
      fail(`unknown command: ${cmd}`)
  }
}

void main()
