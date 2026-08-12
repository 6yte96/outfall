import { existsSync, readFileSync } from "node:fs"
import { extname, join, normalize, sep } from "node:path"
import { dashboardAssets } from "./dashboard-assets.js"

const MIME: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".map": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
}

const DIST_CANDIDATES = [
  process.env.ALONE_ROUTER_DASHBOARD_DIR ?? "",
  join(process.cwd(), "dashboard", "dist"),
  join(process.cwd(), "..", "dashboard", "dist"),
].filter(Boolean)

function distRoot(): string | null {
  for (const d of DIST_CANDIDATES) {
    if (existsSync(d)) return d
  }
  return null
}

export interface DashboardFile {
  content: string
  mime: string
}

const FALLBACK_HTML = `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>alone-router</title>
<style>body{background:#0b0f14;color:#d7e0ea;font:14px/1.6 system-ui,sans-serif;display:grid;place-items:center;min-height:100vh}code{background:#151c25;padding:2px 6px;border-radius:6px}</style>
</head>
<body>
<div id="root">
<h1>alone<span style="color:#5b8cff">·</span>router</h1>
<p>Dashboard not built yet — run <code>bun run build:dashboard</code> to compile the React control plane.</p>
</div>
</body>
</html>`

/**
 * Resolve a dashboard asset (path relative to the dist root). Prefers the
 * on-disk dev build at `dashboard/dist`, falls back to the assets embedded
 * into the compiled binary.
 */
export function dashboardFile(rel: string): DashboardFile | null {
  const root = distRoot()
  if (root) {
    const target = normalize(join(root, rel))
    if (target.startsWith(root + sep) && existsSync(target)) {
      const mime = MIME[extname(target)]
      if (mime) return { content: readFileSync(target, "utf-8"), mime }
    }
  }
  const content = dashboardAssets[rel]
  if (content !== undefined) {
    const mime = MIME[extname(rel)] ?? "application/octet-stream"
    return { content, mime }
  }
  if (rel === "index.html") return { content: FALLBACK_HTML, mime: "text/html; charset=utf-8" }
  return null
}