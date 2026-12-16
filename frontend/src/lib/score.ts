import type { MetaPayload, MetricDef, ScorePreset } from '../types/contracts'
import { COUNTRY_IDS, type CountryId } from './countries'

export type Weights = Record<string, number>

export const SCORE_CATEGORIES = ['economy', 'health', 'wellbeing', 'safety', 'opportunity', 'freedom', 'sustainability'] as const

export const CATEGORY_LABELS: Record<string, string> = {
  economy: 'Economy',
  health: 'Health',
  wellbeing: 'Wellbeing',
  safety: 'Safety',
  opportunity: 'Opportunity and fairness',
  freedom: 'Freedom',
  sustainability: 'Sustainability',
  context: 'Context',
}

export const CATEGORY_SHORT: Record<string, string> = {
  economy: 'Economy',
  health: 'Health',
  wellbeing: 'Wellbeing',
  safety: 'Safety',
  opportunity: 'Opportunity',
  freedom: 'Freedom',
  sustainability: 'Sustainability',
}

/** score = 100 + 100 * tanh(sign * (value - baseline) / scale). Baseline scores 100, range (0, 200). */
export function normalizeMetric(value: number, baseline: number, scale: number, higherIsBetter: boolean): number {
  const sign = higherIsBetter ? 1 : -1
  return 100 + 100 * Math.tanh((sign * (value - baseline)) / scale)
}

export function normalizeWithDef(value: number, def: MetricDef, baseline: number): number {
  return normalizeMetric(value, baseline, def.normalization.scale, def.higher_is_better)
}

/** Equal-weighted mean of the normalized scored metrics in each category. Missing values are skipped. */
export function categoryScores(
  values: Record<string, number | undefined>,
  metrics: MetricDef[],
  baselines: Record<string, number>,
): Record<string, number> {
  const sums: Record<string, { s: number; n: number }> = {}
  for (const def of metrics) {
    if (!def.scored) continue
    const v = values[def.id]
    const b = baselines[def.id]
    if (v === undefined || !Number.isFinite(v) || b === undefined) continue
    const acc = (sums[def.category] ??= { s: 0, n: 0 })
    acc.s += normalizeWithDef(v, def, b)
    acc.n += 1
  }
  const out: Record<string, number> = {}
  for (const [cat, { s, n }] of Object.entries(sums)) if (n > 0) out[cat] = s / n
  return out
}

/** Weighted mean over categories that have a score. Weights are renormalized, so they need not sum to 1. */
export function overallScore(cats: Record<string, number>, weights: Weights): number {
  let s = 0
  let w = 0
  for (const [cat, score] of Object.entries(cats)) {
    const wt = weights[cat] ?? 0
    if (wt <= 0) continue
    s += wt * score
    w += wt
  }
  return w > 0 ? s / w : NaN
}

export function normalizeWeights(weights: Weights): Weights {
  const total = Object.values(weights).reduce((a, b) => a + Math.max(b, 0), 0)
  if (total <= 0) return { ...weights }
  return Object.fromEntries(Object.entries(weights).map(([k, v]) => [k, Math.max(v, 0) / total]))
}

export function presetWeights(presets: ScorePreset[], id: string): Weights | undefined {
  return presets.find((p) => p.id === id)?.weights
}

export interface ScoreSeries {
  months: number[]
  overall: number[]
  categories: Record<string, number[]>
}

/** Computes per-month category and overall scores for one country from its metric series. */
export function scoreSeries(
  months: number[],
  metricSeries: Record<string, number[]> | undefined,
  meta: Pick<MetaPayload, 'metrics' | 'metric_baselines'>,
  weights: Weights,
): ScoreSeries {
  const overall: number[] = []
  const categories: Record<string, number[]> = {}
  const scored = meta.metrics.filter((m) => m.scored)
  const cats = Array.from(new Set(scored.map((m) => m.category)))
  for (const c of cats) categories[c] = []
  for (let i = 0; i < months.length; i++) {
    const vals: Record<string, number | undefined> = {}
    if (metricSeries) for (const m of scored) vals[m.id] = metricSeries[m.id]?.[i]
    const cs = categoryScores(vals, meta.metrics, meta.metric_baselines)
    for (const c of cats) categories[c].push(cs[c] ?? NaN)
    overall.push(overallScore(cs, weights))
  }
  return { months, overall, categories }
}

export type ScoresByCountry = Record<CountryId, ScoreSeries>

export function scoreAllCountries(
  months: number[],
  series: Record<string, Record<string, number[]>>,
  meta: Pick<MetaPayload, 'metrics' | 'metric_baselines'>,
  weights: Weights,
): ScoresByCountry {
  const out = {} as ScoresByCountry
  for (const c of COUNTRY_IDS) out[c] = scoreSeries(months, series[c], meta, weights)
  return out
}

/** Last finite value in an array, or NaN. */
export function lastFinite(arr: number[] | undefined): number {
  if (!arr) return NaN
  for (let i = arr.length - 1; i >= 0; i--) if (Number.isFinite(arr[i])) return arr[i]
  return NaN
}

/** Competition rank (1 = highest). Ties share a rank; scores within 0.05 are treated as tied. */
export function rankCountries(scores: Record<CountryId, number>): Record<CountryId, number> {
  const out = {} as Record<CountryId, number>
  for (const c of COUNTRY_IDS) {
    if (!Number.isFinite(scores[c])) {
      out[c] = 0
      continue
    }
    out[c] = 1 + COUNTRY_IDS.filter((o) => Number.isFinite(scores[o]) && scores[o] - scores[c] > 0.05).length
  }
  return out
}
