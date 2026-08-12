import { appendFile, mkdir } from "node:fs/promises"
import { dirname } from "node:path"
import type { AuditEntry } from "./types.js"

export class AuditLogger {
  #path?: string

  constructor(path?: string) {
    this.#path = path
  }

  get enabled(): boolean {
    return Boolean(this.#path)
  }

  async record(entry: AuditEntry): Promise<void> {
    if (!this.#path) return
    try {
      await mkdir(dirname(this.#path), { recursive: true })
      await appendFile(this.#path, `${JSON.stringify(entry)}\n`, "utf-8")
    } catch {
      /* audit logging must never break the request path */
    }
  }
}
