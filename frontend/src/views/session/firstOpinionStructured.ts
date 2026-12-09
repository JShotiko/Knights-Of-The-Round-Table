// Parse a round-0 first opinion that follows the new structured schema:
//   { "position": "...", "pros": [...], "cons": [...], "free_text": "..." }
// emitted inside a fenced ```json``` block. Returns null when the content
// doesn't contain a parseable block — caller should fall back to the
// legacy free-prose renderer (`formatFirstOpinion`) for those.

export interface StructuredOpinion {
  position: string
  pros: string[]
  cons: string[]
  free_text: string
}

// First fenced code block (```json or bare ```). Shared with Contribution.vue.
export const JSON_FENCE_RE = /```(?:json)?\s*\n?([\s\S]*?)\n?```/i

/** Remove the structured JSON payload (already rendered as position /
 * dissent / citations) from a round contribution: the first fenced block if
 * it holds valid JSON, else a bare leading {...} object — the same two shapes
 * the backend parser accepts. Other code blocks are left alone. */
export function stripJsonBlock(text: string): string {
  const m = text.match(JSON_FENCE_RE)
  if (m) {
    try {
      JSON.parse(m[1])
    } catch {
      return text
    }
    return (text.slice(0, m.index) + text.slice(m.index! + m[0].length)).trim()
  }
  const body = text.trimStart()
  if (!body.startsWith('{')) return text
  // shortcut: tries each '}' as the object's end — quadratic only in the '}' count.
  for (let i = body.indexOf('}'); i !== -1; i = body.indexOf('}', i + 1)) {
    try {
      JSON.parse(body.slice(0, i + 1))
      return body.slice(i + 1).trim()
    } catch { /* not the end of the object yet */ }
  }
  return text
}

function coerceStringList(val: unknown): string[] {
  if (!Array.isArray(val)) return []
  return val.filter((x): x is string => typeof x === 'string')
}

export function parseStructuredOpinion(raw: string): StructuredOpinion | null {
  if (!raw) return null
  const fenceMatch = raw.match(JSON_FENCE_RE)
  if (!fenceMatch) return null
  let obj: unknown
  try {
    obj = JSON.parse(fenceMatch[1])
  } catch {
    return null
  }
  if (typeof obj !== 'object' || obj === null) return null
  const o = obj as Record<string, unknown>
  // Require at least a position string — without it there's nothing to render
  // structurally and we should fall back to legacy prose.
  if (typeof o.position !== 'string' || !o.position.trim()) return null
  // Prefer the JSON's own free_text; otherwise keep the legacy dissent_reason
  // and any text after the fence, so older sessions don't lose their reasoning.
  const trailing = raw.slice(fenceMatch.index! + fenceMatch[0].length).trim()
  const dissent = typeof o.dissent_reason === 'string' ? o.dissent_reason.trim() : ''
  const free_text =
    typeof o.free_text === 'string' && o.free_text.trim()
      ? o.free_text
      : [dissent, trailing].filter(Boolean).join('\n\n')
  return {
    position: o.position,
    pros: coerceStringList(o.pros),
    cons: coerceStringList(o.cons),
    free_text,
  }
}
