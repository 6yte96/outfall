const TOOL_RE = /^TOOL\s+([a-zA-Z][a-zA-Z0-9_.-]*)(?:\s+(\{.*\}))?\s*$/m

export interface ParsedToolCall {
  name: string
  args: Record<string, unknown>
}

export function extractToolCalls(text: string): ParsedToolCall[] {
  const calls: ParsedToolCall[] = []
  for (const m of text.matchAll(new RegExp(TOOL_RE.source, "gm"))) {
    const name = m[1]
    let args: Record<string, unknown> = {}
    if (m[2]) {
      try {
        args = JSON.parse(m[2])
      } catch {
        continue
      }
    }
    calls.push({ name, args })
  }
  return calls
}

export function stripToolTokens(text: string): string {
  return text
    .split("\n")
    .filter(line => !new RegExp(TOOL_RE.source).test(line))
    .join("\n")
    .trim()
}

export function formatToolResult(name: string, result: string): string {
  return `tool:${name}\n${result}`
}
