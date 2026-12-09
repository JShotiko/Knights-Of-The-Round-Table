import { describe, it, expect } from 'vitest'
import { mount } from '@vue/test-utils'
import Contribution from './Contribution.vue'

const base = {
  member_id: 'm1',
  label: 'A',
  real_model: 'claude-opus-4-7',
  position: 'Postgres for ACID',
  vote: 'disagree',
  confidence: 8,
  dissent_reason: 'schemaless not great here',
  citations: ["Member B's claim is overrated"],
  free_text: 'Detailed reasoning.',
  tokens_in: 10, tokens_out: 5, cost_usd: 0.001,
}

describe('Contribution', () => {
  it('renders vote, confidence, position, dissent, citations, free text', () => {
    const w = mount(Contribution, { props: { contribution: base } })
    const html = w.html()
    expect(html).toContain('disagree')
    expect(html).toContain('conf 8')
    expect(html).toContain('Postgres for ACID')
    expect(html).toContain('schemaless not great here')
    expect(html).toContain("Member B's claim is overrated")
    expect(html).toContain('Detailed reasoning.')
  })

  it('hides real model name unless showRealNames is true', () => {
    const hidden = mount(Contribution, { props: { contribution: base, showRealNames: false } })
    expect(hidden.html()).not.toContain('claude-opus-4-7')
    const shown = mount(Contribution, { props: { contribution: base, showRealNames: true } })
    expect(shown.html()).toContain('claude-opus-4-7')
  })

  it('omits citations section when empty', () => {
    const w = mount(Contribution, { props: { contribution: { ...base, citations: [] } } })
    expect(w.html()).not.toContain('Citations:')
  })

  it('omits dissent section when reason is empty', () => {
    const w = mount(Contribution, { props: { contribution: { ...base, dissent_reason: '' } } })
    expect(w.html()).not.toContain('Dissent:')
  })

  it('renders free_text as markdown without the duplicated ```json block', () => {
    const free_text = '```json\n{"position": "Postgres"}\n```\n\n**Bold** reasoning\n\n```python\nx = 1\n```'
    const w = mount(Contribution, { props: { contribution: { ...base, free_text } } })
    const text = w.find('.contrib-text')
    expect(text.html()).toContain('<strong>Bold</strong>')
    expect(text.text()).not.toContain('"position"')
    expect(text.text()).toContain('x = 1') // non-JSON code blocks survive
  })

  it('strips a bare leading JSON object too', () => {
    const free_text = '{\n  "position": "Postgres",\n  "citations": ["a}b"]\n}\nPlain *prose* after.'
    const w = mount(Contribution, { props: { contribution: { ...base, free_text } } })
    const text = w.find('.contrib-text')
    expect(text.text()).toBe('Plain prose after.')
    expect(text.html()).toContain('<em>prose</em>')
  })
})
