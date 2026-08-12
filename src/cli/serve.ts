import { parseArgs } from "node:util"
import { str, num } from "./util.js"
import { AloneRouter } from "../core/router.js"
import { LlmGateway } from "../server/gateway.js"

export async function main(args: string[], configPath?: string): Promise<void> {
  const { values } = parseArgs({
    args,
    options: {
      port: { type: "string" },
      host: { type: "string" },
      "api-key": { type: "string" },
      "read-only": { type: "boolean" },
    },
    strict: false,
  })

  const router = await AloneRouter.init(configPath)
  const port = num(values.port, 8787)
  const gateway = new LlmGateway(router, {
    port,
    host: str(values.host),
    authToken: str(values["api-key"]),
    readOnly: values["read-only"] === true,
  })

  let actual: number
  try {
    actual = await gateway.start()
  } catch (err) {
    const msg = (err as Error).message
    if (msg.includes("EADDRINUSE")) {
      console.error(`[alone-router] port ${port} is already in use — is another instance running?`)
      console.error(`[alone-router]   check: ss -ltnp | grep :${port}`)
      console.error(`[alone-router]   stop it, or serve on another port: --port ${port + 1}`)
    } else {
      console.error(`[alone-router] failed to start the gateway: ${msg}`)
    }
    process.exitCode = 1
    return
  }

  console.log(`[alone-router] gateway listening on ${gateway.url}`)
  console.log(`[alone-router] openai:    POST ${gateway.url}/v1/chat/completions`)
  console.log(`[alone-router] anthropic: POST ${gateway.url}/v1/messages`)
  console.log(`[alone-router] dashboard: ${gateway.url}/dashboard${str(values["api-key"]) ? "?token=YOUR_API_KEY" : "  [no --api-key set — open to anyone on the network]"}`)
  console.log(`[alone-router] workers:   ${router.local?.modelId ?? "none — configure at /dashboard → CONFIG → LOCAL WORKER"} | remotes: ${router.remotes.list().join(", ") || "none"}`)
  console.log(`[alone-router] config:    ${gateway.readOnly ? "read-only" : "editable (danger changes need confirmation)"}`)
  console.log(`[alone-router] ctrl+c to stop · or stop it from anywhere with: alone-router kill`)
  console.log(`started on port ${actual}`)

  let shuttingDown = false
  const stop = async (signal: string): Promise<void> => {
    if (shuttingDown) process.exit(1)
    shuttingDown = true
    console.log(`[alone-router] ${signal} received — closing gateway…`)
    const t = setTimeout(() => {
      console.error("[alone-router] shutdown stalled — forcing exit")
      process.exit(1)
    }, 5_000)
    t.unref()
    try {
      await gateway.close()
    } catch (err) {
      console.error(`[alone-router] shutdown error: ${(err as Error).message}`)
    }
    console.log("[alone-router] bye")
    process.exit(0)
  }
  process.on("SIGINT", () => void stop("SIGINT"))
  process.on("SIGTERM", () => void stop("SIGTERM"))
}
