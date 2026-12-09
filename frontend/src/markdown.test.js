import { describe, it, expect } from 'vitest'
import { renderMarkdown, toPlainText } from './markdown'

describe('renderMarkdown', () => {
  it('renders bold and lists', () => {
    const html = renderMarkdown('**Rust** wins\n\n- fast\n- safe')
    expect(html).toContain('<strong>Rust</strong>')
    expect(html).toContain('<li>fast</li>')
  })

  it('never emits a <script> element', () => {
    expect(renderMarkdown('hi <script>alert(1)</script>')).not.toContain('<script')
  })

  it('escapes raw HTML instead of rendering it', () => {
    const html = renderMarkdown('<img src=x onerror="alert(1)">')
    expect(html).not.toContain('<img')
    expect(html).toContain('&lt;img')
  })

  it('drops javascript: links', () => {
    expect(renderMarkdown('[x](javascript:alert(1))')).not.toContain('href="javascript:')
  })
})

describe('toPlainText', () => {
  it('strips emphasis, headings, list markers and fenced blocks', () => {
    const src = '## Verdict\n**Reasoning:** pick `Rust`\n- fast\n1. safe\n```json\n{"a":1}\n```'
    expect(toPlainText(src)).toBe('Verdict Reasoning: pick Rust fast safe')
  })

  it('keeps link text and leaves snake_case alone', () => {
    expect(toPlainText('see [the docs](https://x.y) for my_var')).toBe('see the docs for my_var')
  })

  it('handles empty input', () => {
    expect(toPlainText('')).toBe('')
  })
})
