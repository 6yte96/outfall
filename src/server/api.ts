import { readFile } from "node:fs/promises"
import type { IncomingMessage, ServerResponse } from "node:http"
import type { LlmGateway } from "./gateway.js"
import { sendJson, oaiError, rawBody } from "./util.js"
import { dashboardFile } from "./static.js"
import type { PrivacyConfig, ToolsConfig, DelegationTarget, DelegationConfig, LocalModelConfig } from "../shared/types.js"
import type { AuditEntry } from "../privacy/types.js"

export function sanitizedConfig(router: LlmGateway["router"]): Record<string, unknown> {
  return {
    local: { ...router.config.local, apiKey: undefined, apiKeySet: !!router.config.local.apiKey },
    providers: router.config.providers.map(p => ({
      name: p.name,
      type: p.type,
      models: p.models,
      defaultModel: p.defaultModel,
      baseUrl: p.baseUrl,
      enabled: p.enabled,
      pricing: p.pricing,
      quota: p.quota,
      apiKeySet: !!p.apiKey,
      accounts: (p.accounts ?? []).map(a => ({ name: a.name, apiKeySet: !!a.apiKey })),
    })),
    delegation: router.config.delegation,
    privacy: router.config.privacy,
    tools: router.config.tools,
    legacyDelegation: router.config.legacyDelegation,
  }
}

export function statusSnapshot(router: LlmGateway["router"]): Record<string, unknown> {
  const providers = router.remotes.list().map(name => {
    const conf = router.config.providers.find(p => p.name === name && p.enabled)
    const rp = router.remotes.get(name)
    return conf
      ? { name, type: conf.type, models: conf.models, defaultModel: conf.defaultModel }
      : { name, type: rp?.type ?? "unknown", models: [], defaultModel: undefined }
  })
  return {
    worker: router.local
      ? { ...router.local.stats(), modelId: router.local.modelId }
      : null,
    providers,
    tools: router.tools?.list() ?? [],
    delegationTargets: router.config.delegation.targets,
    privacy: router.config.privacy,
    legacyDelegation: router.config.legacyDelegation,
    cost: router.costTracker.summary(),
    quotas: router.quotaStates(),
    compression: router.compressionStats(),
  }
}

export async function readAuditLog(path: string | undefined, limit: number, outcome?: string, q?: string): Promise<AuditEntry[]> {
  if (!path) return []
  try {
    const text = await readFile(path, "utf-8")
    const entries = text
      .split("\n")
      .filter(Boolean)
      .map(line => {
        try { return JSON.parse(line) as AuditEntry } catch { return null }
      })
      .filter((e): e is AuditEntry => e !== null)
    const filtered = entries.filter(e => {
      if (outcome && e.outcome !== outcome) return false
      if (q) {
        const hay = `${e.taskId} ${e.targetProvider} ${e.targetModel} ${JSON.stringify(e.hits)}`.toLowerCase()
        if (!hay.includes(q.toLowerCase())) return false
      }
      return true
    })
    return filtered.slice(-limit)
  } catch {
    return []
  }
}

const SEVERITIES = ["critical", "high", "low"]
const OUTCOMES = ["pass", "rewritten", "redacted", "blocked"]

/**
 * A change is "dangerous" when it widens the attack surface: weakens the
 * privacy gate, grants the worker more tool power, or enables legacy raw
 * delegation. Returns human-readable descriptions for the confirmation step.
 */
