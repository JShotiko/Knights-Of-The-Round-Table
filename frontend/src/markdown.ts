// Render model output (untrusted) as Markdown for v-html. markdown-it with
// html:false escapes raw HTML; DOMPurify is the second line of defence.
import MarkdownIt from 'markdown-it'
import DOMPurify from 'dompurify'

const md = new MarkdownIt({ html: false, linkify: true, breaks: true })

export function renderMarkdown(text: string): string {
  return DOMPurify.sanitize(md.render(text || ''))
}
