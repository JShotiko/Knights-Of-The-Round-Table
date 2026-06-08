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

function coerceStringList(val: unknown): string[] {
  if (!Array.isArray(val)) return []
  return val.filter((x): x is string => typeof x === 'string')
}

export function parseStructuredOpinion(raw: string): StructuredOpinion | null {
  if (!raw) return null
  const fenceMatch = raw.match(/```(?:json)?\s*\n?([\s\S]*?)\n?```/i)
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
  // Prefer the JSON's own free_text; fall back to text after the fence so we
  // don't lose reasoning that the model put outside the JSON block.
  const trailing = raw.slice(fenceMatch.index! + fenceMatch[0].length).trim()
  const free_text =
    typeof o.free_text === 'string' && o.free_text.trim()
      ? o.free_text
      : trailing
  return {
    position: o.position,
    pros: coerceStringList(o.pros),
    cons: coerceStringList(o.cons),
    free_text,
  }
}
