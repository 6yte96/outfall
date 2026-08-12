export interface ToolContext {
  cwd: string
  maxOutputChars: number
  log: (msg: string) => void
}

export interface ToolResult {
  ok: boolean
  output: string
  error?: string
}

export interface Tool {
  name: string
  description: string
  requiresApproval?: boolean
  execute(args: Record<string, unknown>, ctx: ToolContext): Promise<ToolResult>
}

export interface ToolRegistry {
  has(name: string): boolean
  list(): string[]
  get(name: string): Tool | undefined
  execute(name: string, args: Record<string, unknown>, ctx: ToolContext): Promise<ToolResult>
}
