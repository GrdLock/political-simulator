import { Fragment, type ReactNode } from 'react'

/** Small markdown renderer that only ever creates React elements. Raw HTML in the source is shown as plain text. */

const SAFE_URL = /^(https?:\/\/|mailto:|\/|#)/i

function inline(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(`[^`]+`)|(\*\*[^*]+\*\*)|(\*[^*\s][^*]*\*)|(_[^_\s][^_]*_)|(\[[^\]]+\]\([^)\s]+\))/g
  let last = 0
  let m: RegExpExecArray | null
  let n = 0
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const tok = m[0]
    const key = `${keyBase}-${n++}`
    if (m[1]) out.push(<code key={key} className="rounded bg-sunken px-1 py-0.5 font-mono text-[0.85em]">{tok.slice(1, -1)}</code>)
    else if (m[2]) out.push(<strong key={key}>{inline(tok.slice(2, -2), key)}</strong>)
    else if (m[3] || m[4]) out.push(<em key={key}>{inline(tok.slice(1, -1), key)}</em>)
    else {
      const mm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(tok)
      if (mm && SAFE_URL.test(mm[2])) out.push(<a key={key} href={mm[2]} target={mm[2].startsWith('#') ? undefined : '_blank'} rel="noopener noreferrer nofollow" className="text-accent-ink underline underline-offset-2">{mm[1]}</a>)
      else out.push(mm ? mm[1] : tok)
    }
    last = m.index + tok.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

const isBlockStart = (l: string) => /^(#{1,6}\s|>\s?|```|\s*([-*+]|\d+\.)\s|\s*(-{3,}|\*{3,})\s*$|\|)/.test(l)

const splitRow = (l: string) => l.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim())

export function Markdown({ source }: { source: string }) {
  const lines = source.replace(/\r\n?/g, '\n').split('\n')
  const blocks: ReactNode[] = []
  let i = 0
  let k = 0
  while (i < lines.length) {
    const line = lines[i]
    const key = `b${k++}`
    if (!line.trim()) { i++; continue }
    if (line.startsWith('```')) {
      const buf: string[] = []
      i++
      while (i < lines.length && !lines[i].startsWith('```')) buf.push(lines[i++])
      i++
      blocks.push(<pre key={key} className="scroll-thin overflow-x-auto rounded-lg bg-sunken p-3 font-mono text-xs"><code>{buf.join('\n')}</code></pre>)
      continue
    }
    const h = /^(#{1,6})\s+(.*)$/.exec(line)
    if (h) {
      const lvl = h[1].length
      const cls = lvl === 1 ? 'mt-2 text-xl font-semibold' : lvl === 2 ? 'mt-4 text-lg font-semibold' : 'mt-3 text-base font-semibold'
      const Tag = (`h${Math.min(lvl + 1, 6)}`) as 'h2'
      blocks.push(<Tag key={key} className={cls}>{inline(h[2], key)}</Tag>)
      i++
      continue
    }
    if (/^\s*(-{3,}|\*{3,})\s*$/.test(line)) { blocks.push(<hr key={key} className="border-line" />); i++; continue }
    if (line.startsWith('>')) {
      const buf: string[] = []
      while (i < lines.length && lines[i].startsWith('>')) buf.push(lines[i++].replace(/^>\s?/, ''))
      blocks.push(<blockquote key={key} className="border-l-2 border-line-strong pl-3 text-ink-2">{inline(buf.join(' '), key)}</blockquote>)
      continue
    }
    if (line.startsWith('|') && /^\|?\s*:?-{2,}/.test(lines[i + 1] ?? '')) {
      const head = splitRow(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].startsWith('|')) rows.push(splitRow(lines[i++]))
      blocks.push(
        <div key={key} className="scroll-thin overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead><tr>{head.map((c, j) => <th key={j} className="border-b border-line-strong px-2 py-1 font-medium">{inline(c, `${key}h${j}`)}</th>)}</tr></thead>
            <tbody>{rows.map((r, ri) => <tr key={ri}>{r.map((c, j) => <td key={j} className="border-b border-line px-2 py-1 align-top">{inline(c, `${key}r${ri}c${j}`)}</td>)}</tr>)}</tbody>
          </table>
        </div>,
      )
      continue
    }
    const li = /^\s*([-*+]|\d+\.)\s+/.exec(line)
    if (li) {
      const ordered = /\d/.test(li[1])
      const items: string[] = []
      while (i < lines.length && /^\s*([-*+]|\d+\.)\s+/.test(lines[i])) {
        let text = lines[i++].replace(/^\s*([-*+]|\d+\.)\s+/, '')
        while (i < lines.length && lines[i].trim() && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*+]|\d+\.)\s+/.test(lines[i])) text += ' ' + lines[i++].trim()
        items.push(text)
      }
      const Tag = ordered ? 'ol' : 'ul'
      blocks.push(<Tag key={key} className={ordered ? 'ml-5 list-decimal space-y-1' : 'ml-5 list-disc space-y-1'}>{items.map((t, j) => <li key={j}>{inline(t, `${key}i${j}`)}</li>)}</Tag>)
      continue
    }
    const buf: string[] = []
    while (i < lines.length && lines[i].trim() && (buf.length === 0 || !isBlockStart(lines[i]))) buf.push(lines[i++].trim())
    blocks.push(<p key={key}>{inline(buf.join(' '), key)}</p>)
  }
  return <div className="grid gap-3 break-words text-sm leading-relaxed">{blocks.map((b, j) => <Fragment key={j}>{b}</Fragment>)}</div>
}
