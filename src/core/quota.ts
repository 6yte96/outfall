import { readFile, writeFile, mkdir, rename } from "node:fs/promises"
import { existsSync } from "node:fs"
import { dirname } from "node:path"
import type { ProviderQuota } from "../shared/types.js"

export interface QuotaState {
  provider: string
  window: ProviderQuota["window"]
  limit: number
  used: number
  remaining: number
  exhausted: boolean
  percentUsed: number
  resetsAt: string
}

interface StoredWindow {
  startAt: number
  used: number
}

interface QuotaStore {
  providers: Record<string, StoredWindow>
}

const HOUR = 3600 * 1000
const DAY = 24 * HOUR

/** Parse a local 24h clock "HH:MM" into local-time minutes since midnight. */
function parseResetTime(t: string): { hours: number; minutes: number } {
  const m = /^(\d{1,2}):(\d{2})$/.exec(t.trim())
  if (!m) return { hours: 0, minutes: 0 }
  return { hours: Number(m[1]) % 24, minutes: Number(m[2]) % 60 }
}

/** Most recent `HH:MM` instant local-time on-or-before `now` (epoch ms). */
function windowStartDaily(now: number, resetTime: string): number {
  const { hours, minutes } = parseResetTime(resetTime)
  const d = new Date(now)
  d.setHours(hours, minutes, 0, 0)
  const candidate = d.getTime()
  return candidate <= now ? candidate : candidate - DAY
}

function windowStartMonthly(now: number, resetTime: string): number {
  const { hours, minutes } = parseResetTime(resetTime)
  const d = new Date(now)
  d.setDate(1)
  d.setHours(hours, minutes, 0, 0)
  return d.getTime()
}

function windowStart(q: ProviderQuota, now: number): number {
  switch (q.window) {
    case "5h":
      return Math.floor(now / (5 * HOUR)) * (5 * HOUR)
    case "monthly":
      return windowStartMonthly(now, q.resetTime ?? "00:00")
    case "daily":
      return windowStartDaily(now, q.resetTime ?? "00:00")
  }
}

function nextReset(q: ProviderQuota, now: number): number {
  switch (q.window) {
    case "5h":
      return (Math.floor(now / (5 * HOUR)) + 1) * (5 * HOUR)
    case "monthly": {
      const start = new Date(windowStartMonthly(now, q.resetTime ?? "00:00"))
      const d = new Date(start.getFullYear(), start.getMonth() + 1, start.getDate(), start.getHours(), start.getMinutes())
      return d.getTime()
    }
    case "daily":
      return windowStartDaily(now, q.resetTime ?? "00:00") + DAY
  }
}

/**
 * Per-provider token budgets with reset windows. Persisted so quota state
 * survives restarts. Windows align to absolute time slots (five-hour epochs,
 * calendar days, calendar months) — not per-process timers.
 */
export class QuotaTracker {
  #path: string
  #store: QuotaStore = { providers: {} }
  #dirty = false
  #saving: Promise<void> | null = null
  readonly #configured: Map<string, ProviderQuota>

  constructor(opts: { storePath: string; quotas: Record<string, ProviderQuota> }) {
    this.#path = opts.storePath
    this.#configured = new Map(Object.entries(opts.quotas))
  }

  static async load(opts: { storePath: string; quotas: Record<string, ProviderQuota> }): Promise<QuotaTracker> {
    const tracker = new QuotaTracker(opts)
    await tracker.#load()
    return tracker
  }

  async #load(): Promise<void> {
    try {
      if (!existsSync(this.#path)) return
      const raw = await readFile(this.#path, "utf-8")
      const parsed = JSON.parse(raw) as QuotaStore
      for (const [provider, w] of Object.entries(parsed.providers ?? {})) {
        if (w && typeof w.startAt === "number" && typeof w.used === "number") {
          this.#store.providers[provider] = w
        }
      }
    } catch { /* corrupt store: start fresh */ }
  }

  #window(provider: string): StoredWindow | null {
    const q = this.#configured.get(provider)
    if (!q) return null
    const now = Date.now()
    const start = windowStart(q, now)
    const stored = this.#store.providers[provider]
    if (!stored || stored.startAt < start) {
      this.#store.providers[provider] = { startAt: start, used: 0 }
    }
    return this.#store.providers[provider]
  }

  /** Current window state for a provider with a quota; null if unconfigured. */
  state(provider: string): QuotaState | null {
    const q = this.#configured.get(provider)
    if (!q) return null
    const w = this.#window(provider)!
    const now = Date.now()
    const limit = q.tokenLimit
    const used = Math.min(w.used, limit)
    return {
      provider,
      window: q.window,
      limit,
      used,
      remaining: Math.max(0, limit - used),
      exhausted: used >= limit,
      percentUsed: Math.round((used / limit) * 100),
      resetsAt: new Date(nextReset(q, now)).toISOString(),
    }
  }

  /** Replace the configured quotas (runtime config edits). Safe to call freely. */
  setQuotas(quotas: Record<string, ProviderQuota>): void {
    this.#configured.clear()
    for (const [name, q] of Object.entries(quotas)) this.#configured.set(name, q)
  }

  /** Record token usage for a provider. Safe when the provider has no quota. */
  record(provider: string, tokens: number): void {
    if (tokens <= 0) return
    const q = this.#configured.get(provider)
    if (!q) return
    const w = this.#window(provider)!
    w.used += tokens
    this.#dirty = true
    void this.#persist()
  }

  #persist(): void {
    if (!this.#dirty || this.#saving) return
    this.#dirty = false
    this.#saving = (async () => {
      try {
        const dir = dirname(this.#path)
        if (!existsSync(dir)) await mkdir(dir, { recursive: true })
        const tmp = `${this.#path}.tmp`
        await writeFile(tmp, JSON.stringify(this.#store), "utf-8")
        await rename(tmp, this.#path)
      } catch (err) {
        // Never let persistence break routing.
        console.error(`[alone-router] quota store write failed: ${err}`)
      } finally {
        this.#saving = null
        if (this.#dirty) this.#persist()
      }
    })()
  }

  /** All provider states, for status surfaces. */
  states(): QuotaState[] {
    const out: QuotaState[] = []
    for (const provider of this.#configured.keys()) {
      const s = this.state(provider)
      if (s) out.push(s)
    }
    return out
  }

  async flush(): Promise<void> {
    await this.#saving
  }
}