import { useMemo } from 'react'
import { EChart, COUNTRY_SYMBOL, useChartTokens, type EChartsOption } from '../../components'
import { useStartYear } from '../../hooks'
import { usePrefs } from '../../stores/prefs'
import { COUNTRY_IDS, COUNTRY_NAMES, type CountryId } from '../../lib/countries'
import { monthLabel } from '../../lib/time'
import { ISSUE_COLORS } from '../Pulse/common'

export interface WorldBand { from: number; to: number; label: string }

const finite = (v: number | undefined): v is number => v !== undefined && Number.isFinite(v)

function useAxes(months: number[]) {
  const startYear = useStartYear()
  const lo = months[0] ?? 0
  const hi = months[months.length - 1] ?? 1
  const x = useMemo(() => ({ type: 'value' as const, min: lo, max: hi, interval: Math.max(12, Math.ceil((hi - lo) / 6 / 12) * 12) }), [lo, hi])
  return { startYear, x }
}

/** Exports (solid) and imports (dashed) as a share of output, one small panel per country on a shared scale. */
export function ExportsImports({ months, exports, imports }: { months: number[]; exports: Record<CountryId, number[]>; imports: Record<CountryId, number[]> }) {
  const t = useChartTokens()
  const { startYear, x } = useAxes(months)
  const all = COUNTRY_IDS.flatMap((c) => [...(exports[c] ?? []), ...(imports[c] ?? [])]).filter(finite)
  const lo = Math.floor(Math.min(...all) - 0.5)
  const hi = Math.ceil(Math.max(...all) + 0.5)
  return (
    <div className="grid grid-cols-3 gap-2">
      {COUNTRY_IDS.map((c) => (
        <ExportsImportsPanel key={c} c={c} months={months} ex={exports[c] ?? []} im={imports[c] ?? []} lo={lo} hi={hi} t={t} startYear={startYear} x={x} />
      ))}
    </div>
  )
}

function ExportsImportsPanel({ c, months, ex, im, lo, hi, t, startYear, x }: { c: CountryId; months: number[]; ex: number[]; im: number[]; lo: number; hi: number; t: ReturnType<typeof useChartTokens>; startYear: number; x: ReturnType<typeof useAxes>['x'] }) {
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 34, right: 8, top: 10, bottom: 24 },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.line } },
      formatter: (raw: unknown) => {
        const m = Number((raw as { axisValue: number }[])[0]?.axisValue)
        const i = months.indexOf(m)
        const f = (v: number | undefined) => (finite(v) ? `${v.toFixed(1)}% of GDP` : '–')
        return `<div style="font-size:12px"><div style="color:${t.ink2};margin-bottom:4px">${monthLabel(m, startYear)}</div><div style="color:${t.countryInk[c]}">${COUNTRY_NAMES[c]}</div><div>Exports <b>${f(ex[i])}</b></div><div>Imports <b>${f(im[i])}</b></div></div>`
      },
    },
    xAxis: { ...x, axisLine: { lineStyle: { color: t.line } }, axisTick: { show: false }, splitLine: { show: false }, axisLabel: { color: t.ink3, fontSize: 11, hideOverlap: true, formatter: (v: number) => String(startYear + Math.round(v / 12)) } },
    yAxis: { type: 'value', min: lo, max: hi, axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.ink3, fontSize: 11 } },
    series: [
      { name: 'Exports', type: 'line', symbol: COUNTRY_SYMBOL[c], symbolSize: 7, showSymbol: false, lineStyle: { width: 2, color: t.country[c] }, itemStyle: { color: t.country[c], borderColor: t.surface, borderWidth: 2 }, data: months.map((m, i) => [m, finite(ex[i]) ? ex[i] : null]) },
      { name: 'Imports', type: 'line', symbol: COUNTRY_SYMBOL[c], symbolSize: 7, showSymbol: false, lineStyle: { width: 2, color: t.country[c], type: [5, 4] }, itemStyle: { color: t.country[c], borderColor: t.surface, borderWidth: 2 }, data: months.map((m, i) => [m, finite(im[i]) ? im[i] : null]) },
    ],
  }) as EChartsOption, [c, months, ex, im, lo, hi, t, startYear, x])
  return (
    <div>
      <div className="mb-0.5 text-xs font-medium" style={{ color: `var(--c-${c}-ink)` }}>{COUNTRY_NAMES[c]}</div>
      <EChart option={option} height={190} label={`Exports and imports as a share of GDP, ${COUNTRY_NAMES[c]}`} />
    </div>
  )
}

