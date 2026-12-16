import { useEffect, useMemo, useRef } from 'react'
import type { ECharts } from 'echarts/core'
import { echarts, type EChartsOption } from './echarts'
import { baseOption, useChartTokens } from './chartTheme'
import { cn } from '../lib/cn'

interface Props {
  option: EChartsOption
  className?: string
  height?: number | string
  /** Accessible description of the chart. */
  label?: string
  onReady?: (chart: ECharts) => void
  onEvents?: Record<string, (params: unknown) => void>
}

/**
 * Theme-aware ECharts wrapper: tree-shaken core, resizes with its container, re-themes when the theme changes.
 * Pass a complete option; tooltip/text defaults from `baseOption(tokens)` are merged underneath.
 */
export function EChart({ option, className, height = 280, label, onReady, onEvents }: Props) {
  const ref = useRef<HTMLDivElement>(null)
  const chart = useRef<ECharts | null>(null)
  const tokens = useChartTokens()
  const merged = useMemo(() => ({ ...baseOption(tokens), ...option }), [tokens, option])
  const latest = useRef(merged)
  const events = useRef(onEvents)
  const ready = useRef(onReady)

  useEffect(() => {
    latest.current = merged
    events.current = onEvents
    ready.current = onReady
  })

  useEffect(() => {
    const el = ref.current
    if (!el) return
    const c = echarts.init(el, undefined, { renderer: 'canvas' })
    chart.current = c
    c.setOption(latest.current)
    ready.current?.(c)
    for (const name of Object.keys(events.current ?? {})) c.on(name, (p) => events.current?.[name]?.(p))
    const ro = new ResizeObserver(() => c.resize())
    ro.observe(el)
    return () => {
      ro.disconnect()
      c.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    chart.current?.setOption(merged, { notMerge: true })
  }, [merged])

  return <div ref={ref} role="img" aria-label={label} className={cn('w-full', className)} style={{ height }} />
}
