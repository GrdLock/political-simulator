import { useMemo, useState } from 'react'
import { CalendarClock } from 'lucide-react'
import { Badge, Card, CountryGlyph, EmptyState, PageHeader, Select, SegmentedControl, Toggle } from '../../components'
import { useConnected, useCurrentMonth, useStartYear } from '../../hooks'
import { useSim } from '../../stores/sim'
import { COUNTRY_IDS, COUNTRY_NAMES, type CountryId } from '../../lib/countries'
import { calendarOf, monthLabel } from '../../lib/time'
import { cn } from '../../lib/cn'
import type { Shock } from '../../types/contracts'
import { sentence } from '../Pulse/common'
import { SHOCK_TYPE_LABEL } from '../../lib/world'

type Kind = 'shock' | 'scandal' | 'law' | 'ruling' | 'election' | 'shutdown' | 'party_switch'
const KIND_LABEL: Record<Kind, string> = { shock: 'Shocks', scandal: 'Scandals', law: 'Enactments', ruling: 'Rulings', election: 'Elections', shutdown: 'Shutdowns', party_switch: 'Party changes' }
const KINDS = Object.keys(KIND_LABEL) as Kind[]

const CHANNEL_WORDS: Record<string, string> = {
  demand: 'consumer and business spending', unemployment: 'unemployment', trust: 'trust in government', capital_destruction: 'damage to buildings and infrastructure',
  emergency_spending: 'emergency spending', environment: 'environmental quality', mortality: 'death rates', health_cost: 'health care costs', tfp: 'productivity', credit: 'credit conditions', inflation: 'inflation',
}
const channelText = (k: string, v: number) => `${v > 0 ? 'Raises' : 'Lowers'} ${CHANNEL_WORDS[k] ?? k.replace(/_/g, ' ')}`
const severityWord = (s: number) => (s < 0.34 ? 'Low' : s < 0.67 ? 'Moderate' : 'High')
const TYPE_LABEL = SHOCK_TYPE_LABEL

interface Item { id: string; month: number; kind: Kind; country: CountryId | null; title: string; detail?: string; shock?: Shock; upcoming?: boolean }

