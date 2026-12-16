import { Fragment, useMemo, useState, type ReactNode } from 'react'
import { ArrowRight } from 'lucide-react'
import { Badge, CountryGlyph, SegmentedControl } from '../../components'
import { COUNTRY_IDS, COUNTRY_NAMES, type CountryId } from '../../lib/countries'
import { formatNumber, titleCase } from '../../lib/format'
import { domainLabel } from '../../lib/world'
import { cn } from '../../lib/cn'
import type { LeverChange, MetaPayload, PolicyLever } from '../../types/contracts'

/* Helpers shared by the Capitol, Laws and Court views. */

export function CountrySwitch({ value, onChange }: { value: CountryId; onChange: (c: CountryId) => void }) {
  return (
    <SegmentedControl
      label="Country"
      value={value}
      onChange={onChange}
      options={COUNTRY_IDS.map((c) => ({
        value: c,
        label: (
          <span className="inline-flex items-center gap-1.5">
            <CountryGlyph country={c} />
            {COUNTRY_NAMES[c]}
          </span>
        ),
      }))}
    />
  )
}

/* ---------- Values ---------- */
export function formatLeverValue(v: boolean | number | string | undefined, lever?: Pick<PolicyLever, 'unit' | 'type'>): string {
  if (v === undefined || v === null) return '–'
  if (typeof v === 'boolean') return v ? 'On' : 'Off'
  if (typeof v === 'number') {
    const text = formatNumber(v, Number.isInteger(v) ? 0 : Math.abs(v) < 10 ? 2 : 1)
    const u = lever?.unit
    if (!u) return text
    if (u === '$') return `$${text}`
    if (u === '%') return `${text}%`
    if (u.startsWith('index')) return `${text} pts`
    return `${text} ${u}`
  }
  return titleCase(v)
}

export function useLeverMap(meta: Pick<MetaPayload, 'levers'>) {
  return useMemo(() => new Map(meta.levers.map((l) => [l.id, l])), [meta.levers])
}

/** Lever changes as "Name: old -> new", with units and the phase-in period. */
export function LeverChangeList({ changes, levers, empty = 'No policy instruments change.' }: { changes: LeverChange[]; levers: Map<string, PolicyLever>; empty?: string }) {
  if (!changes.length) return <p className="text-sm text-ink-3">{empty}</p>
  return (
    <ul className="divide-y divide-line rounded-lg border border-line">
      {changes.map((c, i) => {
        const l = levers.get(c.lever_id)
        return (
          <li key={`${c.lever_id}-${i}`} className="px-3 py-2">
            <div className="flex items-start justify-between gap-3">
              <span className="min-w-0 text-sm text-ink">{l?.name ?? titleCase(c.lever_id)}</span>
              <span className="num flex shrink-0 items-center gap-1.5 text-sm">
                <span className="text-ink-2">{formatLeverValue(c.from_value, l)}</span>
                <ArrowRight size={12} className="text-ink-3" aria-label="to" />
                <span className="font-medium text-ink">{formatLeverValue(c.to_value, l)}</span>
              </span>
            </div>
            <div className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-ink-3">
              {l && <span>{domainLabel(l.domain)}</span>}
              <span>{c.phase_in_years > 0 ? `Phased in over ${c.phase_in_years} ${c.phase_in_years === 1 ? 'year' : 'years'}` : 'Takes effect at once'}</span>
              {c.struck_month != null && <span className="text-bad">Struck by the court</span>}
            </div>
          </li>
        )
      })}
    </ul>
  )
}

/** Budget impact is stored as percent of GDP per year. */
export function formatBudget(v: number): string {
  if (!Number.isFinite(v) || Math.abs(v) < 0.005) return 'No net budget effect'
  return `${v > 0 ? '+' : '−'}${Math.abs(v).toFixed(2)}% of GDP per year`
}

/* ---------- Text ---------- */
/** Long plain text clamped with a toggle so drawers keep a stable length. */
export function LongText({ text, lines = 8, className }: { text: string; lines?: number; className?: string }) {
  const [open, setOpen] = useState(false)
  const long = text.length > lines * 95 || text.split('\n').length > lines
  if (!text) return <p className="text-sm text-ink-3">No text recorded.</p>
  return (
    <div>
      <p
        className={cn('whitespace-pre-wrap break-words text-sm leading-relaxed text-ink-2', className)}
        style={!open && long ? { display: '-webkit-box', WebkitLineClamp: lines, WebkitBoxOrient: 'vertical', overflow: 'hidden' } : undefined}
      >
        {text}
      </p>
      {long && (
        <button type="button" className="mt-1 text-xs font-medium text-accent-ink hover:underline" onClick={() => setOpen((o) => !o)}>
          {open ? 'Show less' : 'Show full text'}
        </button>
      )}
    </div>
  )
}

