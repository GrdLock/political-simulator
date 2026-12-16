import { useEffect, useMemo, useState } from 'react'
import { api } from '../../api'
import { EChart, ErrorState, Select, Skeleton, Stat, baseOption, useChartTokens, formatMetric, formatMetricDelta, type EChartsOption } from '../../components'
import { useMeta, useStartYear } from '../../hooks'
import { monthLabel } from '../../lib/time'
import type { AttributionPayload, Law } from '../../types/contracts'

type Load = { status: 'loading' } | { status: 'error'; message: string } | { status: 'ok'; data: AttributionPayload }

export function Attribution({ law }: { law: Law }) {
  const meta = useMeta()
  const t = useChartTokens()
  const startYear = useStartYear()
  const [load, setLoad] = useState<Load>({ status: 'loading' })
  const [metric, setMetric] = useState<string>('')
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    let live = true
    setLoad({ status: 'loading' })
    api.attribution(law.id).then(
      (data) => { if (live) { setLoad({ status: 'ok', data }); setMetric((m) => (data.points.some((p) => p.metric === m) ? m : data.points[0]?.metric ?? '')) } },
      (e: unknown) => { if (live) setLoad({ status: 'error', message: e instanceof Error ? e.message : 'The request failed.' }) },
    )
    return () => { live = false }
  }, [law.id, attempt])

  const point = load.status === 'ok' ? load.data.points.find((p) => p.metric === metric) : undefined
  const def = meta.metrics.find((m) => m.id === metric)

  const option = useMemo<EChartsOption | null>(() => {
    if (!point || !def) return null
    const num = (v: number) => (Number.isFinite(v) ? v : null)
    const fmt = (v: number) => formatMetric(v, def)
    return {
      ...baseOption(t),
      grid: { left: 62, right: 16, top: 12, bottom: 30 },
      tooltip: {
        ...(baseOption(t).tooltip as object), trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.line } },
        formatter: (raw: unknown) => {
          const ps = raw as { axisValue: number; seriesName: string; value: [number, number | null] }[]
          const rows = ps.map((p) => `<div style="display:flex;justify-content:space-between;gap:16px"><span>${p.seriesName}</span><b>${p.value[1] == null ? '–' : fmt(p.value[1])}</b></div>`).join('')
          return `<div style="font-size:12px"><div style="color:${t.ink2};margin-bottom:4px">${monthLabel(Number(ps[0]?.axisValue), startYear)}</div>${rows}</div>`
        },
      },
      xAxis: {
        type: 'value', min: point.months[0], max: point.months[point.months.length - 1], axisLine: { lineStyle: { color: t.line } }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: t.ink3, fontSize: 11, hideOverlap: true, formatter: (v: number) => monthLabel(v, startYear) },
      },
      yAxis: { type: 'value', scale: true, axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.ink3, fontSize: 11, formatter: (v: number) => fmt(v) } },
      series: [
        {
          name: 'With this law (actual)', type: 'line', showSymbol: false, symbol: 'circle', symbolSize: 7, lineStyle: { width: 2, color: t.country[law.country] }, itemStyle: { color: t.country[law.country], borderColor: t.surface, borderWidth: 2 },
          data: point.months.map((m, i) => [m, num(point.actual[i])]),
          markLine: { silent: true, symbol: 'none', animation: false, lineStyle: { color: t.ink3, type: 'dotted', width: 1 }, label: { formatter: 'In effect', color: t.ink3, fontSize: 10, position: 'insideEndTop' }, data: [{ xAxis: law.effective_month }] },
        },
        {
          name: 'Without this law', type: 'line', showSymbol: false, symbol: 'circle', symbolSize: 7, lineStyle: { width: 2, color: t.ink2, type: 'dashed' }, itemStyle: { color: t.ink2, borderColor: t.surface, borderWidth: 2 },
          data: point.months.map((m, i) => [m, num(point.without_law[i])]),
        },
      ],
    } as EChartsOption
  }, [point, def, t, law.country, law.effective_month, startYear])

  if (load.status === 'loading') {
    return (
      <div aria-busy="true" aria-label="Loading effect estimate">
        <Skeleton className="mb-3 h-8 w-48" />
        <Skeleton className="h-[240px] w-full" />
      </div>
    )
  }
  if (load.status === 'error') return <ErrorState title="Could not load the effect estimate" message={load.message} onRetry={() => setAttempt((a) => a + 1)} className="py-6" />
  if (!load.data.points.length || !point || !option) {
    return <p className="rounded-lg border border-line bg-sunken px-3 py-3 text-sm text-ink-3">No effect estimate is available for this law yet. Estimates need at least one month after the law takes effect.</p>
  }

  const good = def ? (def.higher_is_better ? point.effect_final > 0 : point.effect_final < 0) : false
  const flat = Math.abs(point.effect_final) < 1e-9
  return (
    <div>
      <div className="mb-3 flex items-end justify-between gap-4">
        <Select value={metric} onChange={(e) => setMetric(e.target.value)} aria-label="Metric for the effect chart" className="min-w-[220px]">
          {load.data.points.map((p) => <option key={p.metric} value={p.metric}>{meta.metrics.find((m) => m.id === p.metric)?.name ?? p.metric}</option>)}
        </Select>
        <Stat
          className="text-right"
          label={`Final effect, through ${monthLabel(load.data.through_month, startYear)}`}
          value={def ? formatMetricDelta(point.effect_final, def) : point.effect_final.toFixed(2)}
          deltaTone={flat ? 'neutral' : good ? 'good' : 'bad'}
          delta={flat ? '' : good ? 'better' : 'worse'}
        />
      </div>
      <div className="mb-1 flex flex-wrap gap-4 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-0 w-5 border-t-2" style={{ borderColor: `var(--c-${law.country})` }} />With this law (actual)</span>
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-0 w-5 border-t-2 border-dashed border-ink-2" />Without this law</span>
      </div>
      <EChart option={option} height={240} label={`${def?.name ?? metric}: actual compared with the same country without this law`} />
      <p className="mt-2 text-xs leading-relaxed text-ink-3">
        The dashed line is a re-run of the same country with this law removed and everything else held the same, so the gap between the lines is the law's estimated effect.
      </p>
    </div>
  )
}