export function dangerousChanges(
  patch: Record<string, unknown>,
  current: { privacy: PrivacyConfig; tools: ToolsConfig; legacyDelegation: boolean },
): string[] {
  const out: string[] = []

  const p = patch.privacy as Partial<PrivacyConfig> | undefined
  if (p) {
    if (p.enabled === false) out.push("disables the privacy gate — outbound delegation is no longer sanitized")
    if (p.mode === "redact" && current.privacy.mode === "rewrite") out.push("downgrades privacy mode from rewrite to deterministic redact")
    if (p.blockOnCritical === false && current.privacy.blockOnCritical) out.push("stops hard-blocking outbound calls that still contain critical info")
    if (p.patterns !== undefined && current.privacy.patterns) {
      const old = new Set(current.privacy.patterns.map(x => x.label))
      const removed = current.privacy.patterns.filter(x => !p.patterns!.some(y => y.label === x.label))
      if (removed.length) out.push(`removes custom privacy patterns: ${removed.map(r => r.label).join(", ")}`)
      const weakened = p.patterns.filter(n => {
        const prev = current.privacy.patterns!.find(o => o.label === n.label)
        return prev && (prev.severity === "critical" || prev.severity === "high") && n.severity === "low"
      })
      if (weakened.length) out.push(`lowers severity of patterns: ${weakened.map(w => w.label).join(", ")}`)
    }
  }

  const t = patch.tools as Partial<ToolsConfig> | undefined
  if (t) {
    if (t.allowList !== undefined) {
      const added = t.allowList.filter(name => !current.tools.allowList.includes(name))
      if (added.length) out.push(`adds tools to the worker: ${added.join(", ")}`)
    }
    if (t.shell) {
      if (t.shell.allowAll === true && !current.tools.shell?.allowAll) {
        out.push("allows the worker to run ANY shell command")
      }
      if (t.shell.allowCommands) {
        const added = t.shell.allowCommands.filter(c => !(current.tools.shell?.allowCommands ?? []).includes(c))
        if (added.length) out.push(`adds shell commands to the allow-list: ${added.join(", ")}`)
      }
    }
    if (t.web?.allowedHosts) {
      const added = t.web.allowedHosts.filter(h => !(current.tools.web?.allowedHosts ?? []).includes(h))
      if (added.length) out.push(`adds web hosts the worker may fetch: ${added.join(", ")}`)
    }
  }

  if (patch.legacyDelegation === true && !current.legacyDelegation) {
    out.push("enables legacyDelegation — raw conversations are sent to remotes with no privacy gate")
  }

  return out
}

