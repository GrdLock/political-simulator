import { useMemo, useState } from 'react'
import { Search } from 'lucide-react'
import { Badge, Card, EChart, EmptyState, PageHeader, useChartTokens, type EChartsOption } from '../../components'
import { useCurrentMonth, useMeta, useStartYear } from '../../hooks'
import { useSim } from '../../stores/sim'
import { COUNTRY_NAMES, PARTY_NAMES, type CountryId } from '../../lib/countries'
import { calendarOf, monthLabel } from '../../lib/time'
import { cn } from '../../lib/cn'
import type { ElectionResult } from '../../types/contracts'
import { CountrySwitch, INPUT_CLASS, sentence } from '../Pulse/common'

const KIND_LABEL: Record<ElectionResult['kind'], string> = { house: 'House', senate: 'Senate', president: 'President' }
const FALLBACK = ['#00a888', '#9887ef', '#e76624', '#e24d8b', '#0aac23', '#d28e05', '#338ced', '#eb6263']

interface Contest { key: string; month: number; kind: ElectionResult['kind']; phase: ElectionResult['phase']; result?: ElectionResult }

/** Past results plus upcoming contests computed from the cycle: House and Senate every second year, president every fourth. */
function buildContests(results: ElectionResult[], years: number): Contest[] {
  const map = new Map<string, Contest>()
  const add = (c: Contest) => { if (!map.has(c.key)) map.set(c.key, c) }
  for (const r of results) add({ key: `${r.month}-${r.kind}-${r.phase}`, month: r.month, kind: r.kind, phase: r.phase, result: r })
  for (let y = 2; y <= years; y += 2) {
    const kinds: ElectionResult['kind'][] = ['house', 'senate', ...(y % 4 === 0 ? (['president'] as const) : [])]
    for (const phase of ['primary', 'general'] as const) {
      const month = (y - 1) * 12 + 11
      for (const kind of kinds) add({ key: `${month}-${kind}-${phase}`, month, kind, phase })
    }
  }
  return [...map.values()].sort((a, b) => a.month - b.month || a.kind.localeCompare(b.kind))
}

export default function ElectionsView() {
  const meta = useMeta()
  const [country, setCountry] = useState<CountryId>('R')
  const cs = useSim((s) => s.world?.countries[country])
  const years = useSim((s) => s.world?.run_config.years ?? s.meta?.default_config.years ?? 20)
  const openMode = useSim((s) => (s.world?.run_config.open_mode ?? false) || s.world?.run_config.world_mode === 'connected')
  const month = useCurrentMonth()
  const startYear = useStartYear()
  const [selKey, setSelKey] = useState<string | null>(null)

  const elections = useMemo(() => cs?.elections ?? [], [cs?.elections])
  const contests = useMemo(() => buildContests(elections, years), [elections, years])
  const generals = useMemo(() => elections.filter((e) => e.phase === 'general').sort((a, b) => a.month - b.month), [elections])
  const selected = useMemo(() => {
    const withResult = contests.filter((c) => c.result)
    return withResult.find((c) => c.key === selKey) ?? [...withResult].reverse().find((c) => c.phase === 'general') ?? withResult[withResult.length - 1]
  }, [contests, selKey])

  const label = useMemo(() => {
    const fm = new Map(meta.factions.map((f) => [f.id, f]))
    return (key: string) => fm.get(key)?.short ?? (key in PARTY_NAMES ? PARTY_NAMES[key as CountryId] : sentence(key))
  }, [meta.factions])
  const colorOf = useMemo(() => {
    const fm = new Map(meta.factions.map((f) => [f.id, f.color]))
    const extra = new Map<string, string>()
    return (key: string) => fm.get(key) ?? (extra.get(key) ?? (extra.set(key, FALLBACK[extra.size % FALLBACK.length]), extra.get(key)!))
  }, [meta.factions])

  return (
    <>
      <PageHeader
        title="Elections"
        description={openMode ? 'Open Mode: contests are between parties. Past results come from the run; upcoming contests follow the two-year cycle.' : 'Contests are between factions inside each country’s party. Past results come from the run; upcoming contests follow the two-year cycle.'}
        actions={<CountrySwitch value={country} onChange={(c) => { setCountry(c); setSelKey(null) }} />}
      />
      <div className="grid gap-4 px-5 pb-6 pt-4">
        {!cs ? <Card><EmptyState title="No data yet" description="Start a run to see elections." /></Card> : (
          <>
            <Calendar contests={contests} month={month} startYear={startYear} selected={selected?.key} onSelect={setSelKey} country={country} />
            <div className="grid grid-cols-[7fr_5fr] gap-4">
              <Results contest={selected} label={label} colorOf={colorOf} country={country} />
              <Presidents elections={generals.filter((e) => e.kind === 'president')} country={country} label={label} />
            </div>
            <div className="grid grid-cols-2 gap-4">
              <FactionShift generals={generals} label={label} colorOf={colorOf} />
              <Turnout generals={generals} country={country} />
            </div>
            <RaceTable contest={selected} label={label} />
          </>
        )}
      </div>
    </>
  )
}

