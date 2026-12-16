import { useMemo } from 'react'
import { EChart } from './EChart'
import { COUNTRY_SYMBOL, useChartTokens } from './chartTheme'
import type { EChartsOption } from './echarts'
import { COUNTRY_IDS, COUNTRY_NAMES, type CountryId } from '../lib/countries'

interface Props {
  indicators: { key: string; label: string }[]
  /** Category scores per country (about 0-200, baseline 100). */
  values: Partial<Record<CountryId, Record<string, number>>>
  /** Show only these countries (default all three). */
  only?: CountryId[]
  height?: number
  min?: number
  max?: number
  legend?: boolean
  label?: string
}

/** Category radar. Polygons use a light fill and a 2px outline; the dashed ring marks the baseline of 100. */
export function Radar({ indicators, values, only, height = 260, min = 40, max = 160, legend = false, label }: Props) {
  const t = useChartTokens()
  const option = useMemo<EChartsOption>(() => {
    const ids = COUNTRY_IDS.filter((c) => !only || only.includes(c))
    return {
      legend: legend ? { top: 0, icon: 'circle', textStyle: { color: t.ink2, fontSize: 12 }, selectedMode: false, itemWidth: 10, itemHeight: 10 } : { show: false },
      tooltip: { trigger: 'item' },
      radar: {
        center: ['50%', legend ? '56%' : '52%'], radius: '66%', splitNumber: 4, indicator: indicators.map((i) => ({ name: i.label, min, max })),
        axisName: { color: t.ink2, fontSize: 11 }, axisLine: { lineStyle: { color: t.grid } }, splitLine: { lineStyle: { color: t.grid } }, splitArea: { show: false },
      },
      series: [{
        type: 'radar', symbol: 'circle', symbolSize: 4,
        data: ids.map((c) => ({
          name: COUNTRY_NAMES[c], symbol: COUNTRY_SYMBOL[c],
          value: indicators.map((i) => Number((values[c]?.[i.key] ?? min).toFixed(1))),
          lineStyle: { color: t.country[c], width: 2 }, itemStyle: { color: t.country[c] }, areaStyle: { color: t.country[c], opacity: 0.1 },
        })),
      }],
    } as EChartsOption
  }, [indicators, values, only, min, max, legend, t])
  return <EChart option={option} height={height} label={label ?? 'Radar chart of category scores'} />
}