function validatePatch(body: unknown): { ok: true; patch: Record<string, unknown> } | { ok: false; error: string } {
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return { ok: false, error: "body must be an object" }
  }
  const b = body as Record<string, unknown>
  const patch: Record<string, unknown> = {}

  if (b.legacyDelegation !== undefined) {
    if (typeof b.legacyDelegation !== "boolean") return { ok: false, error: "legacyDelegation must be a boolean" }
    patch.legacyDelegation = b.legacyDelegation
  }

  if (b.privacy !== undefined) {
    const p = b.privacy as Record<string, unknown>
    const out: Partial<PrivacyConfig> = {}
    if (p.mode !== undefined) {
      if (p.mode !== "rewrite" && p.mode !== "redact") return { ok: false, error: "privacy.mode must be rewrite or redact" }
      out.mode = p.mode
    }
    if (p.blockOnCritical !== undefined) {
      if (typeof p.blockOnCritical !== "boolean") return { ok: false, error: "privacy.blockOnCritical must be a boolean" }
      out.blockOnCritical = p.blockOnCritical
    }
    if (p.enabled !== undefined) {
      if (typeof p.enabled !== "boolean") return { ok: false, error: "privacy.enabled must be a boolean" }
      out.enabled = p.enabled
    }
    if (p.auditLogPath !== undefined) {
      if (typeof p.auditLogPath !== "string") return { ok: false, error: "privacy.auditLogPath must be a string" }
      out.auditLogPath = p.auditLogPath
    }
    if (p.patterns !== undefined) {
      if (!Array.isArray(p.patterns)) return { ok: false, error: "privacy.patterns must be an array" }
      const patterns: NonNullable<PrivacyConfig["patterns"]> = []
      for (const raw of p.patterns) {
        const pat = raw as Record<string, unknown>
        if (typeof pat?.label !== "string" || typeof pat?.regex !== "string") {
          return { ok: false, error: "each privacy pattern needs label and regex strings" }
        }
        if (pat.severity !== undefined && !SEVERITIES.includes(pat.severity as string)) {
          return { ok: false, error: `pattern severity must be one of ${SEVERITIES.join(", ")}` }
        }
        try { new RegExp(pat.regex) } catch {
          return { ok: false, error: `invalid regex in pattern "${pat.label}"` }
        }
        patterns.push({
          label: pat.label,
          regex: pat.regex,
          severity: (pat.severity as "critical" | "high" | "low") ?? "high",
        })
      }
      out.patterns = patterns
    }
    patch.privacy = out
  }

  if (b.tools !== undefined) {
    const t = b.tools as Record<string, unknown>
    const out: Partial<ToolsConfig> = {}
    if (t.enabled !== undefined) {
      if (typeof t.enabled !== "boolean") return { ok: false, error: "tools.enabled must be a boolean" }
      out.enabled = t.enabled
    }
    if (t.allowList !== undefined) {
      if (!Array.isArray(t.allowList) || t.allowList.some(x => typeof x !== "string")) {
        return { ok: false, error: "tools.allowList must be an array of strings" }
      }
      out.allowList = t.allowList
    }
    if (t.cwd !== undefined) {
      if (typeof t.cwd !== "string") return { ok: false, error: "tools.cwd must be a string" }
      out.cwd = t.cwd
    }
    if (t.maxOutputChars !== undefined) {
      if (typeof t.maxOutputChars !== "number") return { ok: false, error: "tools.maxOutputChars must be a number" }
      out.maxOutputChars = t.maxOutputChars
    }
    if (t.shell !== undefined) {
      const s = t.shell as Record<string, unknown>
      const shell: NonNullable<ToolsConfig["shell"]> = { allowCommands: [] }
      if (s.allowCommands !== undefined) {
        if (!Array.isArray(s.allowCommands) || s.allowCommands.some(x => typeof x !== "string")) {
          return { ok: false, error: "tools.shell.allowCommands must be an array of strings" }
        }
        shell.allowCommands = s.allowCommands
      }
      if (s.allowAll !== undefined) {
        if (typeof s.allowAll !== "boolean") return { ok: false, error: "tools.shell.allowAll must be a boolean" }
        shell.allowAll = s.allowAll
      }
      out.shell = shell
    }
    if (t.web !== undefined) {
      const w = t.web as Record<string, unknown>
      const web: NonNullable<ToolsConfig["web"]> = {}
      if (w.searchBaseUrl !== undefined) {
        if (typeof w.searchBaseUrl !== "string") return { ok: false, error: "tools.web.searchBaseUrl must be a string" }
        web.searchBaseUrl = w.searchBaseUrl
      }
      if (w.allowedHosts !== undefined) {
        if (!Array.isArray(w.allowedHosts) || w.allowedHosts.some(x => typeof x !== "string")) {
          return { ok: false, error: "tools.web.allowedHosts must be an array of strings" }
        }
        web.allowedHosts = w.allowedHosts
      }
      out.web = web
    }
    patch.tools = out
  }

  if (b.local !== undefined) {
    const l = b.local as Record<string, unknown>
    const out: Partial<LocalModelConfig> = {}
    if (typeof l.provider !== "string" || !["node-llama-cpp", "ollama", "openai"].includes(l.provider)) {
      return { ok: false, error: "local.provider must be node-llama-cpp, ollama, or openai" }
    }
    out.provider = l.provider as LocalModelConfig["provider"]
    if (typeof l.modelPath !== "string" || !l.modelPath) {
      return { ok: false, error: "local.modelPath must be a non-empty string" }
    }
    out.modelPath = l.modelPath
    if (l.nCtx !== undefined) {
      if (typeof l.nCtx !== "number" || l.nCtx < 256) return { ok: false, error: "local.nCtx must be a number >= 256" }
      out.nCtx = l.nCtx
    }
    if (l.nGpuLayers !== undefined) {
      if (typeof l.nGpuLayers !== "number") return { ok: false, error: "local.nGpuLayers must be a number" }
      out.nGpuLayers = l.nGpuLayers
    }
    if (l.baseUrl !== undefined && typeof l.baseUrl !== "string") return { ok: false, error: "local.baseUrl must be a string" }
    if (l.baseUrl !== undefined) out.baseUrl = l.baseUrl as string
    if (l.apiKey !== undefined && l.apiKey !== null && typeof l.apiKey !== "string") {
      return { ok: false, error: "local.apiKey must be a string or null" }
    }
    if (l.apiKey !== undefined) out.apiKey = (l.apiKey === null ? "" : l.apiKey) as string
    patch.local = out
  }

  if (b.providers !== undefined) {
    if (!Array.isArray(b.providers)) return { ok: false, error: "providers must be an array" }
    const providers: Record<string, unknown>[] = []
    for (const raw of b.providers) {
      const p = raw as Record<string, unknown>
      if (typeof p?.name !== "string" || !p.name) return { ok: false, error: "each provider needs a name string" }
      if (p.type !== "openai-compat" && p.type !== "anthropic") {
        return { ok: false, error: `provider "${p.name}" type must be openai-compat or anthropic` }
      }
      if (!Array.isArray(p.models) || p.models.length === 0 || p.models.some(m => typeof m !== "string")) {
        return { ok: false, error: `provider "${p.name}" needs a non-empty models array of strings` }
      }
      if (p.defaultModel !== undefined && typeof p.defaultModel !== "string") {
        return { ok: false, error: `provider "${p.name}" defaultModel must be a string` }
      }
      if (p.baseUrl !== undefined && typeof p.baseUrl !== "string") {
        return { ok: false, error: `provider "${p.name}" baseUrl must be a string` }
      }
      if (p.apiKey !== undefined && p.apiKey !== null && typeof p.apiKey !== "string") {
        return { ok: false, error: `provider "${p.name}" apiKey must be a string or null` }
      }
      if (p.enabled !== undefined && typeof p.enabled !== "boolean") {
        return { ok: false, error: `provider "${p.name}" enabled must be a boolean` }
      }
      if (p.pricing !== undefined) {
        const pr = p.pricing as Record<string, unknown>
        if (typeof pr?.inputPerMtok !== "number" || typeof pr.outputPerMtok !== "number") {
          return { ok: false, error: `provider "${p.name}" pricing needs inputPerMtok and outputPerMtok numbers` }
        }
        p.pricing = { inputPerMtok: pr.inputPerMtok, outputPerMtok: pr.outputPerMtok }
      }
      if (p.quota !== undefined) {
        const q = p.quota as Record<string, unknown>
        if (!["5h", "daily", "monthly"].includes(q.window as string) || typeof q.tokenLimit !== "number") {
          return { ok: false, error: `provider "${p.name}" quota needs window (5h|daily|monthly) and tokenLimit number` }
        }
        if (q.resetTime !== undefined && typeof q.resetTime !== "string") {
          return { ok: false, error: `provider "${p.name}" quota.resetTime must be a string` }
        }
        p.quota = {
          window: q.window,
          tokenLimit: q.tokenLimit,
          ...(q.resetTime !== undefined ? { resetTime: q.resetTime } : {}),
        }
      }
      if (p.accounts !== undefined) {
        if (!Array.isArray(p.accounts)) return { ok: false, error: `provider "${p.name}" accounts must be an array` }
        const accounts: { name?: string; apiKey: string | null }[] = []
        for (const a of p.accounts) {
          const ac = a as Record<string, unknown>
          if (ac.apiKey !== undefined && ac.apiKey !== null && typeof ac.apiKey !== "string") {
            return { ok: false, error: `provider "${p.name}" account apiKey must be a string or null` }
          }
          if (ac.name !== undefined && typeof ac.name !== "string") {
            return { ok: false, error: `provider "${p.name}" account name must be a string` }
          }
          accounts.push({
            apiKey: (ac.apiKey === undefined ? null : ac.apiKey) as string | null,
            ...(typeof ac.name === "string" ? { name: ac.name } : {}),
          })
        }
        p.accounts = accounts
      }
      providers.push(p)
    }
    patch.providers = providers
  }

  if (b.delegation !== undefined) {
    const d = b.delegation as Record<string, unknown>
    const out: Partial<DelegationConfig> = {}
    if (d.targets !== undefined) {
      if (!Array.isArray(d.targets)) return { ok: false, error: "delegation.targets must be an array" }
      const targets: DelegationTarget[] = []
      for (const raw of d.targets) {
        const t = raw as Record<string, unknown>
        if (typeof t?.provider !== "string" || typeof t?.model !== "string") {
          return { ok: false, error: "each delegation target needs provider and model strings" }
        }
        if (t.taskPattern !== undefined) {
          if (typeof t.taskPattern !== "string") return { ok: false, error: "taskPattern must be a string" }
          try { new RegExp(t.taskPattern) } catch {
            return { ok: false, error: `invalid regex in taskPattern "${t.taskPattern}"` }
          }
        }
        targets.push({
          taskPattern: t.taskPattern,
          provider: t.provider,
          model: t.model,
          maxCost: typeof t.maxCost === "number" ? t.maxCost : undefined,
          maxIterations: typeof t.maxIterations === "number" ? t.maxIterations : undefined,
        })
      }
      out.targets = targets
    }
    if (d.fallback !== undefined) {
      const f = d.fallback as unknown
      if (!Array.isArray(f)) {
        return { ok: false, error: "delegation.fallback needs an array of { provider, model }" }
      }
      const entries: { provider: string; model: string }[] = []
      for (const item of f) {
        const rec = item as Record<string, unknown>
        if (typeof rec?.provider !== "string" || typeof rec?.model !== "string") {
          return { ok: false, error: "delegation.fallback entries need provider and model strings" }
        }
        entries.push({ provider: rec.provider, model: rec.model })
      }
      out.fallback = entries
    }
    if (d.defaults !== undefined) {
      const df = d.defaults as Record<string, unknown>
      if (
        typeof df.maxCost !== "number" ||
        typeof df.maxIterations !== "number" ||
        typeof df.timeoutSec !== "number"
      ) {
        return { ok: false, error: "delegation.defaults needs maxCost, maxIterations and timeoutSec numbers" }
      }
      out.defaults = {
        maxCost: df.maxCost,
        maxIterations: df.maxIterations,
        timeoutSec: df.timeoutSec,
      }
    }
    patch.delegation = out
  }

  return { ok: true, patch }
}

