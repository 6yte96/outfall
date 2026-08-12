import { createInterface } from "node:readline/promises"
import { stdin as input, stdout as output } from "node:process"
import { parseArgs } from "node:util"
import { str } from "./util.js"
import { AloneRouter } from "../core/router.js"
import type { RouterEvent } from "../shared/types.js"

function describe(ev: RouterEvent): string | null {
  switch (ev.type) {
    case "tool_call":
      return `[tool] ${(ev.data as { name: string }).name}`
    case "tool_result":
      return `[tool] ${(ev.data as { name: string }).name} done`
    case "delegation_sent":
      return `[delegate] ${(ev.data as { reason?: string; provider?: string }).reason ?? (ev.data as { provider?: string }).provider ?? "sent"}`
    case "privacy_sanitized": {
      const d = ev.data as { outcome: string; hits: { label: string }[] }
      return `[privacy] ${d.outcome}${d.hits?.length ? ` (${d.hits.map(h => h.label).join(", ")})` : ""}`
    }
    case "delegation_result":
      return `[remote] ${(ev.data as { summary?: string }).summary ?? "done"}`
    case "error":
      return `[error] ${(ev.data as { error: string }).error}`
    default:
      return null
  }
}

export async function main(args: string[], configPath?: string): Promise<void> {
  const { values, positionals } = parseArgs({
    args,
    options: { config: { type: "string" } },
    allowPositionals: true,
    strict: false,
  })

  const router = await AloneRouter.init(configPath ?? str(values.config))

  const oneShot = positionals.join(" ")
  if (oneShot) {
    const res = await router.chat(oneShot, {
      onEvent: ev => {
        const line = describe(ev)
        if (line) console.error(line)
      },
    })
    console.log(res.text)
    console.error(router.costTracker.breakdown())
    await router.stop()
    return
  }

  console.error("alone-router chat — type your message, Ctrl+C or `exit` to quit\n")
  const rl = createInterface({ input, output, prompt: "you> " })
  rl.prompt()

  for await (const line of rl) {
    const msg = line.trim()
    if (!msg) {
      rl.prompt()
      continue
    }
    if (msg === "exit" || msg === "quit") break
    const res = await router.chat(msg, {
      onEvent: ev => {
        const d = describe(ev)
        if (d) console.error(d)
      },
    })
    console.log(`\nworker> ${res.text}\n`)
    rl.prompt()
  }

  console.error(router.costTracker.breakdown())
  await router.stop()
  process.exit(0)
}
