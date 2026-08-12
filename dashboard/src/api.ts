export const TOKEN = new URLSearchParams(location.search).get("token") ?? ""

export function qs(extra: Record<string, string> = {}): string {
  const p = new URLSearchParams(extra)
  if (TOKEN) p.set("token", TOKEN)
  const s = p.toString()
  return s ? `?${s}` : ""
}

export interface WorkerStats {
  modelId: string
  status: string
  memoryUsageMb: number
  contextUsed: number
  contextMax: number
  totalTokensGenerated: number
  avgLatencyMs: number
}

export interface ProviderInfo {
  name: string
  type: string
  models: string[]
  defaultModel?: string
}

export interface CostSummary {
  worker: { calls: number; tokensIn: number; tokensOut: number; cost: number; avgLatencyMs: number }
  remote: { calls: number; tokensIn: number; tokensOut: number; cost: number; avgLatencyMs: number }
  total: { calls: number; tokensIn: number; tokensOut: number; cost: number }
  sessionDurationMs: number
}

export interface QuotaState {
  provider: string
  window: string
  limit: number
  used: number
  remaining: number
  exhausted: boolean
  percentUsed: number
  resetsAt: string
}

export interface PrivacyStatus {
  enabled: boolean
  mode: string
  blockOnCritical?: boolean
  auditLogPath?: string
}

export interface StatusSnapshot {
  worker: WorkerStats | null
  providers: ProviderInfo[]
  tools: string[]
  delegationTargets: { taskPattern?: string; provider: string; model: string }[]
  privacy: PrivacyStatus
  legacyDelegation: boolean
  cost: CostSummary
  quotas: QuotaState[]
  compression: { calls: number; savedChars: number }
  readOnly?: boolean
}

export interface RouterEvent {
  type: string
  timestamp: string
  data: unknown
}

export type ServerMessage =
  | { kind: "snapshot"; status: StatusSnapshot }
  | { kind: "event"; event: RouterEvent }

export interface AuditEntry {
  timestamp: string
  taskId: string
  targetProvider: string
  targetModel: string
  outcome: string
  hits: { label: string; severity: string; count?: number }[]
  messagesIn: number
  messagesOut: number
  charsIn: number
  charsOut: number
}

export interface SanitizedProvider {
  type: "anthropic" | "openai-compat"
  name: string
  models: string[]
  defaultModel?: string
  baseUrl?: string
  enabled: boolean
  pricing?: { inputPerMtok: number; outputPerMtok: number }
  quota?: { window: "5h" | "daily" | "monthly"; tokenLimit: number; resetTime?: string }
  apiKeySet: boolean
  accounts: { name?: string; apiKeySet: boolean }[]
}

export interface SanitizedLocal {
  provider: "node-llama-cpp" | "ollama" | "openai"
  modelPath: string
  nCtx: number
  nGpuLayers: number
  baseUrl?: string
  apiKey: undefined
  apiKeySet: boolean
}

export interface DelegationTargetCfg {
  taskPattern?: string
  provider: string
  model: string
  maxCost?: number
  maxIterations?: number
  fallback?: { provider: string; model: string }[]
}

export interface SanitizedConfig {
  local: SanitizedLocal
  providers: SanitizedProvider[]
  delegation: {
    targets: DelegationTargetCfg[]
    fallback?: { provider: string; model: string }[]
    defaults: { maxCost: number; maxIterations: number; timeoutSec: number }
  }
  privacy: {
    enabled: boolean
    mode: "rewrite" | "redact"
    patterns?: { label: string; regex: string; severity: "critical" | "high" | "low" }[]
    blockOnCritical?: boolean
    auditLogPath?: string
  }
  tools: {
    enabled: boolean
    allowList: string[]
    cwd: string
    shell?: { allowCommands: string[]; allowAll?: boolean }
    web?: { searchBaseUrl?: string; allowedHosts?: string[] }
    maxOutputChars?: number
    compression?: { enabled: boolean; maxInputChars?: number }
  }
  legacyDelegation: boolean
}

export class DangerError extends Error {
  constructor(message: string, readonly changes: string[]) {
    super(message)
    this.name = "DangerError"
  }
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init)
  if (!res.ok) {
    let message = `HTTP ${res.status}`
    try {
      const body = (await res.json()) as { error?: { message?: string; dangerous_changes?: string[] } }
      if (body.error?.message) message = body.error.message
      if (res.status === 409 && body.error?.dangerous_changes) {
        throw new DangerError(message, body.error.dangerous_changes)
      }
    } catch (e) {
      if (e instanceof DangerError) throw e
    }
    const err = new Error(message) as Error & { status: number }
    err.status = res.status
    throw err
  }
  return res.json() as Promise<T>
}

export const api = {
  status: () => req<StatusSnapshot>(`/api/status${qs()}`),
  audit: (outcome = "", query = "") =>
    req<{ entries: AuditEntry[]; total: number }>(
      `/api/audit${qs({ limit: "200", ...(outcome ? { outcome } : {}), ...(query ? { q: query } : {}) })}`,
    ),
  config: () => req<SanitizedConfig>(`/api/config${qs()}`),
  saveConfig: (body: unknown, confirmDanger = false) =>
    req<SanitizedConfig>(`/api/config${qs()}`, {
      method: "POST",
      headers: { "content-type": "application/json", ...(confirmDanger ? { "x-confirm-danger": "true" } : {}) },
      body: JSON.stringify(body),
    }),
}

export const ALL_TOOLS = [
  "file.read", "file.write", "file.list", "file.delete",
  "search.grep", "search.glob",
  "shell.run", "shell.env",
  "git.status", "git.diff", "git.log",
  "web.fetch", "web.search",
]

export function eventsUrl(): string {
  return `/api/events${qs()}`
}

export const fmtCost = (n: number): string => (typeof n === "number" ? `$${n.toFixed(6)}` : "-")
export const fmtHealth = (b: boolean): string => (b ? "OK" : "OFF")