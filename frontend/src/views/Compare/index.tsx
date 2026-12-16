import { useMemo, useState } from 'react'
import { Search } from 'lucide-react'
import { Badge, Card, CountryTag, EmptyState, LineChart, PageHeader, SegmentedControl, Stat, Toggle, formatMetric, formatMetricDelta, type Band, type LineSeries, type Marker } from '../../components'
import { useVisibleMeta, useStartYear } from '../../hooks'
import { shockLabel } from '../../lib/world'
import { useSim } from '../../stores/sim'
import { COUNTRY_IDS, COUNTRY_NAMES, type CountryId } from '../../lib/countries'
import { CATEGORY_LABELS, SCORE_CATEGORIES, lastFinite, normalizeWithDef } from '../../lib/score'
import { lawRelatesToMetric } from '../../lib/laws'
import { monthLabel } from '../../lib/time'
import { cn } from '../../lib/cn'

/** Expands [lo, hi] to round tick boundaries so axis labels read cleanly. */
function niceRange(lo: number, hi: number): [number, number] {
  const span = hi - lo || Math.abs(hi) || 1
  const raw = span / 5
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw
  return [Math.floor(lo / step) * step, Math.ceil(hi / step) * step]
}

type Range = '5' | '10' | 'all'
type Mode = 'raw' | 'score'

