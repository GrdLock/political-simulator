import { useMemo, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Pause, Search } from 'lucide-react'
import { Badge, Button, Card, CountryGlyph, Drawer, EChart, EmptyState, PageHeader, SegmentedControl, Select, formatMetric, useChartTokens, type EChartsOption } from '../../components'
import { useConnected, useMeta, useStartYear } from '../../hooks'
import { useSim } from '../../stores/sim'
import { usePrefs } from '../../stores/prefs'
import { COUNTRY_NAMES, countryInk, type CountryId } from '../../lib/countries'
import { monthLabel } from '../../lib/time'
import { cn } from '../../lib/cn'
import type { Citizen, CitizenPost } from '../../types/contracts'
import { CountrySwitch, INPUT_CLASS, ISSUE_COLORS, sentence } from './common'

type Channel = 'all' | CitizenPost['channel']
type Lean = string

const CHANNEL_LABEL: Record<CitizenPost['channel'], string> = { town_hall: 'Town hall', social_feed: 'Social feed' }
const PARTY_LABEL: Record<Citizen['party_id'], string> = { R: 'Party R', D: 'Party D', L: 'Party L', I: 'Independent' }

/**
 * How to name and filter people. Isolated runs: everyone belongs to the home party, so people are labelled by faction.
 * Connected runs: people can change party, so they are labelled by party (and faction when they have one).
 */
function useLeanLabels(citizens: Record<string, Citizen>) {
  const meta = useMeta()
  const connected = useConnected()
  return useMemo(() => {
    const fm = new Map(meta.factions.map((f) => [f.id, f]))
    const factionName = (c: Citizen) => (c.faction ? fm.get(c.faction)?.name ?? c.faction : '')
    if (!connected) {
      const ids = Array.from(new Set(Object.values(citizens).map((c) => c.faction))).sort()
      return {
        any: 'Any faction', key: (c: Citizen) => c.faction || 'I', label: (c: Citizen) => factionName(c) || 'No faction',
        options: ids.map((id) => ({ value: id || 'I', label: id ? fm.get(id)?.name ?? id : 'No faction' })),
      }
    }
    return {
      any: 'Any party', key: (c: Citizen) => c.party_id,
      label: (c: Citizen) => (c.faction ? `${PARTY_LABEL[c.party_id]}, ${factionName(c)}` : PARTY_LABEL[c.party_id]),
      options: (['R', 'D', 'L', 'I'] as const).map((l) => ({ value: l, label: PARTY_LABEL[l] })),
    }
  }, [meta.factions, connected, citizens])
}

const tone = (s: number) => (s > 0.2 ? 'Positive' : s < -0.2 ? 'Negative' : 'Mixed')

export default function PulseView() {
  const [country, setCountry] = useState<CountryId>('R')
  const cs = useSim((s) => s.world?.countries[country])
  const months = useSim((s) => s.series.months)
  const engine = useSim((s) => s.series.series[country]?.approval)
  const [drawerId, setDrawerId] = useState<string | null>(null)

  return (
    <>
      <PageHeader title="Citizen pulse" description="Posts from persona citizens, approval, top issues and individual persona histories. Personas are simulated people; their posts are generated text." actions={<CountrySwitch value={country} onChange={(c) => { setCountry(c); setDrawerId(null) }} />} />
      <div className="grid gap-4 px-5 pb-6 pt-4">
        {!cs ? (
          <Card><EmptyState title="No data yet" description="Start a run to see citizen activity." /></Card>
        ) : (
          <>
            <div className="grid grid-cols-[minmax(380px,5fr)_7fr] gap-4">
              <Stream country={country} posts={cs.posts} citizens={cs.citizens} onOpen={setDrawerId} />
              <div className="grid min-w-0 gap-4 self-start">
                <ApprovalCard country={country} months={months} engine={engine} polls={cs.polls} />
                <IssuesCard polls={cs.polls} />
              </div>
            </div>
            <div className="grid grid-cols-[5fr_7fr] gap-4">
              <BillSupport country={country} />
              <Directory citizens={cs.citizens} onOpen={setDrawerId} />
            </div>
          </>
        )}
      </div>
      <PersonaDrawer country={country} id={drawerId} onClose={() => setDrawerId(null)} />
    </>
  )
}

