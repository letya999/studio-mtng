import DOMPurify from 'dompurify'
import { Marked } from 'marked'

const parser = new Marked({ gfm: true, async: false })
parser.use({ renderer: { html: () => '', image: () => '' } })
const tags = [
  'p', 'div', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ol', 'ul', 'li', 'blockquote', 'pre', 'code',
  'b', 'strong', 'i', 'em', 's', 'del', 'hr', 'br', 'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'input',
]
const attributes = ['href', 'title', 'start', 'align', 'type', 'checked', 'disabled']

function safeHtml(html: string) {
  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS: tags, ALLOWED_ATTR: attributes, ALLOWED_URI_REGEXP: /^https?:\/\//i, ALLOW_DATA_ATTR: false,
    ADD_URI_SAFE_ATTR: ['type', 'align', 'start'],
  })
}

export function renderMarkdown(text: string) {
  return safeHtml(parser.parse(text, { async: false }))
}

function escapeText(text: string) {
  return text.replaceAll('\\', '\\\\').replace(/([\x60*_[\]<>~])/g, '\\$1')
}

function inline(element: Node): string {
  return [...element.childNodes].map((child) => {
    if (!(child instanceof HTMLElement)) return escapeText(child.textContent ?? '')
    const text = inline(child)
    switch (child.tagName) {
      case 'B': case 'STRONG': return text.trim() ? '**' + text.trim() + '**' + (text.endsWith(' ') ? ' ' : '') : text
      case 'I': case 'EM': return text.trim() ? '*' + text.trim() + '*' + (text.endsWith(' ') ? ' ' : '') : text
      case 'S': case 'DEL': return text.trim() ? '~~' + text.trim() + '~~' : text
      case 'CODE': {
        const code = child.textContent ?? ''
        const fence = '\x60'.repeat(Math.max(1, ...(code.match(/\x60+/g) ?? []).map((part) => part.length + 1)))
        const value = code.startsWith('\x60') || code.endsWith('\x60') ? ' ' + code + ' ' : code
        return fence + value + fence
      }
      case 'A': {
        const href = child.getAttribute('href')
        return href && /^https?:\/\//i.test(href) ? '[' + text + '](<' + href.replaceAll('>', '%3E') + '>)' : text
      }
      case 'BR': return '\n'
      case 'INPUT': return ''
      default: return text
    }
  }).join('')
}

function list(element: HTMLOListElement | HTMLUListElement, depth = 0): string {
  let number = element instanceof HTMLOListElement ? element.start : 0
  return [...element.children].filter((item) => item.tagName === 'LI').map((item) => {
    const marker = element.tagName === 'OL' ? `${number++}. ` : '- '
    const checkbox = item.querySelector<HTMLInputElement>(':scope > input[type=checkbox], :scope > p > input[type=checkbox]')
    const task = checkbox ? (checkbox.checked ? '[x] ' : '[ ] ') : ''
    const nested = [...item.children].filter((part) => part instanceof HTMLUListElement || part instanceof HTMLOListElement)
    const line = item.cloneNode(true) as HTMLElement
    line.querySelectorAll('ul, ol').forEach((part) => part.remove())
    const indent = ' '.repeat(depth)
    const text = inline(line).trim().replaceAll('\n', '\n' + indent + ' '.repeat(marker.length))
    return indent + marker + task + text
      + nested.map((part) => '\n' + list(part, depth + marker.length)).join('')
  }).join('\n')
}

const blocks = 'P DIV H1 H2 H3 H4 H5 H6 OL UL TABLE BLOCKQUOTE PRE HR'.split(' ')

export function documentMarkdown(root: HTMLElement | DocumentFragment): string {
  const result: string[] = []
  let pending: Node[] = []
  function finishInline() {
    if (pending.length) {
      const group = document.createDocumentFragment()
      for (const node of pending) group.append(node.cloneNode(true))
      result.push(inline(group).trim())
      pending = []
    }
  }
  for (const node of root.childNodes) {
    if (!(node instanceof HTMLElement) || !blocks.includes(node.tagName)) {
      pending.push(node)
      continue
    }
    finishInline()
    if (node instanceof HTMLTableElement) {
      const rows = [...node.rows].map((row) => [...row.cells].map((cell) =>
        inline(cell).trim().replaceAll('\n', ' ').replaceAll('|', '\\|')))
      const width = Math.max(0, ...rows.map((row) => row.length))
      if (width) {
        rows.splice(1, 0, Array<string>(width).fill('---'))
        result.push(rows.map((row) => '| ' + Array.from({ length: width }, (_, i) => row[i] ?? '').join(' | ') + ' |').join('\n'))
      }
    } else if (node instanceof HTMLUListElement || node instanceof HTMLOListElement) {
      result.push(list(node))
    } else if (/^H[1-6]$/.test(node.tagName)) {
      result.push('#'.repeat(Number(node.tagName[1])) + ' ' + inline(node).trim())
    } else if (node.tagName === 'PRE') {
      const text = node.textContent ?? ''
      const ticks = Math.max(3, ...(text.match(/\x60+/g) ?? []).map((item) => item.length + 1))
      const fence = '\x60'.repeat(ticks)
      result.push(fence + '\n' + text.replace(/\n$/, '') + '\n' + fence)
    } else if (node.tagName === 'BLOCKQUOTE') {
      result.push(documentMarkdown(node).split('\n').map((line) => '> ' + line).join('\n'))
    } else if (node.tagName === 'HR') {
      result.push('---')
    } else {
      result.push(documentMarkdown(node))
    }
  }
  finishInline()
  return result.filter(Boolean).join('\n\n')
}

export function calendarMarkdown(description: string, html: string) {
  if (!/<\/?[a-z][^>]*>/i.test(html)) return description
  const template = document.createElement('template')
  template.innerHTML = safeHtml(html)
  return documentMarkdown(template.content)
}
