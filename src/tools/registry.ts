import type { Tool, ToolContext, ToolRegistry, ToolResult } from "./types.js"
import { createFileTools } from "./file.js"
import { createSearchTools } from "./search.js"
import { createShellTools } from "./shell.js"
import { createGitTools } from "./git.js"
import { createWebTools } from "./web.js"

export interface ToolRegistryOptions {
  cwd: string
  allowList: string[]
  maxOutputChars?: number
  shell?: {
    allowCommands: string[]
    allowAll?: boolean
  }
  web?: {
    searchBaseUrl?: string
    allowedHosts?: string[]
  }
  log?: (msg: string) => void
}

export class StandardToolRegistry implements ToolRegistry {
  #tools = new Map<string, Tool>()
  #ctx: ToolContext

  constructor(opts: ToolRegistryOptions) {
    this.#ctx = {
      cwd: opts.cwd,
      maxOutputChars: opts.maxOutputChars ?? 8000,
      log: opts.log ?? (() => {}),
    }
    const allowed = new Set(opts.allowList)
    const add = (tool: Tool) => {
      if (allowed.has(tool.name)) this.#tools.set(tool.name, tool)
    }

    for (const t of createFileTools(this.#ctx)) add(t)
    for (const t of createSearchTools(this.#ctx)) add(t)
    for (const t of createShellTools(this.#ctx, opts.shell ?? { allowCommands: [], allowAll: false })) add(t)
    for (const t of createGitTools(this.#ctx)) add(t)
    for (const t of createWebTools(this.#ctx, opts.web)) add(t)
  }

  has(name: string): boolean { return this.#tools.has(name) }
  list(): string[] { return [...this.#tools.keys()] }
  get(name: string): Tool | undefined { return this.#tools.get(name) }

  async execute(name: string, args: Record<string, unknown>, ctx?: ToolContext): Promise<ToolResult> {
    const tool = this.#tools.get(name)
    if (!tool) return { ok: false, output: `Unknown tool: ${name}`, error: `Unknown tool: ${name}` }
    return tool.execute(args, ctx ?? this.#ctx)
  }
}
