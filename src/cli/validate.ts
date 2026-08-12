import type { AloneRouter } from "../core/router.js"

export function validateIssues(router: AloneRouter): string[] {
  const issues: string[] = []
  const cfg = router.config

  for (const t of cfg.delegation.targets) {
    if (t.taskPattern) {
      try {
        new RegExp(t.taskPattern)
      } catch {
        issues.push(`delegation target "${t.provider}/${t.model}": invalid taskPattern regex`)
      }
    }
    if (!cfg.providers.some(p => p.name === t.provider)) {
      issues.push(`delegation target "${t.provider}/${t.model}": provider "${t.provider}" is not configured`)
    }
  }

  for (const f of cfg.delegation.fallback ?? []) {
    if (!cfg.providers.some(p => p.name === f.provider)) {
      issues.push(`delegation fallback provider "${f.provider}" is not configured`)
    }
  }

  for (const t of cfg.delegation.targets) {
    for (const f of t.fallback ?? []) {
      if (!cfg.providers.some(p => p.name === f.provider)) {
        issues.push(`target "${t.provider}/${t.model}" fallback provider "${f.provider}" is not configured`)
      }
    }
  }

  for (const p of cfg.privacy.patterns ?? []) {
    try {
      new RegExp(p.regex)
    } catch {
      issues.push(`privacy pattern "${p.label}": invalid regex`)
    }
  }

  if (cfg.tools.allowList.length === 0) {
    issues.push("no tools allow-listed (worker runs without tools)")
  }

  if (!cfg.privacy.enabled) {
    issues.push("privacy gate disabled — outbound delegation is NOT sanitized")
  }
  if (cfg.legacyDelegation) {
    issues.push("legacyDelegation enabled — raw conversations are sent to remotes")
  }

  if (!cfg.providers.some(p => p.enabled) && cfg.delegation.targets.length === 0) {
    issues.push("no remote providers configured — delegated tasks will fail")
  }

  return issues
}