/* ---------- Stream ---------- */
function Stream({ country, posts, citizens, onOpen }: { country: CountryId; posts: CitizenPost[]; citizens: Record<string, Citizen>; onOpen: (id: string) => void }) {
  const startYear = useStartYear()
  const [channel, setChannel] = useState<Channel>('all')
  const [lean, setLean] = useState<Lean>('all')
  const [topic, setTopic] = useState('all')
  const [frozen, setFrozen] = useState<CitizenPost[] | null>(null)
  const leans = useLeanLabels(citizens)

  const topics = useMemo(() => Array.from(new Set(posts.map((p) => p.topic))).sort(), [posts])
  const filtered = useMemo(() => {
    const out: CitizenPost[] = []
    for (let i = posts.length - 1; i >= 0 && out.length < 40; i--) {
      const p = posts[i]
      if (channel !== 'all' && p.channel !== channel) continue
      if (topic !== 'all' && p.topic !== topic) continue
      if (lean !== 'all' && (citizens[p.citizen_id] ? leans.key(citizens[p.citizen_id]) : '') !== lean) continue
      out.push(p)
    }
    return out
  }, [posts, channel, topic, lean, citizens, leans])
  const shown = frozen ?? filtered

  return (
    <Card
      title="Live posts"
      subtitle={`${COUNTRY_NAMES[country]}. Newest first. The list holds still while the pointer is over it.`}
      action={frozen ? <Badge tone="warn"><Pause size={11} />Paused</Badge> : <Badge tone="good">Live</Badge>}
      bodyClassName="grid gap-3"
    >
      <div className="flex flex-wrap items-center gap-2">
        <SegmentedControl size="sm" label="Channel" value={channel} onChange={setChannel} options={[{ value: 'all', label: 'All' }, { value: 'town_hall', label: 'Town hall' }, { value: 'social_feed', label: 'Social' }]} />
        <Select aria-label={leans.any} value={lean} onChange={(e) => setLean(e.target.value as Lean)} className="h-7 w-auto text-xs">
          <option value="all">{leans.any}</option>
          {leans.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
        </Select>
        <Select aria-label="Topic" value={topic} onChange={(e) => setTopic(e.target.value)} className="h-7 w-auto max-w-[170px] text-xs">
          <option value="all">All topics</option>
          {topics.map((t) => <option key={t} value={t}>{sentence(t)}</option>)}
        </Select>
      </div>
      <div className="scroll-thin max-h-[560px] min-h-[200px] overflow-y-auto pr-1" onMouseEnter={() => setFrozen(filtered)} onMouseLeave={() => setFrozen(null)}>
        {shown.length === 0 ? (
          <EmptyState title="No posts match" description="Posts appear as personas talk. Try clearing a filter." className="py-8" />
        ) : (
          <ul className="grid">
            <AnimatePresence initial={false}>
              {shown.map((p) => {
                const cit = citizens[p.citizen_id]
                return (
                  <motion.li key={p.id} layout="position" initial={{ opacity: 0, y: -8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.4, ease: 'easeOut' }} className="border-t border-line py-2.5 first:border-t-0">
                    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-3">
                      <CountryGlyph country={country} size={9} />
                      <button onClick={() => onOpen(p.citizen_id)} className="font-medium text-ink hover:underline">{p.citizen_name}</button>
                      {cit && <span>{leans.label(cit)}</span>}
                      <span>{monthLabel(p.month, startYear)}</span>
                      <Badge>{CHANNEL_LABEL[p.channel]}</Badge>
                      <Badge>{sentence(p.topic)}</Badge>
                      <span title={`Sentiment ${p.sentiment.toFixed(2)}`}>{tone(p.sentiment)}</span>
                    </div>
                    <p className="mt-1 break-words text-sm text-ink">{p.text}</p>
                  </motion.li>
                )
              })}
            </AnimatePresence>
          </ul>
        )}
      </div>
    </Card>
  )
}

/* ---------- time-axis helper ---------- */
function useTimeAxis() {
  const t = useChartTokens()
  const startYear = useStartYear()
  return useMemo(() => ({
    t,
    startYear,
    x: (min: number, max: number) => ({
      type: 'value' as const, min, max, interval: Math.max(12, Math.ceil((max - min) / 6 / 12) * 12),
      axisLine: { lineStyle: { color: t.line } }, axisTick: { show: false }, splitLine: { show: false },
      axisLabel: { color: t.ink3, fontSize: 11, hideOverlap: true, formatter: (v: number) => String(startYear + Math.round(v / 12)) },
    }),
    y: (fmt: (v: number) => string, extra: object = {}) => ({
      type: 'value' as const, axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: t.grid } },
      axisLabel: { color: t.ink3, fontSize: 11, formatter: fmt }, ...extra,
    }),
  }), [t, startYear])
}

