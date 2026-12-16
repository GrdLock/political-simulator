import type { MetaPayload, MetricDef, SeriesPayload } from '../types/contracts'

/**
 * National debt in dollars, worked out in the dashboard from figures the simulation already reports:
 * GDP per person x population x debt-to-GDP. For information only: never scored and never sent to the simulation.
 * GDP is adjusted for inflation, so these are dollars at the prices of the run's first year.
 */
export const DEBT_TOTAL = 'national_debt'
export const DEBT_PER_PERSON = 'debt_per_person'

type Values = Record<string, number | undefined>

/** Total in trillions of dollars and debt per person in dollars. Negative when a government holds net savings. */
export function debtOf(v: Values, startPopulation: number): { total: number; perPerson: number } {
  const perPerson = ((v.gdp_per_capita ?? NaN) * (v.debt_to_gdp ?? NaN)) / 100
  // population changes only in connected runs
  return { total: (perPerson * (v.population_millions ?? startPopulation)) / 1e6, perPerson }
}

export const startPopulation = (meta: MetaPayload | null) => meta?.metric_baselines.population_millions ?? 100

export function withDebtMeta(meta: MetaPayload): MetaPayload {
  const like = meta.metrics.find((m) => m.id === 'debt_to_gdp')
  if (!like || meta.metrics.some((m) => m.id === DEBT_TOTAL)) return meta
  const note = 'Adjusted for inflation. For information only, not part of any score.'
  const base: MetricDef = { ...like, category: 'context', scored: false, connected_only: false }
  const start = debtOf(meta.metric_baselines, startPopulation(meta))
  return {
    ...meta,
    metrics: [
      ...meta.metrics,
      { ...base, id: DEBT_TOTAL, name: 'National debt', unit: '$ trillion', decimals: 2, normalization: { ...like.normalization, scale: 4 }, plausible_min: -20, plausible_max: 100, description: note },
      { ...base, id: DEBT_PER_PERSON, name: 'National debt per person', unit: '$', decimals: 0, normalization: { ...like.normalization, scale: 40000 }, plausible_min: -200000, plausible_max: 600000, description: note },
    ],
    metric_baselines: { ...meta.metric_baselines, [DEBT_TOTAL]: start.total, [DEBT_PER_PERSON]: start.perPerson },
  }
}

export function withDebtSeries(payload: SeriesPayload, startPop: number): SeriesPayload {
  const series = Object.fromEntries(
    Object.entries(payload.series).map(([c, s]) => {
      if (!s?.gdp_per_capita || !s.debt_to_gdp) return [c, s]
      const rows = s.gdp_per_capita.map((gdp, i) => debtOf({ gdp_per_capita: gdp, debt_to_gdp: s.debt_to_gdp[i], population_millions: s.population_millions?.[i] }, startPop))
      return [c, { ...s, [DEBT_TOTAL]: rows.map((r) => r.total), [DEBT_PER_PERSON]: rows.map((r) => r.perPerson) }]
    }),
  )
  return { ...payload, series }
}