/* ---------- Calendar ---------- */
function Calendar({ contests, month, startYear, selected, onSelect, country }: { contests: Contest[]; month: number; startYear: number; selected?: string; onSelect: (k: string) => void; country: CountryId }) {
  const byYear = useMemo(() => {
    const m = new Map<number, Contest[]>()
    for (const c of contests) { const y = calendarOf(c.month, startYear).year; m.set(y, [...(m.get(y) ?? []), c]) }
    return [...m.entries()]
  }, [contests, startYear])
  const next = contests.find((c) => c.month > month && c.phase === 'general')
  return (
    <Card title="Calendar" subtitle={next ? `Next general election: ${KIND_LABEL[next.kind]}, ${monthLabel(next.month, startYear)}.` : 'No upcoming general elections in this run.'} bodyClassName="grid gap-1.5">
      {byYear.length === 0 ? <EmptyState title="No contests scheduled" className="py-6" /> : (
        <div className="grid grid-cols-5 gap-x-4 gap-y-2.5">
          {byYear.map(([y, list]) => (
            <div key={y} className="min-w-0 rounded-lg border border-line p-2">
              <div className="num mb-1 text-xs font-medium text-ink-2">{y}</div>
              <div className="grid gap-1">
                {list.map((c) => {
                  const past = c.month <= month
                  return (
                    <button key={c.key} disabled={!c.result} onClick={() => onSelect(c.key)} title={`${KIND_LABEL[c.kind]} ${c.phase}, ${monthLabel(c.month, startYear)}${c.result ? '' : past ? ' (no result recorded)' : ' (upcoming)'}`}
                      className={cn('flex items-center justify-between gap-1 rounded-md border px-1.5 py-0.5 text-left text-2xs transition-colors', c.result ? 'cursor-pointer hover:bg-sunken' : 'cursor-default', selected === c.key ? 'border-accent bg-accent-soft text-ink' : past && c.result ? 'border-line text-ink' : 'border-dashed border-line text-ink-3')}>
                      <span className="truncate">{KIND_LABEL[c.kind]} {c.phase}</span>
                      <span className="shrink-0 text-ink-3">{monthLabel(c.month, startYear).slice(0, 3)}</span>
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </div>
      )}
      <p className="text-xs text-ink-3">Solid outline: result recorded. Dashed: upcoming. Showing {COUNTRY_NAMES[country]}.</p>
    </Card>
  )
}

/* ---------- Results ---------- */
function Results({ contest, label, colorOf, country }: { contest?: Contest; label: (k: string) => string; colorOf: (k: string) => string; country: CountryId }) {
  const startYear = useStartYear()
  const r = contest?.result
  const keys = useMemo(() => (r ? Array.from(new Set([...Object.keys(r.seats_before), ...Object.keys(r.seats_after)])) : []), [r])
  if (!r) return <Card title="Results"><EmptyState title="No results yet" description="Results appear after the first election is held." className="py-8" /></Card>
  const votes = Object.entries(r.popular_vote).sort((a, b) => b[1] - a[1])
  const hasSeats = keys.length > 0
  return (
    <Card title={`${KIND_LABEL[r.kind]} ${r.phase} election, ${monthLabel(r.month, startYear)}`} subtitle={<span className="line-clamp-2">{r.summary}</span>} action={<Badge tone={country}>Turnout {(r.turnout * 100).toFixed(1)}%</Badge>} bodyClassName="grid grid-cols-2 gap-6">
      <div>
        <h3 className="mb-2 text-xs font-medium text-ink-3">Vote share</h3>
        {votes.length === 0 ? <p className="text-sm text-ink-3">No vote shares recorded.</p> : (
          <ul className="grid gap-2">
            {votes.map(([k, v]) => (
              <li key={k} className="grid gap-0.5">
                <div className="flex justify-between gap-2 text-sm"><span className="truncate" title={label(k)}>{label(k)}</span><span className="num text-xs text-ink-2">{(v * 100).toFixed(1)}%</span></div>
                <div className="h-2 overflow-hidden rounded-sm bg-sunken"><div className="h-full rounded-sm" style={{ width: `${Math.min(100, v * 100)}%`, background: colorOf(k) }} /></div>
              </li>
            ))}
          </ul>
        )}
      </div>
      <div>
        <h3 className="mb-2 text-xs font-medium text-ink-3">Seats before and after</h3>
        {!hasSeats ? <p className="text-sm text-ink-3">Seat counts are not recorded for this contest.</p> : (
          <table className="w-full text-sm">
            <thead className="text-xs text-ink-3"><tr><th className="pb-1 text-left font-normal">Group</th><th className="pb-1 text-right font-normal">Before</th><th className="pb-1 text-right font-normal">After</th><th className="pb-1 text-right font-normal">Change</th></tr></thead>
            <tbody>
              {keys.map((k) => {
                const b = r.seats_before[k] ?? 0
                const a = r.seats_after[k] ?? 0
                return (
                  <tr key={k} className="border-t border-line">
                    <td className="py-1"><span className="inline-flex items-center gap-1.5"><span aria-hidden className="h-2 w-2 rounded-[3px]" style={{ background: colorOf(k) }} />{label(k)}</span></td>
                    <td className="num text-right">{b}</td><td className="num text-right">{a}</td>
                    <td className={cn('num text-right text-xs', a > b ? 'text-good' : a < b ? 'text-bad' : 'text-ink-3')}>{a === b ? '0' : a > b ? `+${a - b}` : `${a - b}`}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
        {r.phase === 'primary' && hasSeats && <p className="mt-2 text-xs text-ink-3">Primaries do not change seat counts.</p>}
      </div>
    </Card>
  )
}

/* ---------- Presidents ---------- */
function Presidents({ elections, country, label }: { elections: ElectionResult[]; country: CountryId; label: (k: string) => string }) {
  const startYear = useStartYear()
  const cs = useSim((s) => s.world?.countries[country])
  const current = cs?.institutions.president_id ? cs.politicians[cs.institutions.president_id] : undefined
  return (
    <Card title="Presidents" subtitle="Winners of presidential general elections." className="self-start" bodyClassName="grid gap-0">
      {current && <div className="mb-2 rounded-lg bg-accent-soft px-3 py-2 text-sm"><span className="text-xs text-ink-2">In office now</span><div className="font-medium">{current.name}<span className="ml-2 text-xs font-normal text-ink-2">{label(current.faction)}</span></div></div>}
      {elections.length === 0 ? <EmptyState title="No presidential elections yet" description="The first is held in the fourth year." className="py-6" /> : (
        <ul>
          {elections.slice().reverse().map((e) => {
            const w = e.races[0]
            return (
              <li key={e.id} className="flex items-baseline justify-between gap-3 border-t border-line py-2 text-sm first:border-t-0">
                <div className="min-w-0"><div className="truncate font-medium" title={w?.winner_name}>{w?.winner_name ?? 'Result not recorded'}</div><div className="truncate text-xs text-ink-2">{w ? `${label(w.winner_faction)}${w.incumbent_won ? ', incumbent' : ''}` : ''}</div></div>
                <span className="num shrink-0 text-xs text-ink-3">{monthLabel(e.month, startYear)}</span>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}

/* ---------- Charts ---------- */
function axes(t: ReturnType<typeof useChartTokens>, startYear: number, max: number, fmt: (v: number) => string, yExtra: object = {}) {
  return {
    xAxis: { type: 'value', min: 0, max, interval: Math.max(12, Math.ceil(max / 6 / 12) * 12), axisLine: { lineStyle: { color: t.line } }, axisTick: { show: false }, splitLine: { show: false }, axisLabel: { color: t.ink3, fontSize: 11, hideOverlap: true, formatter: (v: number) => String(startYear + Math.round(v / 12)) } },
    yAxis: { type: 'value', axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.ink3, fontSize: 11, formatter: fmt }, ...yExtra },
  }
}

function FactionShift({ generals, label, colorOf }: { generals: ElectionResult[]; label: (k: string) => string; colorOf: (k: string) => string }) {
  const t = useChartTokens()
  const startYear = useStartYear()
  const total = useSim((s) => (s.world?.run_config.years ?? 20) * 12)
  const now = useCurrentMonth()
  const option = useMemo<EChartsOption>(() => {
    // One seat snapshot per month: the latest general election of any kind that month (they share the same legislature).
    const snaps = new Map<number, Record<string, number>>()
    if (generals[0]) snaps.set(0, generals[0].seats_before)
    for (const e of generals) snaps.set(e.month, e.seats_after)
    const pts = [...snaps.entries()].sort((a, b) => a[0] - b[0])
    const keys = Array.from(new Set(pts.flatMap(([, s]) => Object.keys(s))))
    return {
      grid: { left: 44, right: 16, top: 38, bottom: 28 },
      legend: { top: 0, left: 0, icon: 'roundRect', itemWidth: 10, itemHeight: 10, itemGap: 14, textStyle: { color: t.ink2, fontSize: 11 }, selectedMode: false, formatter: label },
      tooltip: { trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.line } } },
      ...axes(t, startYear, total, (v) => String(v)),
      series: keys.map((k) => ({
        name: k, type: 'line', stack: 'seats', symbol: 'none', step: 'end', emphasis: { focus: 'series' },
        lineStyle: { width: 1, color: t.surface }, areaStyle: { color: colorOf(k), opacity: 0.9 }, itemStyle: { color: colorOf(k) },
        data: [...pts.map(([m, s]) => [m, s[k] ?? 0]), [Math.max(now, pts[pts.length - 1][0]), pts[pts.length - 1][1][k] ?? 0]],
        tooltip: { valueFormatter: (v: number) => `${v} seats` },
      })),
    } as EChartsOption
  }, [generals, t, startYear, total, now, label, colorOf])
  return (
    <Card title="Faction shift over time" subtitle="Seats held after each general election, stacked. Seat counts hold until the next election.">
      {generals.length === 0 ? <EmptyState title="No general elections yet" className="py-8" /> : <EChart option={option} height={260} label="Stacked area chart of seats by group over time" />}
    </Card>
  )
}

function Turnout({ generals, country }: { generals: ElectionResult[]; country: CountryId }) {
  const t = useChartTokens()
  const startYear = useStartYear()
  const total = useSim((s) => (s.world?.run_config.years ?? 20) * 12)
  const option = useMemo<EChartsOption>(() => {
    const kinds = ['house', 'senate', 'president'] as const
    const style = { house: { dash: 'solid', sym: 'circle' }, senate: { dash: 'dashed', sym: 'rect' }, president: { dash: 'dotted', sym: 'diamond' } }
    return {
      grid: { left: 44, right: 16, top: 38, bottom: 28 },
      legend: { top: 0, left: 0, textStyle: { color: t.ink2, fontSize: 11 }, selectedMode: false, itemWidth: 22, itemHeight: 8 },
      tooltip: { trigger: 'axis', valueFormatter: (v: unknown) => (typeof v === 'number' ? `${v.toFixed(1)}%` : '–') },
      ...axes(t, startYear, total, (v) => `${v}%`, { min: 30, max: 80 }),
      series: kinds.map((k) => ({
        name: KIND_LABEL[k], type: 'line', symbol: style[k].sym, symbolSize: 7, lineStyle: { width: 2, type: style[k].dash, color: t.country[country] }, itemStyle: { color: t.country[country] },
        data: generals.filter((e) => e.kind === k).map((e) => [e.month, e.turnout * 100]),
      })),
    } as EChartsOption
  }, [generals, t, startYear, total, country])
  return (
    <Card title="Turnout" subtitle="Share of eligible voters who voted, by contest type, in general elections.">
      {generals.length === 0 ? <EmptyState title="No general elections yet" className="py-8" /> : <EChart option={option} height={260} label="Line chart of turnout in general elections" />}
    </Card>
  )
}

/* ---------- Race table ---------- */
function RaceTable({ contest, label }: { contest?: Contest; label: (k: string) => string }) {
  const r = contest?.result
  const [q, setQ] = useState('')
  const [limit, setLimit] = useState(15)
  const rows = useMemo(() => {
    const s = q.trim().toLowerCase()
    return (r?.races ?? []).filter((x) => !s || x.seat.toLowerCase().includes(s) || x.winner_name.toLowerCase().includes(s) || label(x.winner_faction).toLowerCase().includes(s))
  }, [r, q, label])
  return (
    <Card title="Race table" subtitle={r ? `${KIND_LABEL[r.kind]} ${r.phase}. Showing the races the run recorded.` : undefined} bodyClassName="grid gap-3">
      {!r ? <EmptyState title="No races to show" className="py-6" /> : (
        <>
          <label className="relative block max-w-xs"><Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" /><input value={q} onChange={(e) => { setQ(e.target.value); setLimit(15) }} placeholder="Find a seat or winner" aria-label="Find a race" className={INPUT_CLASS} /></label>
          {rows.length === 0 ? <EmptyState title="No races match" className="py-4" /> : (
            <table className="w-full table-fixed text-left text-sm">
              <thead className="text-xs text-ink-3"><tr><th className="w-[20%] pb-1.5 font-normal">Seat</th><th className="w-[22%] pb-1.5 font-normal">Winner</th><th className="w-[16%] pb-1.5 font-normal">Group</th><th className="w-[12%] pb-1.5 font-normal">Incumbent</th><th className="pb-1.5 font-normal">Vote shares</th></tr></thead>
              <tbody>
                {rows.slice(0, limit).map((x, i) => (
                  <tr key={`${x.seat}-${i}`} className="border-t border-line align-top">
                    <td className="truncate py-1.5 pr-2" title={x.seat}>{x.seat}</td>
                    <td className="truncate pr-2 font-medium" title={x.winner_name}>{x.winner_name}</td>
                    <td className="truncate pr-2 text-xs text-ink-2">{label(x.winner_faction)}</td>
                    <td className="text-xs text-ink-2">{x.incumbent_won === null ? '–' : x.incumbent_won ? 'Held' : 'Changed'}</td>
                    <td className="text-xs text-ink-2">{Object.entries(x.vote_shares).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k.replace(' (winner)', '')} ${(v * 100).toFixed(0)}%`).join(', ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {rows.length > limit && <button className="justify-self-start text-xs text-accent-ink hover:underline" onClick={() => setLimit(limit + 30)}>Show more ({rows.length - limit} left)</button>}
        </>
      )}
    </Card>
  )
}
