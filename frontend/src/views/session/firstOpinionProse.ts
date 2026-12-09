// Turn a raw first-opinion string into readable prose for plain-text
// rendering contexts (modals, table cells, etc.). The model output can be
// one of three shapes:
//   1. The structured v2 schema we now require — pulled apart and rendered
//      with section headers in plain text.
//   2. A legacy fenced ```json``` block from a model that improvised its
//      own shape (older sessions, qwen-style improvisations) — extract
//      position + dissent_reason if present, fall through to raw otherwise.
//   3. Free prose (legacy llama / gemini output) — return as-is.
//
// Components that want rich rendering (bullets, badges) should call
// parseStructuredOpinion directly instead of this prose helper.

import { parseStructuredOpinion } from './firstOpinionStructured'

function legacyJsonBlock(text: string): { position?: string; dissent_reason?: string; prose?: string } | null {
  const fenceMatch = text.match(/```(?:json)?\s*\n?([\s\S]*?)\n?```/i)
  if (!fenceMatch) return null
  try {
    const obj = JSON.parse(fenceMatch[1])
    if (typeof obj !== 'object' || obj === null) return null
    return {
      position: typeof obj.position === 'string' ? obj.position : undefined,
      dissent_reason: typeof obj.dissent_reason === 'string' ? obj.dissent_reason : undefined,
      prose: text.slice(fenceMatch.index! + fenceMatch[0].length).trim() || undefined,
    }
  } catch {
    return null
  }
}

// Models often start their reasoning with their own "Reasoning:" label.
function withReasoningLabel(text: string): string {
  return /^\W*reasoning\b/i.test(text) ? text : `Reasoning: ${text}`
}

export function formatFirstOpinion(raw: string): string {
  if (!raw) return ''
  // Prefer the structured schema — gives us pros/cons too.
  const v2 = parseStructuredOpinion(raw)
  if (v2) {
    const parts: string[] = [`Position: ${v2.position}`]
    if (v2.pros.length > 0) {
      parts.push('Pros:\n' + v2.pros.map(p => `  • ${p}`).join('\n'))
    }
    if (v2.cons.length > 0) {
      parts.push('Cons:\n' + v2.cons.map(c => `  • ${c}`).join('\n'))
    }
    if (v2.free_text) parts.push(withReasoningLabel(v2.free_text))
    return parts.join('\n\n')
  }
  // Legacy fallback: position + dissent_reason from an arbitrary JSON shape.
  const legacy = legacyJsonBlock(raw)
  if (!legacy) return raw
  const parts: string[] = []
  if (legacy.position) parts.push(`Position: ${legacy.position}`)
  if (legacy.dissent_reason) parts.push(withReasoningLabel(legacy.dissent_reason))
  if (legacy.prose) parts.push(legacy.prose)
  return parts.join('\n\n') || raw
}
