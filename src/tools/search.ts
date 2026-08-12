import { readdir, readFile } from "node:fs/promises"
import { join, relative, basename } from "node:path"
import type { Tool, ToolContext, ToolResult } from "./types.js"
import { reqStr, truncate } from "./util.js"

async function walk(dir: string, depth: number, maxDepth: number, onFile: (p: string) => void): Promise<void> {
  if (depth > maxDepth) return
  let entries
  try {
    entries = await readdir(dir, { withFileTypes: true })
  } catch {
    return
  }
  for (const e of entries) {
    if (e.name.startsWith(".") && e.isDirectory()) continue
    if (e.isDirectory()) await walk(join(dir, e.name), depth + 1, maxDepth, onFile)
    else if (e.isFile()) onFile(join(dir, e.name))
  }
}

function globToRegExp(glob: string): RegExp {
  const parts = glob.split("/")
  const pattern = parts.map(part => {
    if (part === "**") return ".*"
    return part
      .replace(/[.+^${}()|[\]\\]/g, "\\$&")
      .replace(/\*/g, "[^/]*")
      .replace(/\?/g, "[^/]")
  }).join("/")
  return new RegExp(`^${pattern}$`)
}

export function createSearchTools(ctx: ToolContext): Tool[] {
  const grep: Tool = {
    name: "search.grep",
    description: "Search file contents with a regex. Args: { pattern, path?, glob?, maxResults? }",
    async execute(args): Promise<ToolResult> {
      const pattern = reqStr(args, "pattern")
      if (!pattern) return { ok: false, output: "search.grep requires a pattern", error: "missing pattern" }
      let re: RegExp
      try {
        re = new RegExp(pattern, "i")
      } catch {
        return { ok: false, output: `invalid regex: ${pattern}`, error: "invalid regex" }
      }
      const root = reqStr(args, "path") ?? ctx.cwd
      const glob = reqStr(args, "glob")
      const globRe = glob ? globToRegExp(glob) : null
      const maxResults = Math.min(typeof args.maxResults === "number" ? args.maxResults : 50, 200)
      const files: string[] = []
      await walk(root, 0, 8, p => { files.push(p) })

      const matches: string[] = []
      for (const p of files) {
        if (matches.length >= maxResults) break
        if (globRe && !globRe.test(basename(p)) && !globRe.test(relative(root, p))) continue
        let text
        try {
          text = await readFile(p, "utf-8")
        } catch {
          continue
        }
        for (const [i, line] of text.split("\n").entries()) {
          if (matches.length >= maxResults) break
          if (re.test(line)) matches.push(`${p}:${i + 1}:${line.slice(0, 200)}`)
        }
      }
      const out = matches.length > maxResults
        ? [...matches.slice(0, maxResults), `…${matches.length - maxResults} more matches`]
        : matches
      return { ok: true, output: truncate(ctx, out.join("\n") || "(no matches)") }
    },
  }

  const globTool: Tool = {
    name: "search.glob",
    description: "Find files by glob pattern. Args: { pattern, path?, maxResults? }",
    async execute(args): Promise<ToolResult> {
      const pattern = reqStr(args, "pattern")
      if (!pattern) return { ok: false, output: "search.glob requires a pattern", error: "missing pattern" }
      let re: RegExp
      try {
        re = globToRegExp(pattern)
      } catch {
        return { ok: false, output: `invalid glob: ${pattern}`, error: "invalid glob" }
      }
      const root = reqStr(args, "path") ?? ctx.cwd
      const maxResults = Math.min(typeof args.maxResults === "number" ? args.maxResults : 100, 500)
      const found: string[] = []

      await walk(root, 0, 8, p => {
        if (found.length >= maxResults) return
        if (re.test(relative(root, p)) || re.test(basename(p))) found.push(relative(root, p))
      })

      const out = found.length > maxResults
        ? [...found.slice(0, maxResults), `…${found.length - maxResults} more files`]
        : found
      return { ok: true, output: truncate(ctx, out.join("\n") || "(no files)") }
    },
  }

  return [grep, globTool]
}
