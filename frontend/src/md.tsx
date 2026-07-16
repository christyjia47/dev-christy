/** Minimal markdown renderer (headings, lists, bold/italic, blockquote). No deps. */
import { Fragment, ReactNode } from 'react'

function inline(text: string, key: number): ReactNode {
  const parts: ReactNode[] = []
  let rest = text
  let i = 0
  const re = /(\*\*([^*]+)\*\*)|(\*([^*]+)\*)|(`([^`]+)`)/
  while (rest) {
    const m = rest.match(re)
    if (!m || m.index === undefined) { parts.push(rest); break }
    if (m.index > 0) parts.push(rest.slice(0, m.index))
    if (m[2]) parts.push(<strong key={`${key}-${i}`}>{m[2]}</strong>)
    else if (m[4]) parts.push(<em key={`${key}-${i}`}>{m[4]}</em>)
    else if (m[6]) parts.push(<code key={`${key}-${i}`}>{m[6]}</code>)
    rest = rest.slice(m.index + m[0].length)
    i++
  }
  return <Fragment key={key}>{parts}</Fragment>
}

export function Markdown({ text }: { text: string }) {
  const lines = text.split('\n')
  const out: ReactNode[] = []
  let list: ReactNode[] = []
  let k = 0
  const flushList = () => {
    if (list.length) { out.push(<ul key={`ul${k++}`}>{list}</ul>); list = [] }
  }
  for (const line of lines) {
    const h = line.match(/^(#{1,4})\s+(.*)/)
    if (h) {
      flushList()
      const level = h[1].length
      const content = inline(h[2], k++)
      if (level === 1) out.push(<h1 key={`h${k++}`}>{content}</h1>)
      else if (level === 2) out.push(<h2 key={`h${k++}`}>{content}</h2>)
      else if (level === 3) out.push(<h3 key={`h${k++}`}>{content}</h3>)
      else out.push(<h4 key={`h${k++}`}>{content}</h4>)
      continue
    }
    const li = line.match(/^\s*(?:[-*+]|\d+\.)\s+(.*)/)
    if (li) { list.push(<li key={`li${k++}`}>{inline(li[1], k++)}</li>); continue }
    flushList()
    const bq = line.match(/^>\s?(.*)/)
    if (bq) { out.push(<blockquote key={`b${k++}`}>{inline(bq[1], k++)}</blockquote>); continue }
    if (line.trim() === '') continue
    out.push(<p key={`p${k++}`}>{inline(line, k++)}</p>)
  }
  flushList()
  return <div className="md-view">{out}</div>
}