/* ---------- Approval ---------- */
function ApprovalCard({ country, months, engine, polls }: { country: CountryId; months: number[]; engine?: number[]; polls: { month: number; approval: number }[] }) {
  const meta = useMeta()
  const { t, startYear, x, y } = useTimeAxis()
  const def = meta.metrics.find((m) => m.id === 'approval')
  const sorted = useMemo(() => polls.slice().sort((a, b) => a.month - b.month), [polls])
  const option = useMemo<EChartsOption>(() => {
    const last = Math.max(months[months.length - 1] ?? 0, sorted[sorted.length - 1]?.month ?? 0, 12)
    const eng = (engine ?? []).map((v, i) => [months[i], Number.isFinite(v) ? v : null])
    return {
      grid: { left: 44, right: 16, top: 36, bottom: 28 },
      legend: { top: 0, left: 0, icon: 'roundRect', itemWidth: 14, itemHeight: 3, textStyle: { color: t.ink2, fontSize: 12 }, selectedMode: false },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.line } },
        valueFormatter: (v: unknown) => (typeof v === 'number' ? `${v.toFixed(1)}%` : '–'),
        formatter: (raw: unknown) => {
          const ps = raw as { axisValue: number; seriesName: string; value: [number, number | null]; marker: string }[]
          if (!ps.length) return ''
          const rows = ps.filter((p) => p.value[1] !== null && p.value[1] !== undefined).map((p) => `<div style="display:flex;justify-content:space-between;gap:18px"><span>${p.marker}${p.seriesName}</span><b>${Number(p.value[1]).toFixed(1)}%</b></div>`)
          return `<div style="font-size:12px"><div style="color:${t.ink2};margin-bottom:4px">${monthLabel(Math.round(ps[0].axisValue), startYear)}</div>${rows.join('')}</div>`
        },
      },
      xAxis: x(0, last),
      yAxis: y((v: number) => `${v}%`, { min: 0, max: 100, interval: 25 }),
      series: [
        { name: 'Engine approval', type: 'line', showSymbol: false, data: eng, lineStyle: { width: 2.5, color: t.country[country] }, itemStyle: { color: t.country[country] } },
        { name: 'Persona poll approval', type: 'line', symbol: 'circle', symbolSize: 7, data: sorted.map((p) => [p.month, p.approval]), lineStyle: { width: 1.5, type: 'dashed', color: t.ink2 }, itemStyle: { color: t.surface, borderColor: t.ink2, borderWidth: 2 } },
      ],
    } as EChartsOption
  }, [months, engine, sorted, t, country, startYear, x, y])
  const latestEngine = engine?.length ? engine[engine.length - 1] : NaN
  const latestPoll = sorted[sorted.length - 1]
  return (
    <Card title="Approval" subtitle="Two separate measures. The solid line is the engine's approval metric. The dashed line is a sample poll of persona citizens." bodyClassName="grid gap-2">
      <div className="flex flex-wrap gap-x-6 gap-y-1 text-xs text-ink-2">
        <span>Engine approval: <b className="num text-sm" style={{ color: countryInk(country) }}>{formatMetric(latestEngine, def)}</b></span>
        <span>Persona poll: <b className="num text-sm text-ink">{latestPoll ? `${latestPoll.approval.toFixed(1)}%` : '–'}</b></span>
      </div>
      {months.length < 2 && sorted.length === 0 ? <EmptyState title="No approval data yet" className="py-8" /> : <EChart option={option} height={230} label={`Engine approval and persona poll approval for ${COUNTRY_NAMES[country]}`} />}
      <p className="text-xs text-ink-3">Persona polls are informational. They never change the outcome metrics.</p>
    </Card>
  )
}

