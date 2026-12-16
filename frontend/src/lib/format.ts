import type { MetricDef } from '../types/contracts'

const nf = (digits: number) => new Intl.NumberFormat('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits })
const cache = new Map<number, Intl.NumberFormat>()
const fmt = (digits: number) => {
  let f = cache.get(digits)
  if (!f) cache.set(digits, (f = nf(digits)))
  return f
}

export const formatNumber = (v: number, digits = 1) => (Number.isFinite(v) ? fmt(digits).format(v) : '–')

export interface MetricParts {
  prefix: string
  value: string
  suffix: string
}

const PREFIX_UNITS = new Set(['$'])
const TIGHT_SUFFIX = new Set(['%', 'pp'])

/** Splits a metric value into display parts so callers can style the unit separately. */
export function metricParts(value: number, def: Pick<MetricDef, 'unit' | 'decimals'> | undefined): MetricParts {
  if (!def) return { prefix: '', value: formatNumber(value, 1), suffix: '' }
  const text = formatNumber(value, def.decimals)
  if (PREFIX_UNITS.has(def.unit)) return { prefix: '$', value: text, suffix: '' }
  if (def.unit === '$ trillion') return { prefix: '$', value: text, suffix: ' trillion' }
  if (TIGHT_SUFFIX.has(def.unit)) return { prefix: '', value: text, suffix: def.unit === 'pp' ? ' pp' : '%' }
  if (def.unit === 'index' || def.unit === '0-100' || def.unit === '0-1' || def.unit === '0-10') return { prefix: '', value: text, suffix: '' }
  return { prefix: '', value: text, suffix: def.unit ? ` ${def.unit}` : '' }
}

/** Formats a metric value with its unit, using the metric's own decimals. */
export function formatMetric(value: number | undefined, def: Pick<MetricDef, 'unit' | 'decimals'> | undefined): string {
  if (value === undefined || !Number.isFinite(value)) return '–'
  const p = metricParts(value, def)
  return `${p.prefix}${p.value}${p.suffix}`
}

/** Signed change with the same precision as the metric. */
export function formatMetricDelta(delta: number, def: Pick<MetricDef, 'unit' | 'decimals'> | undefined): string {
  if (!Number.isFinite(delta)) return '–'
  const sign = delta > 0 ? '+' : delta < 0 ? '−' : ''
  return `${sign}${formatMetric(Math.abs(delta), def)}`
}

export const formatScore = (v: number) => (Number.isFinite(v) ? v.toFixed(1) : '–')

export function formatDelta(v: number, digits = 1) {
  if (!Number.isFinite(v)) return '–'
  const r = Number(v.toFixed(digits))
  if (r === 0) return '0.0'
  return `${r > 0 ? '+' : '−'}${Math.abs(r).toFixed(digits)}`
}

export function formatUsd(v: number) {
  if (v < 0.01) return '$0.00'
  return v < 100 ? `$${v.toFixed(2)}` : `$${Math.round(v).toLocaleString('en-US')}`
}

export function formatTokens(n: number) {
  if (n < 1000) return String(n)
  if (n < 1_000_000) return `${(n / 1000).toFixed(n < 10_000 ? 1 : 0)}k`
  return `${(n / 1_000_000).toFixed(2)}M`
}

export const formatPercent = (v: number, digits = 0) => `${(v * 100).toFixed(digits)}%`

export const titleCase = (s: string) => s.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())
