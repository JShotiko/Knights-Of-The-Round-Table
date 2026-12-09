// Render model output (untrusted) as Markdown for v-html. markdown-it with
// html:false escapes raw HTML; DOMPurify is the second line of defence.
import MarkdownIt from 'markdown-it'
import DOMPurify from 'dompurify'

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })

export function renderMarkdown(text: string): string {
  return DOMPurify.sanitize(md.render(text || ''))
}

// Plain-text excerpt of Markdown, for previews shown as text (not v-html):
// without this, "**Reasoning:**" shows its asterisks.
export function toPlainText(text: string): string {
  return (text || '')
    .replace(/```[\s\S]*?(```|$)/g, ' ')              // fenced blocks (incl. the JSON block)
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')         // links / images → their text
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+[.)])\s+/gm, '') // headings, quotes, list markers
    .replace(/\*\*|__|[*`]/g, '')                       // emphasis + inline code marks
    .replace(/\s+/g, ' ')
    .trim()
}