/* ---------- Issues ---------- */
function IssuesCard({ polls }: { polls: { month: number; top_issues: unknown[] }[] }) {
  const { t, startYear, x, y } = useTimeAxis()
  const theme = usePrefs((s) => s.theme)
  const data = useMemo(() => {
    const sorted = polls.slice().sort((a, b) => a.month - b.month)
    const rows = sorted.map((p) => ({ month: p.month, shares: Object.fromEntries((p.top_issues as [string, number][]).map(([k, v]) => [k, v])) as Record<string, number> }))
    const totals: Record<string, number> = {}
    for (const r of rows) for (const [k, v] of Object.entries(r.shares)) totals[k] = (totals[k] ?? 0) + v
    const top = Object.entries(totals).sort((a, b) => b[1] - a[1]).slice(0, 6).map(([k]) => k)
    return { rows, top }
  }, [polls])
  const option = useMemo<EChartsOption>(() => {
    const colors = ISSUE_COLORS[theme]
    const last = Math.max(data.rows[data.rows.length - 1]?.month ?? 12, 12)
    const mk = (name: string, color: string, val: (r: (typeof data.rows)[number]) => number) => ({
      name, type: 'line', stack: 'issues', symbol: 'none', smooth: false, emphasis: { focus: 'series' },
      lineStyle: { width: 1, color: t.surface }, itemStyle: { color }, areaStyle: { color, opacity: 0.88 },
      data: data.rows.map((r) => [r.month, val(r) * 100]),
    })
    return {
      grid: { left: 44, right: 16, top: 56, bottom: 28 },
      legend: { top: 0, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, itemGap: 14, textStyle: { color: t.ink2, fontSize: 11 }, selectedMode: false, formatter: (n: string) => sentence(n) },
      tooltip: { trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.line } }, valueFormatter: (v: unknown) => (typeof v === 'number' ? `${v.toFixed(0)}%` : '–') },
      xAxis: x(data.rows[0]?.month ?? 0, last),
      yAxis: y((v: number) => `${v}%`, { min: 0, max: 100, interval: 25 }),
      series: [
        ...data.top.map((k, i) => mk(k, colors[i], (r) => r.shares[k] ?? 0)),
        mk('other', t.ink3, (r) => Object.entries(r.shares).filter(([k]) => !data.top.includes(k)).reduce((a, [, v]) => a + v, 0)),
      ],
    } as EChartsOption
    // startYear only matters through x()
  }, [data, t, theme, x, startYear])
  return (
    <Card title="Top issues over time" subtitle="Share of persona citizens naming each issue in their top priorities, at each poll.">
      {data.rows.length < 2 ? <EmptyState title="Not enough polls yet" description="Polls arrive every few months." className="py-8" /> : <EChart option={option} height={250} label="Stacked area chart of top issues over time" />}
    </Card>
  )
}

