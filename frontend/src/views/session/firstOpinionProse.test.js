import { describe, it, expect } from 'vitest'
import { formatFirstOpinion } from './firstOpinionProse'

describe('formatFirstOpinion', () => {
  it('passes through plain prose', () => {
    const raw = 'I would argue that Rust is the best choice for someone with Python experience.'
    expect(formatFirstOpinion(raw)).toBe(raw)
  })

  it('extracts position + reasoning from a fenced ```json block', () => {
    const raw = '```json\n{"position": "Rust is the best option", "agree_with_consensus": true, "dissent_reason": "Performance and safety matter most"}\n```'
    const out = formatFirstOpinion(raw)
    expect(out).toContain('Position: Rust is the best option')
    expect(out).toContain('Reasoning: Performance and safety matter most')
  })

  it('preserves prose that follows the JSON block', () => {
    const raw = '```json\n{"position": "Rust"}\n```\n\n**Detailed defense:** Rust\'s borrow checker prevents entire bug classes.'
    const out = formatFirstOpinion(raw)
    expect(out).toContain('Position: Rust')
    expect(out).toContain('Detailed defense:')
  })

  it('falls back to raw when JSON is malformed', () => {
    const raw = '```json\n{not actually json\n```\nFallback prose'
    expect(formatFirstOpinion(raw)).toBe(raw)
  })

  it('returns empty string for empty input', () => {
    expect(formatFirstOpinion('')).toBe('')
  })

  // Regression for the changedFrom bug: the formatted output must preserve
  // the position token so MemberTrajectory's first-answer-noun extraction
  // can find "Rust" instead of skipping straight to the trailing prose.
  it('keeps the position token reachable via first-noun extraction', () => {
    const raw = '```json\n{"position": "Rust is the best option", "dissent_reason": "x"}\n```\n\n**Day-to-Day Developer Ergonomics:** ...'
    const out = formatFirstOpinion(raw)
    // First non-stopword noun in the output should be "Rust", not "Day-to-Day".
    const firstNoun = /[A-Z][A-Za-z0-9.+_-]{1,40}/.exec(
      out.replace(/^\s*position:\s*/i, '')
    )?.[0]
    expect(firstNoun).toBe('Rust')
  })

  it('does not double the label when the reasoning already starts with one', () => {
    const raw = '```json\n{"position": "Rust"}\n```\n\n**Reasoning:** Rust is fast.'
    const out = formatFirstOpinion(raw)
    expect(out).toContain('**Reasoning:** Rust is fast.')
    expect(out).not.toContain('Reasoning: **Reasoning:**')
  })
})