export default function EventsView() {
  const world = useSim((s) => s.world)
  const headlines = useSim((s) => s.feed.headlines)
  const month = useCurrentMonth()
  const connected = useConnected()
  const startYear = useStartYear()
  const [kinds, setKinds] = useState<Set<Kind>>(new Set(KINDS))
  const [country, setCountry] = useState<'all' | CountryId>('all')
  const [upcoming, setUpcoming] = useState(false)

  const items = useMemo<Item[]>(() => {
    if (!world) return []
    const out: Item[] = []
    for (const s of world.shock_schedule) out.push({ id: `shock-${s.id}`, month: s.start_month, kind: s.type === 'scandal' ? 'scandal' : 'shock', country: null, title: s.name, detail: s.description, shock: s, upcoming: s.start_month > month })
    for (const c of COUNTRY_IDS) {
      const cs = world.countries[c]
      if (!cs) continue
      for (const l of Object.values(cs.laws)) {
        out.push({ id: `law-${l.id}`, month: l.enacted_month, kind: 'law', country: c, title: l.title, detail: l.source === 'executive_order' ? 'Executive order.' : l.summary })
        if (l.ended_month !== null && l.status !== 'active') out.push({ id: `lawend-${l.id}`, month: l.ended_month, kind: 'ruling', country: c, title: `${sentence(l.status.replace('_', ' '))}: ${l.title}`, detail: l.court_history.at(-1)?.summary })
      }
      for (const k of Object.values(cs.cases)) if (k.decided_month !== null) out.push({ id: `case-${k.id}`, month: k.decided_month, kind: 'ruling', country: c, title: `${k.name}: ${k.ruling === 'uphold' ? 'law upheld' : k.ruling === 'strike' ? 'law struck down' : k.ruling === 'partial' ? 'law partly struck down' : 'decided'}`, detail: k.majority_summary })
      for (const e of cs.elections) if (e.phase === 'general') out.push({ id: `el-${e.id}`, month: e.month, kind: 'election', country: c, title: `${sentence(e.kind)} general election`, detail: e.summary })
    }
    for (const h of headlines) if (h.country && /shutdown|reopens/i.test(h.text)) out.push({ id: `hl-${h.id}`, month: h.month, kind: 'shutdown', country: h.country, title: h.text.replace(/^Country [RDL]:\s*/, '') })
    for (const h of headlines) if (h.kind === 'party_switch') out.push({ id: `hl-${h.id}`, month: h.month, kind: 'party_switch', country: h.country, title: h.text.replace(/^Country [RDL]:\s*/, '') })
    return out
  }, [world, headlines, month])

  const visible = useMemo(() => {
    const seen = new Set<string>()
    return items
      .filter((i) => kinds.has(i.kind) && (country === 'all' || i.country === null || i.country === country) && (upcoming || !i.upcoming) && i.month <= (world?.run_config.years ?? 20) * 12)
      .filter((i) => (seen.has(i.id) ? false : (seen.add(i.id), true)))
      .sort((a, b) => a.month - b.month || (a.country ?? '').localeCompare(b.country ?? ''))
  }, [items, kinds, country, upcoming, world])

  const groups = useMemo(() => {
    const m = new Map<number, Item[]>()
    for (const i of visible) { const y = calendarOf(i.month, startYear).year; m.set(y, [...(m.get(y) ?? []), i]) }
    return [...m.entries()]
  }, [visible, startYear])

  const jump = (y: string) => document.getElementById(`year-${y}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  const toggleKind = (k: Kind) => setKinds((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n })

  return (
    <>
      <PageHeader title="Events" description="Shocks hit all three countries at the same time and with the same size. Country events are what each government and its institutions did." />
      <div className="grid gap-4 px-5 pb-6 pt-4">
        <Card bodyClassName="flex flex-wrap items-center gap-x-6 gap-y-3">
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Event types">
            {KINDS.filter((k) => connected || k !== 'party_switch').map((k) => (
              <button key={k} aria-pressed={kinds.has(k)} onClick={() => toggleKind(k)} className={cn('rounded-full border px-2.5 py-0.5 text-xs transition-colors', kinds.has(k) ? 'border-accent bg-accent-soft text-ink' : 'border-line text-ink-3 hover:text-ink')}>{KIND_LABEL[k]}</button>
            ))}
          </div>
          <SegmentedControl size="sm" label="Country" value={country} onChange={setCountry} options={[{ value: 'all', label: 'All' }, ...COUNTRY_IDS.map((c) => ({ value: c, label: <span className="inline-flex items-center gap-1.5"><CountryGlyph country={c} />{c}</span> }))]} />
          <Toggle checked={upcoming} onChange={setUpcoming} label="Show scheduled shocks" />
          <label className="ml-auto flex items-center gap-2 text-xs text-ink-2">Jump to year
            <Select aria-label="Jump to year" value="" onChange={(e) => e.target.value && jump(e.target.value)} className="h-7 w-auto text-xs" disabled={groups.length === 0}>
              <option value="">Choose</option>
              {groups.map(([y]) => <option key={y} value={y}>{y}</option>)}
            </Select>
          </label>
        </Card>

        {groups.length === 0 ? (
          <Card><EmptyState icon={<CalendarClock size={22} />} title="No events yet" description="Shocks, enactments, rulings and elections appear here as the run advances. Check that the filters include them." className="py-10" /></Card>
        ) : (
          <div className="grid gap-5">
            {groups.map(([y, list]) => (
              <section key={y} id={`year-${y}`} className="scroll-mt-4">
                <h2 className="num mb-2 text-sm font-semibold text-ink-2">{y}</h2>
                <ol className="relative ml-[5.25rem] grid gap-2 border-l border-line-strong pl-5">
                  {list.map((i) => <TimelineItem key={i.id} item={i} startYear={startYear} />)}
                </ol>
              </section>
            ))}
          </div>
        )}
      </div>
    </>
  )
}

function TimelineItem({ item: i, startYear }: { item: Item; startYear: number }) {
  const s = i.shock
  return (
    <li className="relative">
      <span className="num absolute -left-[6.5rem] top-2.5 w-[4.5rem] text-right text-xs text-ink-3">{monthLabel(i.month, startYear)}</span>
      <span aria-hidden className={cn('absolute -left-[26px] top-3 h-2.5 w-2.5 rounded-full border-2 bg-solid', i.country === null ? 'border-ink-2' : 'border-line-strong')} style={i.country ? { borderColor: `var(--c-${i.country})`, borderRadius: i.country === 'D' ? 3 : i.country === 'L' ? 2 : 9999, transform: i.country === 'L' ? 'rotate(45deg)' : undefined } : undefined} />
      <div className={cn('rounded-lg border px-3 py-2', s ? 'glass border-line-strong' : 'border-line bg-sunken/40', i.upcoming && 'border-dashed opacity-80')}>
        <div className="flex flex-wrap items-center gap-2">
          {i.country ? <span className="inline-flex items-center gap-1.5 text-xs text-ink-2" title={COUNTRY_NAMES[i.country]}><CountryGlyph country={i.country} size={9} />{i.country}</span> : <Badge title="Affects all three countries">All countries</Badge>}
          <Badge>{s ? TYPE_LABEL[s.type] : sentence(i.kind)}</Badge>
          {i.upcoming && <Badge tone="warn">Scheduled</Badge>}
          <span className="min-w-0 break-words text-sm font-medium">{i.title}</span>
        </div>
        {i.detail && <p className="mt-1 break-words text-sm text-ink-2">{i.detail}</p>}
        {s && (
          <div className="mt-2 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1.5 text-xs text-ink-2">
            <div className="flex items-center gap-2">
              <span>Severity</span>
              <span className="h-1.5 w-20 overflow-hidden rounded-full bg-sunken" role="img" aria-label={`Severity ${severityWord(s.severity)}`}><span className="block h-full rounded-full bg-ink-2" style={{ width: `${Math.round(s.severity * 100)}%` }} /></span>
              <span className="text-ink">{severityWord(s.severity)}</span>
            </div>
            <div>Lasts {s.duration_months} {s.duration_months === 1 ? 'month' : 'months'}, ending {monthLabel(s.start_month + s.duration_months, startYear)}{s.target_role ? `. Aimed at the ${s.target_role.replace(/_/g, ' ')}.` : '.'}</div>
            {Object.keys(s.effects).length > 0 && <ul className="col-span-2 flex flex-wrap gap-x-4 gap-y-0.5">{Object.entries(s.effects).map(([k, v]) => <li key={k}>{channelText(k, v)}</li>)}</ul>}
          </div>
        )}
      </div>
    </li>
  )
}
