import { readFile, writeFile, mkdir, readdir, unlink } from "node:fs/promises"
import { join } from "node:path"
import type { Tool, ToolContext, ToolResult } from "./types.js"
import { reqStr, truncate, clampPath } from "./util.js"

export function createFileTools(ctx: ToolContext): Tool[] {
  const read: Tool = {
    name: "file.read",
    description: "Read a file from the workspace. Args: { path }",
    async execute(args): Promise<ToolResult> {
      const path = reqStr(args, "path")
      if (!path) return { ok: false, output: "file.read requires a path", error: "missing path" }
      try {
        const text = await readFile(clampPath(ctx, path), "utf-8")
        return { ok: true, output: truncate(ctx, text) }
      } catch (err) {
        return { ok: false, output: `file.read failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  const write: Tool = {
    name: "file.write",
    description: "Create or overwrite a file. Args: { path, content }",
    requiresApproval: true,
    async execute(args): Promise<ToolResult> {
      const path = reqStr(args, "path")
      const content = reqStr(args, "content")
      if (!path || content === null) return { ok: false, output: "file.write requires path and content", error: "missing args" }
      try {
        await mkdir(join(clampPath(ctx, path), ".."), { recursive: true })
        await writeFile(clampPath(ctx, path), content, "utf-8")
        return { ok: true, output: `wrote ${path} (${content.length} chars)` }
      } catch (err) {
        return { ok: false, output: `file.write failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  const list: Tool = {
    name: "file.list",
    description: "List files in a directory. Args: { path, depth? }",
    async execute(args): Promise<ToolResult> {
      const path = reqStr(args, "path") ?? "."
      const depth = Math.min(typeof args.depth === "number" ? Math.floor(args.depth) : 2, 4)
      try {
        const out: string[] = []
        const walk = async (dir: string, d: number) => {
          if (d > depth) return
          const entries = await readdir(dir, { withFileTypes: true })
          for (const e of entries) {
            if (e.name.startsWith(".") && e.isDirectory()) continue
            if (e.isDirectory()) await walk(join(dir, e.name), d + 1)
            else out.push(join(dir, e.name))
          }
        }
        await walk(clampPath(ctx, path), 0)
        return { ok: true, output: truncate(ctx, out.join("\n")) }
      } catch (err) {
        return { ok: false, output: `file.list failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  const del: Tool = {
    name: "file.delete",
    description: "Delete a file. Args: { path }",
    requiresApproval: true,
    async execute(args): Promise<ToolResult> {
      const path = reqStr(args, "path")
      if (!path) return { ok: false, output: "file.delete requires a path", error: "missing path" }
      try {
        await unlink(clampPath(ctx, path))
        return { ok: true, output: `deleted ${path}` }
      } catch (err) {
        return { ok: false, output: `file.delete failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  return [read, write, list, del]
}
