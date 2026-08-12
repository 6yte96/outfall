import { AloneRouter } from "../core/router.js"
import { validateIssues } from "./validate.js"

export function statusText(router: AloneRouter): string {
  const s = router.local?.stats()
  const cost = router.costTracker.summary()
  const issues = validateIssues(router)

  const lines: string[] = [
    "WORKER",
    s
      ? [
          `  model:        ${s.modelId} (${s.status})`,
          `  memory:       ${s.memoryUsageMb}MB`,
          `  context:      ${s.contextUsed}/${s.contextMax}`,
          `  tokens gen:   ${s.totalTokensGenerated}`,
          `  avg latency:  ${s.avgLatencyMs}ms`,
        ].join("\n")
      : "  no worker loaded (local model unavailable)",
    "",
    "REMOTES",
    ...(router.remotes.list().length
      ? router.remotes.list().map(name => `  ${name}`)
      : ["  none configured"]),
    "",
    "TOOLS",
    ...(router.tools?.list().length
      ? router.tools.list().map(t => `  ${t}`)
      : ["  no tools enabled"]),
    "",
    "DELEGATION",
    `  targets:   ${router.config.delegation.targets.length}`,
    `  fallback:  ${(router.config.delegation.fallback ?? []).map(f => `${f.provider}/${f.model}`).join(", ") || "none"}`,
    `  legacy:    ${router.config.legacyDelegation ? "yes (no privacy gate)" : "no"}`,
    "",
    "QUOTAS",
    ...(router.quotaStates().length
      ? router.quotaStates().map(q =>
          `  ${q.provider}: ${q.used}/${q.limit} tokens (${q.percentUsed}%)` +
          (q.exhausted ? " EXHAUSTED" : "") +
          `, resets ${new Date(q.resetsAt).toLocaleString()}`
        )
      : ["  no provider quotas configured"]),
    "",
    "TOKEN SAVER",
    (() => {
      const c = router.compressionStats()
      return c.calls > 0
        ? `  tool outputs: ${c.calls} calls, ${c.savedChars.toLocaleString()} chars saved`
        : "  no tool outputs compressed yet"
    })(),
    "",
    "PRIVACY",
    router.sanitizer
      ? `  gate: enabled (${router.config.privacy.mode})` +
        `, block critical: ${router.config.privacy.blockOnCritical ? "yes" : "no"}` +
        (router.config.privacy.patterns?.length ? `, custom patterns: ${router.config.privacy.patterns.length}` : "") +
        (router.config.privacy.auditLogPath ? `\n  audit log: ${router.config.privacy.auditLogPath}` : "")
      : "  gate: disabled",
    "",
    "COST",
    `  worker:  ${cost.worker.calls} calls, $${cost.worker.cost.toFixed(6)}, ${cost.worker.avgLatencyMs}ms avg`,
    `  remote:  ${cost.remote.calls} calls, $${cost.remote.cost.toFixed(6)}, ${cost.remote.avgLatencyMs}ms avg`,
    `  total:   $${cost.total.cost.toFixed(6)} (${cost.total.tokensIn} in / ${cost.total.tokensOut} out)`,
    `  session: ${(cost.sessionDurationMs / 1000).toFixed(0)}s`,
    "",
    "VALIDATION",
    ...(issues.length ? issues.map(i => `  ! ${i}`) : ["  ok"]),
  ]
  return lines.join("\n")
}

export async function main(configPath?: string): Promise<void> {
  const router = await AloneRouter.init(configPath)
  console.log(statusText(router))
  await router.stop()
}
