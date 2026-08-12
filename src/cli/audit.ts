import { parseArgs } from "node:util"
import { str } from "./util.js"
import { readAuditLog } from "../server/api.js"
import { AloneRouter } from "../core/router.js"

export async function main(args: string[], configPath?: string): Promise<void> {
  const { values } = parseArgs({
    args,
    options: {
      limit: { type: "string" },
      outcome: { type: "string" },
      q: { type: "string" },
    },
    strict: false,
  })

  const router = await AloneRouter.init(configPath)
  const path = router.config.privacy.auditLogPath
  if (!path) {
    console.error("no privacy.auditLogPath configured — no audit log to read")
    await router.stop()
    process.exit(1)
  }

  const limit = Math.min(Number(str(values.limit) ?? "20"), 500)
  const entries = await readAuditLog(path, limit, str(values.outcome), str(values.q))

  if (!entries.length) {
    console.log("(no audit entries match)")
  } else {
    for (const e of entries) {
      const hits = e.hits.map(h => `${h.label}(${h.severity})`).join(", ") || "-"
      console.log(
        [
          e.timestamp,
          e.outcome.padEnd(9),
          `${e.targetProvider}/${e.targetModel}`.padEnd(24),
          `${e.charsIn}->${e.charsOut}`.padEnd(11),
          hits,
        ].join("  "),
      )
    }
  }

  await router.stop()
}
