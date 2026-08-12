import { execFile } from "node:child_process"
import { promisify } from "node:util"
import type { Tool, ToolContext, ToolResult } from "./types.js"
import { reqStr, truncate } from "./util.js"

const execFileAsync = promisify(execFile)

async function git(ctx: ToolContext, args: string[]): Promise<{ stdout: string; stderr: string }> {
  return execFileAsync("git", args, { cwd: ctx.cwd, maxBuffer: 4 * 1024 * 1024 })
}

export function createGitTools(ctx: ToolContext): Tool[] {
  const status: Tool = {
    name: "git.status",
    description: "Show git status. Args: {}",
    async execute(): Promise<ToolResult> {
      try {
        const { stdout } = await git(ctx, ["status", "--short"])
        return { ok: true, output: truncate(ctx, stdout || "(clean working tree)") }
      } catch (err) {
        return { ok: false, output: `git.status failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  const diff: Tool = {
    name: "git.diff",
    description: "Show uncommitted changes. Args: { path? }",
    async execute(args): Promise<ToolResult> {
      const path = reqStr(args, "path")
      const cmd = ["diff", "--", ...(path ? [path] : [])]
      try {
        const { stdout } = await git(ctx, cmd)
        return { ok: true, output: truncate(ctx, stdout || "(no changes)") }
      } catch (err) {
        return { ok: false, output: `git.diff failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  const log: Tool = {
    name: "git.log",
    description: "Show recent commits. Args: { count? }",
    async execute(args): Promise<ToolResult> {
      const count = Math.min(typeof args.count === "number" ? args.count : 20, 100)
      try {
        const { stdout } = await git(ctx, ["log", `-${count}`, "--oneline"])
        return { ok: true, output: truncate(ctx, stdout || "(no commits)") }
      } catch (err) {
        return { ok: false, output: `git.log failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  return [status, diff, log]
}
