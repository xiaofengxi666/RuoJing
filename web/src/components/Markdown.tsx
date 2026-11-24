import { createElement, type ReactNode } from 'react'

export function safeLink(value: string) {
  try {
    const url = new URL(value)
    return ['https:', 'http:', 'mailto:'].includes(url.protocol) ? url.href : null
  } catch { return null }
}

function inlineMarkdown(text: string): ReactNode[] {
  const pieces: ReactNode[] = []
  const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|\*[^*\n]+\*|\[[^\]\n]+\]\([^\s)]+\))/g
  let start = 0
  for (const match of text.matchAll(pattern)) {
    const index = match.index ?? 0
    if (index > start) pieces.push(text.slice(start, index))
    const token = match[0], key = `inline-${index}`
    if (token.startsWith('`')) pieces.push(<code key={key}>{token.slice(1, -1)}</code>)
    else if (token.startsWith('**')) pieces.push(<strong key={key}>{token.slice(2, -2)}</strong>)
    else if (token.startsWith('*')) pieces.push(<em key={key}>{token.slice(1, -1)}</em>)
    else {
      const link = /^\[([^\]]+)\]\(([^)]+)\)$/.exec(token)
      const href = link && safeLink(link[2])
      pieces.push(href && link ? <a key={key} href={href} target="_blank" rel="noopener noreferrer">{link[1]}</a> : token)
    }
    start = index + token.length
  }
  if (start < text.length) pieces.push(text.slice(start))
  return pieces
}

export default function Markdown({ content, className = 'knowledge-markdown' }: { content: string; className?: string }) {
  const lines = content.replace(/\r\n?/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  const isBoundary = (line: string) => !line.trim() || /^\s*(```|~~~)/.test(line) || /^(#{1,6})\s|^\s*>|^\s*([-*+]\s|\d+[.)]\s)|^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)
  for (let index = 0; index < lines.length;) {
    const line = lines[index], key = `block-${index}`
    if (!line.trim()) { index++; continue }
    const fence = /^\s*(`{3,}|~{3,})(.*)$/.exec(line)
    if (fence) {
      const body: string[] = []; index++
      while (index < lines.length && !lines[index].trim().startsWith(fence[1])) body.push(lines[index++])
      if (index < lines.length) index++
      blocks.push(<div className="knowledge-code" key={key}>{fence[2].trim() && <small>{fence[2].trim()}</small>}<pre><code>{body.join('\n')}</code></pre></div>)
      continue
    }
    const heading = /^(#{1,6})\s+(.+)$/.exec(line)
    if (heading) { blocks.push(createElement(`h${heading[1].length}`, { key }, inlineMarkdown(heading[2]))); index++; continue }
    if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) { blocks.push(<hr key={key}/>); index++; continue }
    if (/^\s*>/.test(line)) {
      const body: string[] = []
      while (index < lines.length && /^\s*>/.test(lines[index])) body.push(lines[index++].replace(/^\s*>\s?/, ''))
      blocks.push(<blockquote key={key}>{inlineMarkdown(body.join('\n'))}</blockquote>); continue
    }
    const list = /^\s*(?:([-*+])|(\d+)[.)])\s+(.+)$/.exec(line)
    if (list) {
      const ordered = !!list[2], children: ReactNode[] = []
      while (index < lines.length) {
        const entry = /^\s*(?:([-*+])|(\d+)[.)])\s+(.+)$/.exec(lines[index])
        if (!entry || !!entry[2] !== ordered) break
        const task = /^\[([ xX])\]\s*(.*)$/.exec(entry[3])
        children.push(<li key={index} className={task ? 'knowledge-check-item' : undefined}>{task ? <><input type="checkbox" checked={task[1].toLowerCase() === 'x'} disabled aria-label={task[2] || '检查项'}/><span>{inlineMarkdown(task[2])}</span></> : inlineMarkdown(entry[3])}</li>)
        index++
      }
      blocks.push(ordered ? <ol start={Number(list[2])} key={key}>{children}</ol> : <ul key={key}>{children}</ul>); continue
    }
    const body = [line]; index++
    while (index < lines.length && !isBoundary(lines[index])) body.push(lines[index++])
    blocks.push(<p key={key}>{inlineMarkdown(body.join('\n'))}</p>)
  }
  return <article className={className}>{blocks.length ? blocks : <p className="pref-hint">暂无内容</p>}</article>
}
