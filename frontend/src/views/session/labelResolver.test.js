import { describe, it, expect } from 'vitest'
import { resolveLabels, inverseLabelMap, extractCitedModels } from './labelResolver'

const labelMap = { m1: 'A', m2: 'B', m3: 'C' }
const memberIdToModel = { m1: 'claude-opus-4-7', m2: 'gpt-5', m3: 'gemini-2.5-flash' }

describe('resolveLabels', () => {
  it('replaces "Member X" with the real model name', () => {
    expect(resolveLabels("Agrees with Member A on memory safety.", labelMap, memberIdToModel))
      .toBe("Agrees with claude-opus-4-7 on memory safety.")
  })

  it("replaces possessive form (A's)", () => {
    expect(resolveLabels("B's argument about performance is wrong.", labelMap, memberIdToModel))
      .toBe("gpt-5's argument about performance is wrong.")
  })

  it('handles multiple labels in one string', () => {
    // The resolver is conservative: only "Member X" or "X's" forms match.
    // A bare "B" sitting in body text isn't resolved, which avoids
    // corrupting prose that happens to contain single uppercase letters.
    const out = resolveLabels(
      "Member A and Member B both ignored C's caveat.",
      labelMap, memberIdToModel,
    )
    expect(out).toContain("claude-opus-4-7")
    expect(out).toContain("gpt-5")
    expect(out).toContain("gemini-2.5-flash's")
  })

  it('does NOT resolve bare letters mid-sentence', () => {
    // "B" alone in body text could be anything — leave it.
    expect(resolveLabels("Member A and B both agreed.", labelMap, memberIdToModel))
      .toBe("claude-opus-4-7 and B both agreed.")
  })

  it("leaves unlabeled letters alone (a single A in body text)", () => {
    // "A list of ideas" should not become "claude-opus-4-7 list of ideas".
    expect(resolveLabels("A list of ideas.", labelMap, memberIdToModel))
      .toBe("A list of ideas.")
  })

  it('passes through empty/missing input', () => {
    expect(resolveLabels('', labelMap, memberIdToModel)).toBe('')
  })

  it('returns input unchanged when labelMap is empty', () => {
    expect(resolveLabels("Member A claimed X.", {}, memberIdToModel))
      .toBe("Member A claimed X.")
  })

  it('handles curly apostrophe in possessive', () => {
    expect(resolveLabels("A’s argument.", labelMap, memberIdToModel))
      .toBe("claude-opus-4-7's argument.")
  })
})

describe('inverseLabelMap', () => {
  it('inverts member_id → label to label → member_id', () => {
    expect(inverseLabelMap({ m1: 'A', m2: 'B' })).toEqual({ A: 'm1', B: 'm2' })
  })
})

describe('extractCitedModels', () => {
  const memberIdToModel = { m1: 'qwen3:8b', m2: 'llama3.1:8b', m3: 'deepseek-r1:8b' }

  it('finds model names referenced in a citation string', () => {
    const cits = ["deepseek-r1:8b's claim that 'ThinkPad is unmatched' is wrong"]
    expect(extractCitedModels(cits, memberIdToModel)).toEqual(['deepseek-r1:8b'])
  })

  it('finds multiple distinct models across multiple texts', () => {
    const texts = [
      "deepseek-r1:8b's argument about Linux compatibility",
      "qwen3:8b's claim about repairability",
    ]
    expect(extractCitedModels(texts, memberIdToModel).sort())
      .toEqual(['deepseek-r1:8b', 'qwen3:8b'])
  })

  it('excludes the speaker itself', () => {
    const texts = ["qwen3:8b's earlier statement", "deepseek-r1:8b's claim"]
    expect(extractCitedModels(texts, memberIdToModel, 'qwen3:8b'))
      .toEqual(['deepseek-r1:8b'])
  })

  it('handles model names with colons (Ollama tags) at word boundaries', () => {
    // The model name contains ":" which would break naive \b — verify the
    // custom boundary works.
    const texts = ["After llama3.1:8b proposed an alternative..."]
    expect(extractCitedModels(texts, memberIdToModel)).toEqual(['llama3.1:8b'])
  })

  it('returns empty when no models are cited', () => {
    expect(extractCitedModels(['no peers mentioned here'], memberIdToModel)).toEqual([])
  })

  it('preserves insertion order across texts', () => {
    const texts = [
      "Then llama3.1:8b agreed...",
      "But qwen3:8b pushed back...",
    ]
    expect(extractCitedModels(texts, memberIdToModel))
      .toEqual(['llama3.1:8b', 'qwen3:8b'])
  })
})
