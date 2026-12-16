import { describe, expect, it } from 'vitest'
import type { MetricDef } from '../types/contracts'
import { categoryScores, normalizeMetric, normalizeWeights, overallScore, rankCountries, scoreSeries } from './score'

const def = (id: string, category: MetricDef['category'], scale: number, hib: boolean, scored = true): MetricDef => ({
  id, name: id, category, unit: '', higher_is_better: hib, scored, normalization: { method: 'tanh', scale }, module: '', decimals: 1,
  plausible_min: 0, plausible_max: 100, description: '', connected_only: false,
})
const metrics = [def('a', 'economy', 10, true), def('b', 'economy', 5, false), def('c', 'health', 10, true), def('ctx', 'context', 1, true, false)]
const baselines = { a: 50, b: 5, c: 20, ctx: 1 }

describe('normalizeMetric', () => {
  it('scores baseline as 100 and stays inside (0, 200)', () => {
    expect(normalizeMetric(50, 50, 10, true)).toBe(100)
    expect(normalizeMetric(1e9, 50, 10, true)).toBeLessThanOrEqual(200)
    expect(normalizeMetric(-1e9, 50, 10, true)).toBeGreaterThanOrEqual(0)
  })
  it('equals 100 + 100*tanh(1) one scale above baseline', () => {
    expect(normalizeMetric(60, 50, 10, true)).toBeCloseTo(100 + 100 * Math.tanh(1), 10)
  })
  it('inverts for lower-is-better metrics', () => {
    expect(normalizeMetric(10, 5, 5, false)).toBeCloseTo(100 - 100 * Math.tanh(1), 10)
    expect(normalizeMetric(0, 5, 5, false)).toBeGreaterThan(100)
  })
})

describe('categoryScores and overall', () => {
  it('takes the equal-weighted mean per category and ignores unscored metrics', () => {
    const cs = categoryScores({ a: 60, b: 5, c: 20, ctx: 99 }, metrics, baselines)
    expect(cs.economy).toBeCloseTo((100 + 100 * Math.tanh(1) + 100) / 2, 10)
    expect(cs.health).toBe(100)
    expect(cs.context).toBeUndefined()
  })
  it('skips missing values', () => {
    const cs = categoryScores({ a: 60 }, metrics, baselines)
    expect(cs.economy).toBeCloseTo(100 + 100 * Math.tanh(1), 10)
    expect(cs.health).toBeUndefined()
  })
  it('weights categories and renormalizes', () => {
    expect(overallScore({ economy: 120, health: 80 }, { economy: 3, health: 1 })).toBeCloseTo(110, 10)
    expect(overallScore({ economy: 120, health: 80 }, { economy: 0.75, health: 0.25 })).toBeCloseTo(110, 10)
    expect(overallScore({ economy: 120 }, { economy: 0.2, health: 0.8 })).toBe(120)
    expect(overallScore({}, { economy: 1 })).toBeNaN()
  })
  it('normalizeWeights sums to one', () => {
    const w = normalizeWeights({ x: 2, y: 6, z: -1 })
    expect(w.x + w.y + w.z).toBeCloseTo(1, 10)
  })
})

describe('scoreSeries', () => {
  it('recomputes the overall line when weights change without new data', () => {
    const months = [0, 1]
    const s = { a: [50, 60], b: [5, 5], c: [20, 20] }
    const meta = { metrics, metric_baselines: baselines }
    const econ = scoreSeries(months, s, meta, { economy: 1, health: 0 })
    const health = scoreSeries(months, s, meta, { economy: 0, health: 1 })
    expect(econ.overall[0]).toBe(100)
    expect(econ.overall[1]).toBeGreaterThan(100)
    expect(health.overall[1]).toBe(100)
    expect(econ.categories.economy).toHaveLength(2)
  })
})

describe('rankCountries', () => {
  it('ranks high to low and shares ties', () => {
    expect(rankCountries({ R: 101, D: 105, L: 101 })).toEqual({ R: 2, D: 1, L: 2 })
    expect(rankCountries({ R: NaN, D: 1, L: 2 })).toEqual({ R: 0, D: 2, L: 1 })
  })
})
