export function str(v: string | boolean | undefined): string | undefined {
  return typeof v === "string" ? v : undefined
}

export function num(v: string | boolean | undefined, fallback: number): number {
  const n = typeof v === "string" ? Number(v) : NaN
  return Number.isFinite(n) ? n : fallback
}
