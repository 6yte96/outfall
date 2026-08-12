declare module "node-llama-cpp" {
  export function getLlama(options?: { gpu?: string | boolean; logger?: unknown }): Promise<unknown>
  export class LlamaChatSession {
    constructor(options: { contextSequence: unknown; systemPrompt?: string })
    setChatHistory(history: unknown[]): void
    prompt(prompt: string, options: Record<string, unknown>): Promise<string>
    dispose(): void
  }
}