/* ---------- Bill support ---------- */
function BillSupport({ country }: { country: CountryId }) {
  const cs = useSim((s) => s.world?.countries[country])
  const rows = useMemo(() => {
    if (!cs) return []
    const latest = cs.polls.slice().sort((a, b) => b.month - a.month).find((p) => Object.keys(p.bill_support).length > 0)
    if (!latest) return []
    const vals = Object.values(latest.bill_support)
    const scale = Math.max(...vals) <= 1 ? 100 : 1
    return Object.entries(latest.bill_support)
      .filter(([id]) => { const b = cs.bills[id]; return !b || !['enacted', 'died', 'vetoed', 'signed'].includes(b.stage) })
      .map(([id, v]) => ({ id, title: cs.bills[id]?.title ?? id, v: v * scale }))
      .sort((a, b) => b.v - a.v)
  }, [cs])
  return (
    <Card title="Pending bill support" subtitle="Share of the persona poll sample that supports each bill still in progress." className="self-start" bodyClassName="grid gap-2.5">
      {rows.length === 0 ? <EmptyState title="No bill polling yet" description="Support appears once pending bills are polled." className="py-6" /> : rows.slice(0, 10).map((r) => (
        <div key={r.id} className="grid gap-1">
          <div className="flex items-baseline justify-between gap-3 text-sm"><span className="min-w-0 truncate" title={r.title}>{r.title}</span><span className="num shrink-0 text-xs text-ink-2">{r.v.toFixed(0)}%</span></div>
          <div className="h-1.5 overflow-hidden rounded-full bg-sunken" role="img" aria-label={`${r.title}: ${r.v.toFixed(0)}% support`}><div className="h-full rounded-full" style={{ width: `${Math.min(100, r.v)}%`, background: 'var(--accent)' }} /></div>
        </div>
      ))}
    </Card>
  )
}

/* ---------- Directory ---------- */
function Directory({ citizens, onOpen }: { citizens: Record<string, Citizen>; onOpen: (id: string) => void }) {
  const leans = useLeanLabels(citizens)
  const connected = useConnected()
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(12)
  const list = useMemo(() => {
    const s = q.trim().toLowerCase()
    return Object.values(citizens).filter((c) => !s || c.name.toLowerCase().includes(s) || c.issue_priorities.some((i) => i.toLowerCase().includes(s)) || Object.values(c.demographics).some((v) => String(v).toLowerCase().includes(s))).sort((a, b) => a.name.localeCompare(b.name))
  }, [citizens, q])
  return (
    <Card title="Persona directory" subtitle={`${Object.keys(citizens).length} personas. Search by name, occupation, region or priority.`} bodyClassName="grid gap-3">
      <label className="relative block">
        <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
        <input value={q} onChange={(e) => { setQ(e.target.value); setLimit(12) }} placeholder="Search personas" aria-label="Search personas" className={INPUT_CLASS} />
      </label>
      {list.length === 0 ? <EmptyState title={q ? 'No personas match' : 'No personas yet'} className="py-6" /> : (
        <>
          <table className="w-full text-left text-sm">
            <thead className="text-xs text-ink-3"><tr><th className="pb-1.5 font-normal">Name</th><th className="pb-1.5 font-normal">{connected ? 'Party' : 'Faction'}</th><th className="pb-1.5 font-normal">Occupation</th><th className="pb-1.5 font-normal">Top priority</th><th className="pb-1.5 text-right font-normal">Approval</th></tr></thead>
            <tbody>
              {list.slice(0, limit).map((c) => (
                <tr key={c.id} className="border-t border-line">
                  <td className="max-w-[160px] py-1.5 pr-2"><button onClick={() => onOpen(c.id)} className="block max-w-full truncate text-left font-medium hover:underline">{c.name}</button></td>
                  <td className="pr-2 text-xs text-ink-2">{leans.label(c)}</td>
                  <td className="max-w-[140px] truncate pr-2 text-xs text-ink-2">{String(c.demographics.occupation ?? '–')}</td>
                  <td className="max-w-[140px] truncate pr-2 text-xs text-ink-2">{sentence(c.issue_priorities[0] ?? '–')}</td>
                  <td className="num text-right text-xs">{c.approval.toFixed(0)}%</td>
                </tr>
              ))}
            </tbody>
          </table>
          {list.length > limit && <Button size="sm" variant="ghost" className="justify-self-start" onClick={() => setLimit(limit + 24)}>Show more ({list.length - limit} left)</Button>}
        </>
      )}
    </Card>
  )
}