export async function handleDashboard(gw: LlmGateway, req: IncomingMessage, res: ServerResponse): Promise<void> {
  if (!gw.authorized(req, urlParam(req, "token"))) {
    sendJson(res, 401, oaiError(401, "Invalid API key provided", "authentication_error"))
    return
  }
  const file = dashboardFile("index.html")
  if (!file) {
    sendJson(res, 500, oaiError(500, "Dashboard not built — run `bun run build:dashboard` first", "dashboard_missing"))
    return
  }
  res.writeHead(200, { "content-type": file.mime, "cache-control": "no-store" })
  res.end(file.content)
}

/** GET /dashboard/* — built SPA assets (html/js/css). Static files, no auth. */
export function handleDashboardAsset(req: IncomingMessage, res: ServerResponse): void {
  const path = new URL(req.url ?? "/", "http://localhost").pathname
  const rel = decodeURIComponent(path.slice("/dashboard/".length))
  if (!rel || rel.includes("..")) {
    sendJson(res, 404, oaiError(404, `No dashboard asset: ${path}`, "not_found_error"))
    return
  }
  const file = dashboardFile(rel)
  if (!file) {
    sendJson(res, 404, oaiError(404, `No dashboard asset: ${path}`, "not_found_error"))
    return
  }
  res.writeHead(200, {
    "content-type": file.mime,
    "cache-control": "public, max-age=3600",
    "content-security-policy": "default-src 'self'; style-src 'self' 'unsafe-inline'",
  })
  res.end(file.content)
}

