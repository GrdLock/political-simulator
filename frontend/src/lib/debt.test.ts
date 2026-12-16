import { describe, expect, it } from 'vitest'
import type { MetaPayload, SeriesPayload } from '../types/contracts'
import metaJson from '../mock/fixtures/meta.json'
import { DEBT_PER_PERSON, DEBT_TOTAL, debtOf, withDebtMeta, withDebtSeries } from './debt'
import { formatMetric, formatMetricDelta } from './format'

const meta = metaJson as unknown as MetaPayload

describe('national debt in dollars', () => {
  it('multiplies GDP per person, population and debt-to-GDP', () => {
    const d = debtOf({ gdp_per_capita: 60000, debt_to_gdp: 40, population_millions: 100 }, 1)
    expect(d.total).toBeCloseTo(2.4)
    expect(d.perPerson).toBeCloseTo(24000)
    expect(debtOf({ gdp_per_capita: 60000, debt_to_gdp: 40 }, 50).total).toBeCloseTo(1.2)
  })
  it('adds unscored metrics once and leaves the scored ones alone', () => {
    const m = withDebtMeta(meta)
    expect(withDebtMeta(m)).toBe(m)
    expect(m.metrics.filter((x) => x.scored)).toEqual(meta.metrics.filter((x) => x.scored))
    const def = m.metrics.find((x) => x.id === DEBT_TOTAL)
    expect(def?.scored).toBe(false)
    expect(formatMetric(2.846, def)).toBe('$2.85 trillion')
    expect(formatMetricDelta(-0.5, def)).toContain('0.50')
  })
  it('fills the series without changing the original', () => {
    const s = { months: [0, 1], series: { R: { gdp_per_capita: [60000, 61000], debt_to_gdp: [40, 41] } } } as unknown as SeriesPayload
    const out = withDebtSeries(s, 100)
    expect(out.series.R[DEBT_TOTAL][1]).toBeCloseTo(2.501)
    expect(out.series.R[DEBT_PER_PERSON]).toHaveLength(2)
    expect(s.series.R[DEBT_TOTAL]).toBeUndefined()
  })
})
