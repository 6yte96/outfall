import { execFile } from "node:child_process"
import { promisify } from "node:util"
import type { Tool, ToolContext, ToolResult } from "./types.js"
import { reqStr, truncate } from "./util.js"

const execFileAsync = promisify(execFile)

export function createShellTools(ctx: ToolContext, cfg: { allowCommands: string[]; allowAll?: boolean }): Tool[] {
  const run: Tool = {
    name: "shell.run",
    description: "Run a shell command. Args: { command, args?, timeoutMs? }",
    requiresApproval: true,
    async execute(args): Promise<ToolResult> {
      const cmd = reqStr(args, "command")
      if (!cmd) return { ok: false, output: "shell.run requires a command", error: "missing command" }
      if (!cfg.allowAll && !cfg.allowCommands.includes(cmd)) {
        return {
          ok: false,
          output: `shell.run denied: "${cmd}" is not in the allow-list`,
          error: "command not allowed",
        }
      }
      const raw = Array.isArray(args.args) ? args.args.filter(a => typeof a === "string") : []
      const timeoutMs = typeof args.timeoutMs === "number" ? args.timeoutMs : 30_000
      try {
        const { stdout, stderr } = await execFileAsync(cmd, raw, {
          cwd: ctx.cwd,
          timeout: timeoutMs,
          maxBuffer: 4 * 1024 * 1024,
          shell: true,
        })
        const out = [stdout, stderr].filter(Boolean).join("\n").trim()
        return { ok: true, output: truncate(ctx, out || "(no output)") }
      } catch (err) {
        const e = err as { stdout?: string; stderr?: string; message?: string }
        const detail = [e.stdout, e.stderr, e.message].filter(Boolean).join("\n").trim()
        return { ok: false, output: truncate(ctx, detail || String(err)), error: String(err) }
      }
    },
  }

  const env: Tool = {
    name: "shell.env",
    description: "List non-secret environment variable names. Args: {}",
    async execute(): Promise<ToolResult> {
      const keys = Object.keys(process.env)
        .filter(k => !/(key|secret|token|password|auth|credential)/i.test(k))
        .sort()
      return { ok: true, output: keys.join("\n") }
    },
  }

  return [run, env]
}
