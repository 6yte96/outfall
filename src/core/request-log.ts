import { open, mkdir, rename, readFile } from "node:fs/promises"
import { existsSync } from "node:fs"
import { dirname } from "node:path"

export interface RequestLogEntry {
  ts: string
  kind: "worker" | "remote"
  provider?: string
  model?: string
  tokensIn: number
  tokensOut: number
  cost: number
  latencyMs: number
  ok: boolean
  error?: string
}

/**
 * Append-only JSONL usage log — the analytics source for `alone-router usage`.
 * Writes are batched on a microtask and never block routing.
 */
export class RequestLog {
  #path: string | null
  #buf: string[] = []
  #scheduled = false
  #open: Awaited<ReturnType<typeof open>> | null = null

  constructor(path: string | null) {
    this.#path = path
  }

  record(entry: RequestLogEntry): void {
    if (!this.#path) return
    this.#buf.push(JSON.stringify(entry))
    if (!this.#scheduled) {
      this.#scheduled = true
      queueMicrotask(() => void this.#drain())
    }
  }

  async #drain(): Promise<void> {
    this.#scheduled = false
    if (!this.#path || this.#buf.length === 0) return
    const entries = this.#buf.splice(0, this.#buf.length)
    try {
      if (!this.#open) {
        const dir = dirname(this.#path)
        if (!existsSync(dir)) await mkdir(dir, { recursive: true })
        this.#open = await open(this.#path, "a")
      }
      await this.#open.writeFile(entries.join("\n") + "\n")
    } catch (err) {
      console.error(`[alone-router] request log write failed: ${err}`)
    }
  }

  async flush(): Promise<void> {
    if (this.#scheduled) {
      this.#scheduled = false
      await this.#drain()
    }
  }

  /** Rotate the log when it grows past the entry hint (renames to `.old`, starts fresh). */
  async rotate(maxEntriesHint = 20_000): Promise<void> {
    if (!this.#path || !existsSync(this.#path)) return
    const lines = (await readFile(this.#path, "utf-8").catch(() => "")).split("\n").filter(Boolean)
    if (lines.length <= maxEntriesHint) return
    await this.#closeOpen()
    await rename(this.#path, `${this.#path}.old`)
  }

  async #closeOpen(): Promise<void> {
    await this.#open?.close().catch(() => {})
    this.#open = null
  }

  async close(): Promise<void> {
    await this.flush()
    await this.#closeOpen()
  }
}
