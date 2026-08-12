const DELEGATE_RE = /^DELEGATE\s+(.+)$/m

const REFUSAL_MARKERS = [
  /\bi (can'?t|cannot|am not able to|don'?t have)\b/i,
  /\bi'?m (sorry|just an?|a text[ -]based)/i,
  /\bno (tools|access|permissions)\b/i,
  /\bas an? (ai|assistant|language model)\b/i,
  /here('?s| is) how (to|you)/i,
  /\bstep\s+[0-9]\b/i,
  /\b(run|execute|type) (the|this) (command|script|code)\b/i,
  /\byou (can|need|should|will) (run|install|use|open|type)\b/i,
  /```(?:html|css|javascript|typescript|js|ts|python|sh|bash)\n/i,
]

export function hasDelegateSignal(text: string): boolean {
  return DELEGATE_RE.test(text.trim())
}

export function extractDelegateReason(text: string): string {
  const m = DELEGATE_RE.exec(text.trim())
  return m?.[1]?.trim() ?? "complex task"
}

export function isRefusalOrInstruction(text: string): boolean {
  const lower = text.toLowerCase()
  return REFUSAL_MARKERS.some(re => re.test(lower))
}

export function shouldDelegate(text: string): boolean {
  return hasDelegateSignal(text) || isRefusalOrInstruction(text)
}

export function stripControlTokens(text: string): string {
  return text
    .replace(DELEGATE_RE, "")
    .trim()
}
