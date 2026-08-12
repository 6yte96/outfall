import { readFileSync, existsSync } from "node:fs"
import { parseArgs } from "node:util"
import { ConfigManager } from "../core/config.js"
import type { RequestLogEntry } from "../core/request-log.js"

interface UsageLine {
  ts: string
  kind: RequestLogEntry["kind"]
  provider?: string
  model?: string
  tokensIn: number
  tokensOut: number
  cost: number
  ok: boolean
}

function logPathFor(config: ConfigManager): string {
  if (config.requestLog?.enabled && config.requestLog.path) return config.requestLog.path
  return `${config.sourcePath}.requests.jsonl`
}

function loadEntries(path: string): UsageLine[] {
  if (!existsSync(path)) return []
  const text = readFileSyncSafe(path)
  const entries: UsageLine[] = []
  for (const line of text.split("\n")) {
    if (!line.trim()) continue
    try {
      const e = JSON.parse(line) as RequestLogEntry
      entries.push({
        ts: e.ts,
        kind: e.kind,
        provider: e.provider,
        model: e.model,
        tokensIn: e.tokensIn ?? 0,
        tokensOut: e.tokensOut ?? 0,
        cost: e.cost ?? 0,
        ok: e.ok ?? true,
      })
    } catch { /* skip corrupt lines */ }
  }
  return entries
}

function readFileSyncSafe(path: string): string {
  try { return readFileSync(path, "utf-8") } catch { return "" }
}

function dayKey(ts: string): string {
  return ts.slice(0, 10)
}

export async function main(args: string[], configPath?: string): Promise<void> {
  const { values } = parseArgs({
    args,
    options: { json: { type: "boolean" }, path: { type: "string" } },
    strict: false,
  })
  const config = await ConfigManager.load(configPath)
  const logPath = (values.path as string | undefined) ?? logPathFor(config)
  const entries = loadEntries(logPath)

  const remote = entries.filter(e => e.kind === "remote")
  const worker = entries.filter(e => e.kind === "worker")
  const sum = (arr: UsageLine[], fn: (e: UsageLine) => number) => arr.reduce((a, e) => a + fn(e), 0)

  const byProvider = new Map<string, UsageLine[]>()
  for (const e of remote) {
    const key = e.provider ?? "unknown"
    byProvider.set(key, [...(byProvider.get(key) ?? []), e])
  }

  const days = new Map<string, UsageLine[]>()
  for (const e of entries) {
    const key = dayKey(e.ts)
    days.set(key, [...(days.get(key) ?? []), e])
  }
  const trend = [...days.entries()].sort((a, b) => a[0].localeCompare(b[0])).slice(-14)
  const maxDay = trend.length ? Math.max(...trend.map(([, es]) => sum(es, e => e.tokensIn + e.tokensOut))) : 0

  const lines: string[] = [
    `usage log:    ${logPath}${entries.length === 0 ? " (empty or missing)" : ""}`,
    "",
    "TOTALS",
    `  requests:    ${entries.length}`,
    `  remote:      ${remote.length} calls, $${sum(remote, e => e.cost).toFixed(4)}, ${sum(remote, e => e.tokensIn + e.tokensOut).toLocaleString()} tokens`,
    `  worker:      ${worker.length} calls, ${sum(worker, e => e.tokensIn + e.tokensOut).toLocaleString()} tokens (local, $0)`,
    `  errors:      ${entries.filter(e => !e.ok).length}`,
    "",
    "PER PROVIDER",
    ...(byProvider.size
      ? [...byProvider.entries()].map(([p, es]) => {
          const fail = es.filter(e => !e.ok).length
          return `  ${p}: ${es.length} calls, ${sum(es, e => e.tokensIn + e.tokensOut).toLocaleString()} tokens, $${sum(es, e => e.cost).toFixed(4)}` +
            (fail ? `, ${fail} failed` : "")
        })
      : ["  no remote usage recorded"]),
    "",
    "TREND (last 14 days)",
    ...(trend.length
      ? trend.map(([d, es]) => {
          const t = sum(es, e => e.tokensIn + e.tokensOut)
          const bar = maxDay ? "█".repeat(Math.max(1, Math.round((t / maxDay) * 24))) : ""
          return `  ${d}: ${t.toLocaleString().padStart(9)} tokens ${bar}`
        })
      : ["  no data"]),
    "",
  ]
  console.log(lines.join("\n"))
}
