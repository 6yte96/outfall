/**
 * Tool-output compressor (RTK-inspired). Big tool outputs — git diffs, file
 * listings, grep results, logs — dominate the worker's context window long
 * before an LLM ever sees them. These filters shrink that text with minimal
 * information loss, before it re-enters the worker context.
 *
 * Safe by design: detection is a cheap peek, every filter is lossless-ish and
 * capped, and if compression would make the output LARGER the original is kept.
 * Errors never escape — a failure falls back to the original text.
 */

export type CompressionFilter =
  | "git-diff"
  | "listing"
  | "grep"
  | "dedup"
  | "smart-truncate"
  | "none"

export interface CompressionResult {
  text: string
  filter: CompressionFilter
  savedChars: number
}

export interface CompressOptions {
  /** Only compress when text is strictly longer than this. Default 4000. */
  maxInputChars?: number
}

const DEFAULT_MAX = 4000
const MARKER = (n: number) => `\n... ${n} lines omitted (compressed)\n`

const splitLines = (t: string): string[] => t.split("\n")
const joinLines = (ls: string[]): string => ls.join("\n")

/** Keep head + tail of a line list around a marker. */
function headTail(ls: string[], head: number, tail: number): string[] {
  if (ls.length <= head + tail) return ls
  return [
    ...ls.slice(0, head),
    MARKER(ls.length - head - tail).trim(),
    ...ls.slice(ls.length - tail),
  ]
}

function detect(text: string): CompressionFilter {
  const head = text.slice(0, 1024)
  if (/^diff --git \S/m.test(head) && /^(@@|index |--- a\/|\+\+\+ b\/)/m.test(head)) {
    return "git-diff"
  }
  if (/^[^:\s]+:\d{1,6}:.+/m.test(head) && /\n/.test(head)) return "grep"
  const lines = splitLines(head).filter(l => l.length > 0)
  if (lines.length >= 4) {
    const singleToken = lines.filter(l => !/\s/.test(l)).length
    if (singleToken >= Math.floor(lines.length / 2)) return "listing"
    const journalish = lines.filter(l => /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{4}-\d{2}-\d{2})/.test(l)).length
    if (journalish >= Math.floor(lines.length / 3)) return "dedup"
    let dupes = 0
    for (let i = 1; i < lines.length; i++) if (lines[i] === lines[i - 1]) dupes++
    if (dupes >= Math.floor(lines.length / 3)) return "dedup"
  }
  return "listing"
}

function filterGitDiff(text: string, maxLines: number): string[] {
  const lines = splitLines(text)
  const out: string[] = []
  let ctxStreak = 0
  for (const line of lines) {
    if (/^diff --git |^index |^new file |^deleted file |^rename |^--- |^\+\+\+ /.test(line)) {
      out.push(line)
      ctxStreak = 0
    } else if (/^@@ /.test(line)) {
      out.push(line)
      ctxStreak = 0
    } else if (/^[+-]/.test(line)) {
      out.push(line)
      ctxStreak = 0
    } else if (/^ /.test(line)) {
      ctxStreak++
      if (ctxStreak <= 3) out.push(line)
    } else {
      out.push(line)
    }
  }
  // Cap total: keep a representative window, note what was skipped.
  if (out.length > maxLines) {
    const headN = Math.floor(maxLines * 0.7)
    const tailN = maxLines - headN
    return headTail(out, headN, tailN)
  }
  return out
}

function filterListing(text: string, maxLines: number): string[] {
  const lines = splitLines(text)
  return headTail(lines, maxLines, maxLines)
}

function filterGrep(text: string, maxLines: number): string[] {
  const out: string[] = []
  const lines = splitLines(text)
  for (const line of lines) {
    const m = /^([^:]+:\d{1,6}:)(.*)$/.exec(line)
    if (m && m[2].length > 260) out.push(`${m[1]}${m[2].slice(0, 260)}…`)
    else out.push(line)
    if (out.length >= maxLines) {
      out.push(MARKER(lines.length - maxLines).trim())
      break
    }
  }
  return out
}

function filterDedup(text: string, maxLines: number): string[] {
  const out: string[] = []
  const lines = splitLines(text)
  let run = 0
  let prev: string | null = null
  const flush = () => {
    if (prev === null) return
    out.push(run > 1 ? `[${run}x] ${prev}` : prev)
    run = 0
    prev = null
  }
  for (const line of lines) {
    if (line === prev) run++
    else {
      flush()
      prev = line
      run = 1
    }
    if (out.length >= maxLines) {
      flush()
      out.push(`... ${lines.length} total lines collapsed (compressed)`)
      return out
    }
  }
  flush()
  return out
}

function smartTruncate(text: string, budget: number): string {
  if (text.length <= budget) return text
  const head = Math.floor(budget * 0.6)
  const tail = budget - head
  return `${text.slice(0, head)}\n... ${text.length - head - tail} chars omitted (compressed) ...\n${text.slice(text.length - tail)}`
}

/** Compress tool output. Never grows the text and never throws. */
export function compressToolOutput(
  text: string,
  opts: CompressOptions = {},
): CompressionResult {
  const threshold = opts.maxInputChars ?? DEFAULT_MAX
  if (text.length <= threshold) return { text, filter: "none", savedChars: 0 }

  try {
    const filter = detect(text)
    let out: string
    let saved: number

    switch (filter) {
      case "git-diff": {
        out = joinLines(filterGitDiff(text, 400))
        break
      }
      case "grep":
        out = joinLines(filterGrep(text, 200))
        break
      case "listing":
        out = joinLines(filterListing(text, 60))
        break
      case "dedup":
        out = joinLines(filterDedup(text, 200))
        break
      default:
        out = smartTruncate(text, threshold)
    }

    saved = text.length - out.length
    if (saved <= 0 || out.trim().length === 0) {
      return { text, filter: "none", savedChars: 0 }
    }
    return { text: out, filter, savedChars: saved }
  } catch {
    return { text, filter: "none", savedChars: 0 }
  }
}