export async function handleApiStatus(gw: LlmGateway, res: ServerResponse): Promise<void> {
  sendJson(res, 200, { ...statusSnapshot(gw.router), readOnly: gw.readOnly })
}

export async function handleApiConfig(gw: LlmGateway, req: IncomingMessage, res: ServerResponse): Promise<void> {
  if (gw.readOnly) {
    sendJson(res, 403, oaiError(403, "Config is read-only on this gateway", "read_only_error"))
    return
  }
  const body = await readJsonSafe(req)
  if (!body) {
    sendJson(res, 400, oaiError(400, "invalid request body"))
    return
  }
  const v = validatePatch(body)
  if (!v.ok) {
    sendJson(res, 400, oaiError(400, v.error))
    return
  }
  const danger = dangerousChanges(v.patch, {
    privacy: gw.router.config.privacy,
    tools: gw.router.config.tools,
    legacyDelegation: gw.router.config.legacyDelegation,
  })
  const confirmed = typeof req.headers["x-confirm-danger"] === "string"
    && req.headers["x-confirm-danger"] === "true"
  if (danger.length && !confirmed) {
    sendJson(res, 409, {
      error: {
        message: "This change widens the security surface. Confirm to apply.",
        type: "danger_zone_required",
        dangerous_changes: danger,
      },
    })
    return
  }
  try {
    await gw.router.applyConfig(v.patch)
  } catch (err) {
    sendJson(res, 400, oaiError(400, `Config apply failed: ${(err as Error).message}`))
    return
  }
  await gw.router.config.save().catch(() => {})
  sendJson(res, 200, sanitizedConfig(gw.router))
}