/* ---------- Persona drawer ---------- */
function PersonaDrawer({ country, id, onClose }: { country: CountryId; id: string | null; onClose: () => void }) {
  const c = useSim((s) => (id ? s.world?.countries[country]?.citizens[id] : undefined))
  const startYear = useStartYear()
  const leans = useLeanLabels(c ? { [c.id]: c } : {})
  const { t, x, y } = useTimeAxis()
  const hist = c?.opinion_history
  const option = useMemo<EChartsOption>(() => {
    const pts = (hist ?? []).map((p) => [p.month, p.approval])
    const last = Math.max(...pts.map((p) => p[0]), 12)
    return {
      grid: { left: 40, right: 12, top: 12, bottom: 26 }, xAxis: x(0, last), yAxis: y((v: number) => `${v}%`, { min: 0, max: 100, interval: 25 }),
      tooltip: { trigger: 'axis', valueFormatter: (v: unknown) => (typeof v === 'number' ? `${v.toFixed(0)}%` : '–') },
      series: [{ type: 'line', data: pts, symbol: 'circle', symbolSize: 6, lineStyle: { width: 2, color: t.country[country] }, itemStyle: { color: t.country[country] } }],
    } as EChartsOption
  }, [hist, t, country, x, y])
  return (
    <Drawer open={!!id} onClose={onClose} title={c ? c.name : 'Persona'} width={480}>
      {!c ? <EmptyState title="Persona not found" /> : (
        <div className="grid gap-5 text-sm">
          <div className="flex flex-wrap gap-1.5"><Badge tone={c.party_id === 'I' ? 'neutral' : c.party_id}>{leans.label(c)}</Badge><Badge>Approval {c.approval.toFixed(0)}%</Badge></div>
          <section>
            <h3 className="mb-1.5 text-xs font-medium text-ink-3">Demographics</h3>
            <dl className="grid grid-cols-2 gap-x-4 gap-y-1">
              {Object.entries(c.demographics).map(([k, v]) => (<div key={k} className="min-w-0"><dt className="text-xs text-ink-3">{sentence(k)}</dt><dd className="break-words">{typeof v === 'number' && k.includes('income') ? `$${v.toLocaleString('en-US')}` : String(v)}</dd></div>))}
            </dl>
          </section>
          <section><h3 className="mb-1.5 text-xs font-medium text-ink-3">Priorities</h3>{c.issue_priorities.length ? <div className="flex flex-wrap gap-1.5">{c.issue_priorities.map((i, n) => <Badge key={i}>{n + 1}. {sentence(i)}</Badge>)}</div> : <p className="text-ink-3">None recorded.</p>}</section>
          {c.personality && <section><h3 className="mb-1.5 text-xs font-medium text-ink-3">Personality</h3><p className="break-words">{c.personality}</p></section>}
          <section><h3 className="mb-1.5 text-xs font-medium text-ink-3">Opinion history</h3>{hist && hist.length > 1 ? <EChart option={option} height={150} label={`Approval history for ${c.name}`} /> : <p className="text-ink-3">Not enough history yet.</p>}</section>
          <section>
            <h3 className="mb-1.5 text-xs font-medium text-ink-3">Life feed</h3>
            {c.life_feed.length === 0 ? <p className="text-ink-3">No life events yet.</p> : (
              <ol className="relative ml-1.5 grid gap-3 border-l border-line-strong pl-4">
                {c.life_feed.slice().reverse().map((e, i) => (
                  <li key={i} className="relative">
                    <span aria-hidden className={cn('absolute -left-[21px] top-1.5 h-2 w-2 rounded-full border-2 border-solid bg-solid', e.impact > 0.05 ? 'border-good' : e.impact < -0.05 ? 'border-bad' : 'border-ink-3')} />
                    <div className="text-xs text-ink-3">{monthLabel(e.month, startYear)}<span className="ml-2">{e.impact > 0.05 ? 'Helped' : e.impact < -0.05 ? 'Hurt' : 'Neutral'}</span></div>
                    <p className="break-words">{e.text}</p>
                  </li>
                ))}
              </ol>
            )}
          </section>
          <section><h3 className="mb-1.5 text-xs font-medium text-ink-3">Memory summary</h3><p className="break-words text-ink-2">{c.memory_summary || 'No memory summary yet.'}</p></section>
        </div>
      )}
    </Drawer>
  )
}