export interface GapPoint { month: number; demand: number; price: number }

/** Outside-world demand and price gaps (percent from trend) on one axis, with world-event bands. */
export function WorldGaps({ points, bands }: { points: GapPoint[]; bands: WorldBand[] }) {
  const t = useChartTokens()
  const theme = usePrefs((s) => s.theme)
  const months = points.map((p) => p.month)
  const { startYear, x } = useAxes(months)
  const [cDemand, cPrice] = ISSUE_COLORS[theme]
  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 44, right: 16, top: 24, bottom: 28 },
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.line } },
      formatter: (raw: unknown) => {
        const m = Number((raw as { axisValue: number }[])[0]?.axisValue)
        const p = points.find((q) => q.month === m)
        const ev = bands.filter((b) => m >= b.from && m <= b.to).map((b) => `<div style="margin-top:4px;color:${t.ink2};font-size:11px">World event: ${b.label}</div>`).join('')
        const f = (v: number | undefined) => (finite(v) ? `${v > 0 ? '+' : ''}${v.toFixed(2)}%` : '–')
        return `<div style="font-size:12px"><div style="color:${t.ink2};margin-bottom:4px">${monthLabel(m, startYear)}</div><div>Demand <b>${f(p?.demand)}</b></div><div>Prices <b>${f(p?.price)}</b></div>${ev}</div>`
      },
    },
    xAxis: { ...x, axisLine: { lineStyle: { color: t.line } }, axisTick: { show: false }, splitLine: { show: false }, axisLabel: { color: t.ink3, fontSize: 11, hideOverlap: true, formatter: (v: number) => String(startYear + Math.round(v / 12)) } },
    yAxis: { type: 'value', scale: true, name: '% from trend', nameTextStyle: { color: t.ink3, fontSize: 11, align: 'left' }, axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: t.grid } }, axisLabel: { color: t.ink3, fontSize: 11, formatter: (v: number) => `${v}` } },
    series: [
      {
        name: 'Demand', type: 'line', symbol: 'circle', symbolSize: 7, showSymbol: false, lineStyle: { width: 2, color: cDemand }, itemStyle: { color: cDemand, borderColor: t.surface, borderWidth: 2 }, data: points.map((p) => [p.month, p.demand]),
        markLine: { silent: true, symbol: 'none', animation: false, lineStyle: { color: t.ink3, type: 'dashed', width: 1 }, label: { show: false }, data: [{ yAxis: 0 }] },
        markArea: bands.length ? { silent: true, itemStyle: { color: t.shock }, label: { show: true, color: t.ink3, fontSize: 10, position: 'insideTop' }, data: bands.map((b, i) => [{ xAxis: b.from, name: b.label, label: { distance: 2 + (i % 2) * 13 } }, { xAxis: b.to }]) } : undefined,
      },
      { name: 'Prices', type: 'line', symbol: 'rect', symbolSize: 7, showSymbol: false, lineStyle: { width: 2, color: cPrice, type: [5, 4] }, itemStyle: { color: cPrice, borderColor: t.surface, borderWidth: 2 }, data: points.map((p) => [p.month, p.price]) },
    ],
  }) as EChartsOption, [points, bands, t, startYear, x, cDemand, cPrice])
  return (
    <div>
      <div className="mb-1 flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-ink-2">
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-0 w-5 border-t-2" style={{ borderColor: cDemand }} />Demand</span>
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-0 w-5 border-t-2 border-dashed" style={{ borderColor: cPrice }} />Prices</span>
        <span className="inline-flex items-center gap-1.5"><span className="inline-block h-3 w-4 rounded-sm border border-line bg-[var(--shock-band)]" />World event</span>
      </div>
      <EChart option={option} height={250} label="Outside-world demand and price gaps over time, with world events shaded" />
    </div>
  )
}