export async function handleApiAudit(gw: LlmGateway, req: IncomingMessage, res: ServerResponse): Promise<void> {
  const url = new URL(req.url ?? "/", "http://localhost")
  const limit = Math.min(Number(url.searchParams.get("limit") ?? 100), 500)
  const outcome = url.searchParams.get("outcome") ?? undefined
  const q = url.searchParams.get("q") ?? undefined
  const entries = await readAuditLog(gw.router.config.privacy.auditLogPath, limit, outcome, q)
  sendJson(res, 200, { entries, total: entries.length })
}

export async function handleApiEvents(gw: LlmGateway, req: IncomingMessage, res: ServerResponse): Promise<void> {
  res.writeHead(200, {
    "content-type": "text/event-stream",
    "cache-control": "no-store",
    connection: "keep-alive",
  })
  res.write("retry: 2000\n\n")
  const send = (ev: unknown) => res.write(`data: ${JSON.stringify(ev)}\n\n`)
  const unsubscribe = gw.router.onEvent(ev => send({ kind: "event", event: ev }))
  send({ kind: "snapshot", status: statusSnapshot(gw.router) })
  const heartbeat = setInterval(() => res.write(": ping\n\n"), 15_000)
  req.on("close", () => {
    clearInterval(heartbeat)
    unsubscribe()
  })
}

function urlParam(req: IncomingMessage, key: string): string | undefined {
  return new URL(req.url ?? "/", "http://localhost").searchParams.get(key) ?? undefined
}

async function readJsonSafe(req: IncomingMessage): Promise<unknown | null> {
  const cached = rawBody(req)
  if (cached !== undefined) {
    if (!cached.trim()) return null
    try {
      return JSON.parse(cached)
    } catch {
      return null
    }
  }
  const chunks: Buffer[] = []
  for await (const chunk of req) chunks.push(chunk as Buffer)
  const text = Buffer.concat(chunks).toString("utf-8")
  if (!text.trim()) return null
  try {
    return JSON.parse(text)
  } catch {
    return null
  }
}