export default function CompareView() {
  const meta = useVisibleMeta()
  const series = useSim((s) => s.series)
  const world = useSim((s) => s.world)
  const startYear = useStartYear()
  const [metricId, setMetricId] = useState('gdp_per_capita')
  const [range, setRange] = useState<Range>('all')
  const [mode, setMode] = useState<Mode>('raw')
  const [multiples, setMultiples] = useState(false)
  const [laws, setLaws] = useState(true)
  const [query, setQuery] = useState('')

  const def = meta.metrics.find((m) => m.id === metricId) ?? meta.metrics[0]
  const baseline = meta.metric_baselines[def.id]
  const months = series.months
  const last = months[months.length - 1] ?? 0

  const groups = useMemo(() => {
    const q = query.trim().toLowerCase()
    return [...SCORE_CATEGORIES, 'context'].map((cat) => ({ cat, items: meta.metrics.filter((m) => m.category === cat && (!q || m.name.toLowerCase().includes(q))) })).filter((g) => g.items.length)
  }, [meta.metrics, query])

  const lineData = useMemo<LineSeries[]>(() => COUNTRY_IDS.map((id) => {
    const raw = series.series[id]?.[def.id] ?? []
    return { id, data: mode === 'raw' ? raw : raw.map((v) => (Number.isFinite(v) ? normalizeWithDef(v, def, baseline) : NaN)) }
  }), [series, def, baseline, mode])

  const bands = useMemo<Band[]>(() => (world?.shock_schedule ?? []).map((s) => ({ from: s.start_month, to: s.start_month + s.duration_months, label: shockLabel(s) })).filter((b) => b.from <= last), [world?.shock_schedule, last])

  const markers = useMemo<Marker[]>(() => {
    if (!laws || !world) return []
    const out: Marker[] = []
    for (const c of COUNTRY_IDS) for (const l of Object.values(world.countries[c]?.laws ?? {})) if (l.source && lawRelatesToMetric(l, def, meta) && l.lever_changes.length) out.push({ month: l.enacted_month, country: c, label: l.title })
    return out
  }, [laws, world, def, meta])

  const range0 = range === 'all' ? months[0] ?? 0 : Math.max(months[0] ?? 0, last - Number(range) * 12)
  const fmt = (v: number) => (mode === 'raw' ? formatMetric(v, def) : v.toFixed(0))
  const visible = lineData.map((s) => s.data.filter((_, i) => months[i] >= range0 && Number.isFinite(s.data[i])) as number[]).flat()
  const lo = Math.min(...visible, mode === 'raw' ? baseline : 100)
  const hi = Math.max(...visible, mode === 'raw' ? baseline : 100)
  const [yLo, yHi] = niceRange(lo, hi)
  const base = mode === 'raw' ? baseline : 100

  return (
    <>
      <PageHeader title="Compare" description="Pick any metric and compare the three countries over time. Shaded bands are shocks that hit all three at once." />
      <div className="grid grid-cols-[264px_1fr] gap-4 px-5 pt-4">
        <Card className="self-start" bodyClassName="p-0">
          <div className="border-b border-line p-3">
            <label className="relative block">
              <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
              <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Find a metric" aria-label="Find a metric" className="h-8 w-full rounded-lg border border-line-strong bg-raised/70 pl-8 pr-2 text-sm text-ink placeholder:text-ink-3" />
            </label>
          </div>
          <div className="scroll-thin max-h-[calc(100vh-290px)] overflow-y-auto p-2">
            {groups.length === 0 && <EmptyState title="No matches" className="py-6" />}
            {groups.map((g) => (
              <div key={g.cat} className="mb-2">
                <div className="px-2 pb-1 pt-1.5 text-xs font-medium text-ink-3">{CATEGORY_LABELS[g.cat]}</div>
                {g.items.map((m) => (
                  <button key={m.id} onClick={() => setMetricId(m.id)} aria-pressed={m.id === def.id} className={cn('flex w-full items-center justify-between gap-2 rounded-md px-2 py-1.5 text-left text-sm transition-colors', m.id === def.id ? 'bg-accent-soft text-ink' : 'text-ink-2 hover:bg-sunken hover:text-ink')}>
                    <span className="truncate">{m.name}</span>
                    {!m.scored && <span className="text-2xs text-ink-3">context</span>}
                  </button>
                ))}
              </div>
            ))}
          </div>
        </Card>

        <div className="grid min-w-0 gap-4">
          <Card
            title={def.name}
            subtitle={<>{def.unit && `Unit: ${def.unit}. `}{def.higher_is_better ? 'Higher is better.' : 'Lower is better.'}{def.scored ? '' : ' Context metric, not scored.'} {def.description}</>}
            action={
              <div className="flex flex-wrap items-center justify-end gap-3">
                <SegmentedControl size="sm" label="Value" options={[{ value: 'raw', label: 'Value' }, { value: 'score', label: 'Score', title: 'Normalized 0 to 200, baseline = 100' }]} value={mode} onChange={setMode} />
                <SegmentedControl size="sm" label="Range" options={[{ value: '5', label: '5 years' }, { value: '10', label: '10 years' }, { value: 'all', label: 'All' }]} value={range} onChange={setRange} />
              </div>
            }
          >
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div className="flex gap-5">
                <Toggle checked={multiples} onChange={setMultiples} label="Small multiples" />
                <Toggle checked={laws} onChange={setLaws} label="Related law markers" />
              </div>
              <div className="flex gap-4 text-xs text-ink-2">
                <span className="inline-flex items-center gap-1.5"><span className="inline-block h-0 w-5 border-t border-dashed border-ink-3" />Baseline</span>
                <span className="inline-flex items-center gap-1.5"><span className="inline-block h-3 w-4 rounded-sm bg-[var(--shock-band)] border border-line" />Shock</span>
                <span className="inline-flex items-center gap-1.5"><span className="inline-block h-2 w-2 rounded-full border-2 border-ink-2" />Law enacted</span>
              </div>
            </div>
            {months.length < 2 ? <EmptyState title="No data yet" description="Start a run to chart this metric." /> : multiples ? (
              <div className="grid grid-cols-3 gap-3">
                {COUNTRY_IDS.map((c) => (
                  <div key={c}>
                    <div className="mb-1"><CountryTag country={c} full /></div>
                    <LineChart months={months} series={lineData.filter((s) => s.id === c)} height={250} legend={false} compact baseline={{ value: base }} bands={bands} markers={markers.filter((m) => m.country === c)} range={[range0, last]} yMin={yLo} yMax={yHi} format={fmt} label={`${def.name}, ${COUNTRY_NAMES[c]}`} />
                  </div>
                ))}
              </div>
            ) : (
              <LineChart months={months} series={lineData} height={380} baseline={{ value: base, label: 'Baseline' }} bands={bands} markers={markers} range={[range0, last]} yMin={yLo} yMax={yHi} format={fmt} label={`${def.name} for countries R, D and L`} />
            )}
          </Card>

          <div className="grid grid-cols-3 gap-4">
            {COUNTRY_IDS.map((c) => {
              const arr = series.series[c]?.[def.id]
              const now = lastFinite(arr)
              return <CountryStat key={c} c={c} now={now} delta={now - baseline} def={def} month={monthLabel(last, startYear)} />
            })}
          </div>
        </div>
      </div>
    </>
  )
}

function CountryStat({ c, now, delta, def, month }: { c: CountryId; now: number; delta: number; def: ReturnType<typeof useVisibleMeta>['metrics'][number]; month: string }) {
  const good = def.higher_is_better ? delta > 0 : delta < 0
  return (
    <Card country={c}>
      <Stat label={<CountryTag country={c} full />} value={formatMetric(now, def)} delta={Number.isFinite(delta) ? `${formatMetricDelta(delta, def)} vs baseline` : undefined} deltaTone={Math.abs(delta) < 1e-9 ? 'neutral' : good ? 'good' : 'bad'} hint={<Badge>{month}</Badge>} />
    </Card>
  )
}
