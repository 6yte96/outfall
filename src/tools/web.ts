import type { Tool, ToolContext, ToolResult } from "./types.js"
import { reqStr, truncate } from "./util.js"

export interface WebToolOptions {
  searchBaseUrl?: string
  allowedHosts?: string[]
}

export function createWebTools(ctx: ToolContext, opts?: WebToolOptions): Tool[] {
  const fetchTool: Tool = {
    name: "web.fetch",
    description: "Fetch a URL and return its text content. Args: { url, maxChars? }",
    async execute(args): Promise<ToolResult> {
      const url = reqStr(args, "url")
      if (!url) return { ok: false, output: "web.fetch requires a url", error: "missing url" }
      let parsed: URL
      try {
        parsed = new URL(url)
      } catch {
        return { ok: false, output: `invalid url: ${url}`, error: "invalid url" }
      }
      if (parsed.protocol !== "https:" && parsed.protocol !== "http:") {
        return { ok: false, output: "only http(s) URLs are allowed", error: "protocol denied" }
      }
      if (opts?.allowedHosts?.length && !opts.allowedHosts.includes(parsed.hostname)) {
        return { ok: false, output: `host not allowed: ${parsed.hostname}`, error: "host denied" }
      }
      try {
        const res = await fetch(parsed, { signal: AbortSignal.timeout(15_000) })
        const text = await res.text()
        return { ok: res.ok, output: truncate(ctx, text), error: res.ok ? undefined : `HTTP ${res.status}` }
      } catch (err) {
        return { ok: false, output: `web.fetch failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  const search: Tool = {
    name: "web.search",
    description: "Search the web. Args: { query, maxResults? }",
    async execute(args): Promise<ToolResult> {
      const query = reqStr(args, "query")
      if (!query) return { ok: false, output: "web.search requires a query", error: "missing query" }
      const base = opts?.searchBaseUrl
      if (!base) {
        return {
          ok: false,
          output: "web.search is not configured (set tools.web.searchBaseUrl)",
          error: "not configured",
        }
      }
      const maxResults = Math.min(typeof args.maxResults === "number" ? args.maxResults : 8, 20)
      try {
        const url = new URL(base)
        url.searchParams.set("q", query)
        url.searchParams.set("max", String(maxResults))
        const res = await fetch(url, { signal: AbortSignal.timeout(15_000) })
        if (!res.ok) return { ok: false, output: `web.search failed: HTTP ${res.status}`, error: `HTTP ${res.status}` }
        const text = await res.text()
        return { ok: true, output: truncate(ctx, text) }
      } catch (err) {
        return { ok: false, output: `web.search failed: ${(err as Error).message}`, error: String(err) }
      }
    },
  }

  return [fetchTool, search]
}
