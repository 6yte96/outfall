import { parseArgs } from "node:util"
import { AloneRouter } from "../core/router.js"
import { sanitizedConfig } from "../server/api.js"
import { validateIssues } from "./validate.js"

export async function main(args: string[], configPath?: string): Promise<void> {
  const { values } = parseArgs({
    args,
    options: { json: { type: "boolean" } },
    strict: false,
  })

  const router = await AloneRouter.init(configPath)

  if (values.json) {
    console.log(JSON.stringify(sanitizedConfig(router), null, 2))
    await router.stop()
    return
  }

  const cfg = sanitizedConfig(router) as {
    local: { provider: string; modelPath: string; nCtx: number; baseUrl?: string }
    providers: { name: string; type: string; models: string[]; defaultModel?: string; baseUrl?: string }[]
    delegation: { targets: { taskPattern?: string; provider: string; model: string }[]; fallback?: { provider: string; model: string }[] }
    privacy: { enabled: boolean; mode: string; blockOnCritical: boolean; auditLogPath?: string }
    tools: { enabled: boolean; allowList: string[]; cwd: string }
    legacyDelegation: boolean
  }

  const lines: string[] = [
    `config file:  ${router.config.sourcePath}`,
    `worker:       ${cfg.local.provider} / ${cfg.local.modelPath} (ctx ${cfg.local.nCtx})`,
    `remotes:      ${cfg.providers.map(p => `${p.name} (${p.type}${p.baseUrl ? ` @ ${p.baseUrl}` : ""})`).join(", ") || "none"}`,
    `delegation:   ${cfg.delegation.targets.length} targets` +
      ((cfg.delegation.fallback ?? []).length
        ? `, fallback ${cfg.delegation.fallback!.map(f => `${f.provider}/${f.model}`).join(", ")}`
        : ""),
    `privacy:      ${cfg.privacy.enabled ? cfg.privacy.mode + (cfg.privacy.blockOnCritical ? " (block critical)" : "") : "disabled"}` +
      (cfg.privacy.auditLogPath ? `\n  audit log:   ${cfg.privacy.auditLogPath}` : ""),
    `tools:        ${cfg.tools.allowList.length ? cfg.tools.allowList.join(", ") : "none"}` +
      (cfg.tools.enabled ? "" : " (disabled)"),
    `legacy:       ${cfg.legacyDelegation ? "yes" : "no"}`,
    "",
    "VALIDATION",
    ...(validateIssues(router).length ? validateIssues(router).map(i => `  ! ${i}`) : ["  ok"]),
  ]
  console.log(lines.join("\n"))
  await router.stop()
}