function inline(text: string): ReactNode[] {
  return text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((part, i) => {
    if (part.startsWith('`') && part.endsWith('`') && part.length > 2) return <code key={i} className="rounded bg-sunken px-1 py-0.5 font-mono text-[0.85em] text-ink">{part.slice(1, -1)}</code>
    if (part.startsWith('**') && part.endsWith('**') && part.length > 4) return <strong key={i} className="font-semibold text-ink">{part.slice(2, -2)}</strong>
    return <Fragment key={i}>{part}</Fragment>
  })
}

/** Minimal markdown: headings, numbered and bulleted lists, paragraphs, code and bold spans. */
export function Markdown({ text }: { text: string }) {
  const blocks = useMemo(() => {
    const out: ReactNode[] = []
    let list: { ordered: boolean; items: string[] } | null = null
    let para: string[] = []
    const flushPara = () => {
      if (para.length) out.push(<p key={out.length} className="my-2 text-sm leading-relaxed text-ink-2">{inline(para.join(' '))}</p>)
      para = []
    }
    const flushList = () => {
      if (!list) return
      const Tag = list.ordered ? 'ol' : 'ul'
      out.push(
        <Tag key={out.length} className={cn('my-2 space-y-1 pl-5 text-sm leading-relaxed text-ink-2', list.ordered ? 'list-decimal' : 'list-disc')}>
          {list.items.map((it, i) => <li key={i}>{inline(it)}</li>)}
        </Tag>,
      )
      list = null
    }
    for (const raw of text.split('\n')) {
      const line = raw.trimEnd()
      const h = /^(#{1,4})\s+(.*)$/.exec(line)
      const ol = /^\s*\d+[.)]\s+(.*)$/.exec(line)
      const ul = /^\s*[-*]\s+(.*)$/.exec(line)
      if (h) {
        flushPara(); flushList()
        const level = h[1].length
        out.push(<h3 key={out.length} className={cn('font-semibold text-ink', level === 1 ? 'mb-1 mt-2 text-lg' : level === 2 ? 'mt-5 text-base' : 'mt-3 text-sm')}>{inline(h[2])}</h3>)
      } else if (ol || ul) {
        flushPara()
        const ordered = !!ol
        if (!list || list.ordered !== ordered) { flushList(); list = { ordered, items: [] } }
        list.items.push((ol ?? ul)![1])
      } else if (!line.trim()) {
        flushPara(); flushList()
      } else {
        flushList(); para.push(line.trim())
      }
    }
    flushPara(); flushList()
    return out
  }, [text])
  return <div>{blocks}</div>
}

/* ---------- Layout bits ---------- */
export function Section({ title, hint, children, className }: { title: ReactNode; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn('mt-6 first:mt-0', className)}>
      <div className="mb-2 flex items-baseline justify-between gap-3">
        <h3 className="text-sm font-semibold text-ink">{title}</h3>
        {hint && <span className="text-xs text-ink-3">{hint}</span>}
      </div>
      {children}
    </section>
  )
}

export function Pager({ page, pages, onPage, total, label = 'items' }: { page: number; pages: number; onPage: (p: number) => void; total: number; label?: string }) {
  if (pages <= 1) return <div className="h-8 text-xs text-ink-3">{total} {label}</div>
  return (
    <div className="flex h-8 items-center justify-between text-xs text-ink-2">
      <span className="num">{total} {label}</span>
      <div className="flex items-center gap-2">
        <button className="rounded-md border border-line-strong px-2 py-1 hover:bg-sunken disabled:opacity-40" disabled={page <= 0} onClick={() => onPage(page - 1)}>Previous</button>
        <span className="num">Page {page + 1} of {pages}</span>
        <button className="rounded-md border border-line-strong px-2 py-1 hover:bg-sunken disabled:opacity-40" disabled={page >= pages - 1} onClick={() => onPage(page + 1)}>Next</button>
      </div>
    </div>
  )
}

export const TagList = ({ tags }: { tags: string[] }) =>
  tags.length ? <div className="flex flex-wrap gap-1">{tags.map((t) => <Badge key={t}>{titleCase(t)}</Badge>)}</div> : null

/** Plain month label: "Mar 2027" style comes from lib/time; this adds a short "month N" fallback for tooltips. */
export const ordinalYear = (month: number) => (month <= 0 ? 'before the run' : `month ${month}`)
