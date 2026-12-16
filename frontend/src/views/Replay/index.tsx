import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Pause, Play, SkipBack } from 'lucide-react'
import { Badge, Button, Card, CountryTag, EmptyState, ErrorState, LineChart, PageHeader, SegmentedControl, Select, Skeleton, WeightsPopover, formatMetric, type Band } from '../../components'
import { api } from '../../api'
import { useMeta, useWeights } from '../../hooks'
import { COUNTRY_IDS, COUNTRY_NAMES, countryInk, type CountryId } from '../../lib/countries'
import { scoreAllCountries, lastFinite } from '../../lib/score'
import { formatDelta, formatScore } from '../../lib/format'
import { monthLabel } from '../../lib/time'
import { cn } from '../../lib/cn'
import type { RunSummary, SimEvent } from '../../types/contracts'
import { buildTimeline, frameAt, type Frame, type Timeline } from './engine'

const PAGE = 5000
const SPEEDS = [1, 4, 16] as const
const MONTH_MS = 700
const KEY_METRICS = ['gdp_growth', 'unemployment', 'approval', 'poverty_rate', 'debt_to_gdp', 'life_expectancy']

export default function ReplayView() {
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [runsError, setRunsError] = useState<string | null>(null)
  const [runId, setRunId] = useState('')
  const load = useCallback(() => {
    setRunsError(null)
    api.runs().then((r) => { setRuns(r); setRunId((cur) => cur || r[0]?.run_id || '') }, (e: unknown) => setRunsError(e instanceof Error ? e.message : String(e)))
  }, [])
  useEffect(load, [load])
  const run = runs?.find((r) => r.run_id === runId)

  return (
    <>
      <PageHeader title="Replay" description="Step through a saved run from its event log. Replay runs on its own copy of the data and never changes the live simulation." actions={<WeightsPopover />} />
      <div className="grid gap-4 px-5 pb-6 pt-4">
        {runsError ? <Card><ErrorState title="Could not list saved runs" message={runsError} onRetry={load} /></Card>
          : !runs ? <Card><Skeleton className="h-8" /></Card>
          : runs.length === 0 ? <Card><EmptyState title="No saved runs" description="Save a run from the command bar, then come back to replay it." className="py-10" /></Card>
          : (
            <>
              <Card bodyClassName="flex flex-wrap items-center gap-x-6 gap-y-2">
                <label className="flex items-center gap-2 text-sm">Saved run
                  <Select aria-label="Saved run" value={runId} onChange={(e) => setRunId(e.target.value)} className="w-auto max-w-[420px]">
                    {runs.map((r) => <option key={r.run_id} value={r.run_id}>{r.label || r.run_id} (seed {r.seed}, month {r.month})</option>)}
                  </Select>
                </label>
                {run && <div className="flex flex-wrap items-center gap-2 text-xs text-ink-2"><Badge>{run.state}</Badge>{run.open_mode && <Badge tone="accent">Open Mode</Badge>}<span>{run.governance}, {run.llm_profile}</span><span>Saved {new Date(run.created_at).toLocaleString()}</span></div>}
              </Card>
              {runId && <Player key={runId} runId={runId} />}
            </>
          )}
      </div>
    </>
  )
}

function Player({ runId }: { runId: string }) {
  const [tl, setTl] = useState<Timeline | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [loaded, setLoaded] = useState(0)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    setTl(null); setError(null); setLoaded(0)
    ;(async () => {
      const all: SimEvent[] = []
      let after = 0
      for (;;) {
        const page = await api.runEvents(runId, after, PAGE)
        all.push(...page.events)
        if (!live) return
        setLoaded(all.length)
        if (page.next_after === null || page.next_after <= after) break
        after = page.next_after
      }
      // Fold off the click handler so the progress text can paint first.
      await new Promise((r) => setTimeout(r, 0))
      if (live) setTl(buildTimeline(all))
    })().catch((e: unknown) => live && setError(e instanceof Error ? e.message : String(e)))
    return () => { live = false }
  }, [runId, attempt])

  if (error) return <Card><ErrorState title="Could not load the event log" message={error} onRetry={() => setAttempt((a) => a + 1)} /></Card>
  if (!tl) return <Card><div className="grid gap-2 py-6"><Skeleton className="h-6 w-1/3" /><Skeleton className="h-32" /><p className="text-xs text-ink-3">Loading events{loaded ? `: ${loaded.toLocaleString('en-US')} so far` : ''}.</p></div></Card>
  if (tl.events.length === 0) return <Card><EmptyState title="This run has no events" description="The event log is empty." className="py-10" /></Card>
  return <Dashboard tl={tl} />
}

