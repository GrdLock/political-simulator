import { useMemo } from 'react'
import { EChart } from './EChart'
import { COUNTRY_SYMBOL, useChartTokens } from './chartTheme'
import type { EChartsOption } from './echarts'
import { COUNTRY_IDS, COUNTRY_NAMES, type CountryId } from '../lib/countries'
import { monthLabel } from '../lib/time'
import { useStartYear } from '../hooks'

export interface LineSeries {
  id: CountryId
  name?: string
  /** Values aligned to `months`; NaN or undefined leaves a gap. */
  data: (number | undefined)[]
}

export interface Band {
  from: number
  to: number
  label?: string
}

export interface Marker {
  month: number
  country: CountryId
  label: string
}

interface Props {
  months: number[]
  series: LineSeries[]
  height?: number
  /** Dashed reference line (for example the baseline score of 100). */
  baseline?: { value: number; label?: string }
  bands?: Band[]
  markers?: Marker[]
  yMin?: number | 'dataMin'
  yMax?: number | 'dataMax'
  format?: (v: number) => string
  yName?: string
  /** Visible month range [from, to]; defaults to all data. */
  range?: [number, number]
  /** Show the country legend above the chart. */
  legend?: boolean
  compact?: boolean
  label?: string
}

/** Three-country line chart. Fixed R, D, L order, circle/square/diamond markers so identity never depends on color alone. */
export function LineChart({ months, series, height = 300, baseline, bands, markers, yMin = 'dataMin', yMax = 'dataMax', format = (v) => v.toFixed(1), yName, range, legend = true, compact, label }: Props) {
  const t = useChartTokens()
  const startYear = useStartYear()
  const option = useMemo<EChartsOption>(() => {
    const ordered = COUNTRY_IDS.map((id) => series.find((s) => s.id === id)).filter((s): s is LineSeries => !!s)
    const lo = range?.[0] ?? months[0] ?? 0
    const hi = range?.[1] ?? months[months.length - 1] ?? 1
    const xLabel = (m: number) => monthLabel(m, startYear)
    const mk = (cid: CountryId) => (markers ?? []).filter((m) => m.country === cid)
    return {
      grid: { left: compact ? 40 : 56, right: 18, top: legend ? 34 : 14, bottom: compact ? 24 : 34 },
      legend: legend ? {
        top: 0, left: 0, icon: 'circle', itemGap: 18, textStyle: { color: t.ink2, fontSize: 12 }, selectedMode: false,
        data: ordered.map((s) => ({ name: s.name ?? COUNTRY_NAMES[s.id], icon: COUNTRY_SYMBOL[s.id], itemStyle: { color: t.country[s.id] } })),
        itemWidth: 10, itemHeight: 10,
      } : { show: false },
      tooltip: {
        trigger: 'axis', axisPointer: { type: 'line', lineStyle: { color: t.line, width: 1 } },
        formatter: (raw: unknown) => {
          const params = raw as { axisValue: number; seriesName: string; value: [number, number]; color: string; seriesIndex: number }[]
          const first = params[0]
          if (!first) return ''
          const m = Number(first.axisValue)
          const rows = ordered.map((s, i) => {
            const idx = months.indexOf(m)
            const v = s.data[idx]
            const sym = s.id === 'R' ? '●' : s.id === 'D' ? '■' : '◆'
            return `<div style="display:flex;justify-content:space-between;gap:18px"><span style="color:${t.countryInk[s.id]}">${sym} ${s.name ?? COUNTRY_NAMES[s.id]}</span><b style="font-variant-numeric:tabular-nums">${v === undefined || !Number.isFinite(v) ? '–' : format(v)}</b></div>${i === ordered.length - 1 ? '' : ''}`
          })
          const active = (bands ?? []).filter((b) => b.label && m >= b.from && m <= b.to).map((b) => `<div style="margin-top:4px;color:${t.ink2};font-size:11px">Shock: ${b.label}</div>`)
          const hits = (markers ?? []).filter((x) => x.month === m).map((x) => `<div style="margin-top:4px;color:${t.ink2};font-size:11px">${x.country}: ${x.label}</div>`)
          return `<div style="font-size:12px"><div style="color:${t.ink2};margin-bottom:4px">${xLabel(m)}</div>${rows.join('')}${active.join('')}${hits.join('')}</div>`
        },
      },
      xAxis: {
        type: 'value', min: lo, max: hi, interval: Math.max(12, Math.ceil((hi - lo) / 6 / 12) * 12),
        axisLine: { lineStyle: { color: t.line } }, axisTick: { show: false }, splitLine: { show: false },
        axisLabel: { color: t.ink3, fontSize: 11, hideOverlap: true, formatter: (v: number) => String(startYear + Math.round(v / 12)) },
      },
      yAxis: {
        type: 'value', scale: true, name: yName,
        // Whole-number formats would repeat labels on a narrow range, so snap the axis to whole numbers.
        ...(format(0.4) === format(0) ? { minInterval: 1, min: yMin === 'dataMin' ? (v: { min: number }) => Math.floor(v.min) : yMin, max: yMax === 'dataMax' ? (v: { max: number }) => Math.ceil(v.max) : yMax } : { min: yMin, max: yMax }), nameTextStyle: { color: t.ink3, fontSize: 11, align: 'left' },
        axisLine: { show: false }, axisTick: { show: false }, splitLine: { lineStyle: { color: t.grid } },
        axisLabel: { color: t.ink3, fontSize: 11, formatter: (v: number) => format(v) },
      },
      series: ordered.map((s, si) => ({
        name: s.name ?? COUNTRY_NAMES[s.id], type: 'line', symbol: COUNTRY_SYMBOL[s.id], symbolSize: 7, showSymbol: false, emphasis: { focus: 'none', scale: 1.4 },
        lineStyle: { width: 2, color: t.country[s.id] }, itemStyle: { color: t.country[s.id], borderColor: t.surface, borderWidth: 2 },
        data: months.map((m, i) => [m, Number.isFinite(s.data[i]) ? s.data[i] : null]),
        connectNulls: false,
        ...(si === 0 && (baseline || bands?.length) ? {
          markLine: baseline ? {
            silent: true, symbol: 'none', animation: false, lineStyle: { color: t.ink3, type: 'dashed', width: 1 },
            label: { show: !!baseline.label, formatter: baseline.label, color: t.ink3, fontSize: 10, position: 'insideEndTop' }, data: [{ yAxis: baseline.value }],
          } : undefined,
          markArea: bands?.length ? {
            silent: true, itemStyle: { color: t.shock }, label: { show: false }, // names are in the tooltip; long runs have too many to print
            data: bands.map((b) => [{ xAxis: b.from, name: b.label }, { xAxis: b.to }]),
          } : undefined,
        } : {}),
        ...(mk(s.id).length ? {
          markPoint: {
            symbol: COUNTRY_SYMBOL[s.id], symbolSize: 9, itemStyle: { color: t.surface, borderColor: t.country[s.id], borderWidth: 2 }, label: { show: false }, animation: false,
            data: mk(s.id).map((x) => ({ coord: [x.month, s.data[months.indexOf(x.month)] ?? 0], name: x.label })).filter((d) => Number.isFinite(d.coord[1])),
          },
        } : {}),
      })),
    } as EChartsOption
  }, [months, series, baseline, bands, markers, yMin, yMax, format, yName, range, legend, compact, t, startYear])
  return <EChart option={option} height={height} label={label ?? 'Line chart of three countries over time'} />
}
