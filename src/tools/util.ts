import type { ToolContext } from "./types.js"

export function reqStr(args: Record<string, unknown>, key: string): string | null {
  const v = args[key]
  return typeof v === "string" && v.length > 0 ? v : null
}

export function optStr(args: Record<string, unknown>, key: string, fallback = ""): string {
  const v = args[key]
  return typeof v === "string" ? v : fallback
}

export function optNum(args: Record<string, unknown>, key: string, fallback = 0): number {
  const v = args[key]
  return typeof v === "number" && Number.isFinite(v) ? v : fallback
}

export function truncate(ctx: ToolContext, text: string): string {
  return text.length > ctx.maxOutputChars ? `${text.slice(0, ctx.maxOutputChars)}…[truncated]` : text
}

export function clampPath(ctx: ToolContext, p: string): string {
  if (p.startsWith("/")) return p
  if (p.startsWith("~")) return `${process.env.HOME ?? ctx.cwd}${p.slice(1)}`
  return `${ctx.cwd}/${p}`
}