function Dashboard({ tl }: { tl: Timeline }) {
  const meta = useMeta()
  const weights = useWeights()
  const [pos, setPos] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(4)
  const cache = useRef<Frame | undefined>(undefined)

  const frame = useMemo(() => { const f = frameAt(tl, pos, cache.current); cache.current = f; return f }, [tl, pos])
  const startYear = frame.world?.run_config.start_year ?? meta.default_config.start_year

  useEffect(() => {
    if (!playing) return
    const id = setInterval(() => setPos((p) => { if (p >= tl.totalMonths) { setPlaying(false); return p } return Math.min(tl.totalMonths, p + 1) }), MONTH_MS / speed)
    return () => clearInterval(id)
  }, [playing, speed, tl.totalMonths])

  const scores = useMemo(() => scoreAllCountries(frame.series.months, frame.series.series, meta, weights), [frame.series, meta, weights])
  const years = Math.floor(tl.totalMonths / 12)
  const bands = useMemo<Band[]>(() => (frame.world?.shock_schedule ?? []).filter((s) => s.start_month <= pos).map((s) => ({ from: s.start_month, to: s.start_month + s.duration_months, label: s.name })), [frame.world, pos])
  const activeShocks = (frame.world?.shock_schedule ?? []).filter((s) => pos >= s.start_month && pos < s.start_month + s.duration_months)
  const keyMetrics = KEY_METRICS.map((id) => meta.metrics.find((m) => m.id === id)).filter((m): m is NonNullable<typeof m> => !!m)
  const headlines = frame.feed.headlines.slice(-7).reverse()

  return (
    <>
      <Card bodyClassName="grid gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <Button size="sm" variant="primary" onClick={() => { if (pos >= tl.totalMonths) setPos(0); setPlaying((p) => !p) }} aria-label={playing ? 'Pause replay' : 'Play replay'}>{playing ? <Pause size={13} /> : <Play size={13} />}{playing ? 'Pause' : 'Play'}</Button>
          <Button size="sm" onClick={() => { setPlaying(false); setPos(0) }} aria-label="Back to start"><SkipBack size={13} />Start</Button>
          <SegmentedControl size="sm" label="Speed" value={speed} onChange={setSpeed} options={SPEEDS.map((s) => ({ value: s, label: `${s}x` }))} />
          <div className="ml-auto text-right"><div className="num text-lg font-medium leading-none">{monthLabel(pos, startYear)}</div><div className="num text-xs text-ink-3">Month {pos} of {tl.totalMonths}</div></div>
        </div>
        <Scrubber tl={tl} pos={pos} years={years} startYear={startYear} onChange={(m) => { setPos(m) }} />
        <div className="flex flex-wrap gap-4 text-xs text-ink-2">
          <span className="inline-flex items-center gap-1.5"><span className="inline-block h-3 w-1 rounded-sm bg-ink-2" />Shock begins</span>
          <span className="inline-flex items-center gap-1.5"><span className="inline-block h-2 w-2 rounded-full border-2 border-accent" />General election</span>
          <span>Checkpoints every 12 months keep backward jumps quick.</span>
        </div>
      </Card>

      {frame.month < 0 || !frame.world ? <Card><EmptyState title="Nothing to show at this date" description="The log has no run start event." className="py-8" /></Card> : (
        <>
          <div className="grid grid-cols-3 gap-4">
            {COUNTRY_IDS.map((c) => <CountryPanel key={c} c={c} frame={frame} overall={scores[c].overall} keyMetrics={keyMetrics} pos={pos} startYear={startYear} />)}
          </div>
          <div className="grid grid-cols-[7fr_5fr] gap-4">
            <Card title="Overall score so far" subtitle="Up to the selected date. Shaded bands are shocks." bodyClassName="pt-1">
              <LineChart months={frame.series.months} series={COUNTRY_IDS.map((id) => ({ id, data: scores[id].overall }))} height={280} range={[0, Math.max(tl.totalMonths, 12)]} yMin={60} yMax={140} baseline={{ value: 100, label: 'Start' }} bands={bands} format={(v) => v.toFixed(0)} label="Overall score up to the selected date" />
            </Card>
            <Card title="Headlines at this date" subtitle={activeShocks.length ? `Active shock: ${activeShocks.map((s) => s.name).join(', ')}` : 'No shock is active.'} bodyClassName="p-0">
              {headlines.length === 0 ? <EmptyState title="No headlines yet" className="py-8" /> : (
                <ul className="px-4 pb-3">
                  {headlines.map((h) => (
                    <li key={h.id} className="flex items-baseline gap-3 border-t border-line py-2 text-sm first:border-t-0">
                      <span className="num w-[62px] shrink-0 text-xs text-ink-3">{monthLabel(h.month, startYear)}</span>
                      {h.country ? <span className="shrink-0 text-xs font-medium" style={{ color: countryInk(h.country) }}>{h.country}</span> : <span className="shrink-0 text-xs text-ink-3">All</span>}
                      <span className="min-w-0 break-words">{h.text}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </div>
        </>
      )}
    </>
  )
}

function CountryPanel({ c, frame, overall, keyMetrics, pos, startYear }: { c: CountryId; frame: Frame; overall: number[]; keyMetrics: ReturnType<typeof useMeta>['metrics']; pos: number; startYear: number }) {
  const cs = frame.world?.countries[c]
  const now = lastFinite(overall)
  const prev = overall[Math.max(0, overall.length - 13)]
  const d = Number.isFinite(now) && Number.isFinite(prev) && overall.length > 1 ? now - prev : NaN
  const laws = Object.values(cs?.laws ?? {}).filter((l) => l.enacted_month <= pos).sort((a, b) => b.enacted_month - a.enacted_month)
  return (
    <Card country={c} bodyClassName="grid gap-3">
      <div className="flex items-start justify-between gap-2">
        <div><CountryTag country={c} full className="text-base" /><div className="num mt-1 text-3xl font-medium leading-none" style={{ color: countryInk(c) }} aria-label={`${COUNTRY_NAMES[c]} overall score`}>{formatScore(now)}</div></div>
        <span className={cn('num text-xs font-medium', d > 0.05 ? 'text-good' : d < -0.05 ? 'text-bad' : 'text-ink-2')}>{Number.isFinite(d) ? `${formatDelta(d)} vs 12 months ago` : ''}</span>
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5">
        {keyMetrics.map((m) => <div key={m.id} className="min-w-0"><dt className="truncate text-xs text-ink-3" title={m.name}>{m.name}</dt><dd className="num text-sm">{formatMetric(cs?.metrics[m.id], m)}</dd></div>)}
      </dl>
      <div>
        <div className="mb-1 text-xs text-ink-3">Laws so far: {laws.length}{cs?.institutions.shutdown_active ? ' (government shutdown in progress)' : ''}</div>
        {laws.length === 0 ? <p className="text-sm text-ink-3">None enacted yet.</p> : (
          <ul className="grid gap-1">{laws.slice(0, 3).map((l) => <li key={l.id} className="flex items-baseline justify-between gap-2 text-sm"><span className="truncate" title={l.title}>{l.title}</span><span className="num shrink-0 text-xs text-ink-3">{monthLabel(l.enacted_month, startYear)}</span></li>)}</ul>
        )}
      </div>
    </Card>
  )
}

function Scrubber({ tl, pos, years, startYear, onChange }: { tl: Timeline; pos: number; years: number; startYear: number; onChange: (m: number) => void }) {
  const total = Math.max(1, tl.totalMonths)
  const pct = (m: number) => `${(m / total) * 100}%`
  return (
    <div className="px-1 pb-5 pt-4">
      <div className="relative">
        {tl.shockMonths.map((s, i) => <span key={`s${i}`} title={`${monthLabel(s.month, startYear)}: ${s.label}`} className="absolute -top-3.5 h-3 w-1 -translate-x-1/2 rounded-sm bg-ink-2" style={{ left: pct(s.month) }} />)}
        <input type="range" min={0} max={tl.totalMonths} step={1} value={pos} onChange={(e) => onChange(Number(e.target.value))} aria-label="Replay position in months" aria-valuetext={monthLabel(pos, startYear)} className="block h-5 w-full cursor-pointer accent-[var(--accent)]" />
        {tl.electionMonths.map((s, i) => <span key={`e${i}`} title={`${monthLabel(s.month, startYear)}: ${s.label}`} className="pointer-events-none absolute top-[17px] h-2 w-2 -translate-x-1/2 rounded-full border-2 border-accent bg-solid" style={{ left: pct(s.month) }} />)}
        {Array.from({ length: years + 1 }, (_, y) => y).filter((y) => y % (years > 12 ? 2 : 1) === 0).map((y) => (
          <span key={y} className="num pointer-events-none absolute top-6 -translate-x-1/2 text-2xs text-ink-3" style={{ left: pct(y * 12) }}>{startYear + y}</span>
        ))}
      </div>
    </div>
  )
}
