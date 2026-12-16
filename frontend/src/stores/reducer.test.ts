import { describe, expect, it } from 'vitest'
import type { Bill, ExternalState, Law, RunConfig, SimEvent } from '../types/contracts'
import { EVENT_PAYLOADS } from '../types/contracts'
import { EXTERNAL_HISTORY_KEPT, applyEvents, applyExternalHistory, applyFeed, emptyFeed, emptySeries } from './reducer'

const cfg: RunConfig = {
  seed: 1, years: 20, minutes_per_year: 7.5, open_mode: false, security_events: false, world_mode: 'isolated', governance: 'agents', llm_profile: 'mock',
  sensitivity: 'none', house_size: 61, senate_size: 21, personas_per_country: 150, households: 10000, start_year: 2025, label: '',
}
let id = 0
const ev = (type: string, payload: Record<string, unknown>, country: SimEvent['country'] = null, month = 1): SimEvent => ({
  id: ++id, month, ts_sim: '2025-01-01', ts_real: '', country, type: type as SimEvent['type'], payload,
})
const start = () => applyEvents(null, emptySeries(), [ev('run.started', { config: cfg }, null, 0)])

const ext = (month: number, demand = 0): ExternalState => ({
  month, world_demand_gap: demand, world_price_gap: 1, relations: { 'D-R': 0.2 }, flows: [{ source: 'R', target: 'D', exports: 10, migrants: 5 }], latent: {},
})

const bill = { id: 'b1', country: 'R', title: 'T', stage: 'introduced' } as unknown as Bill
const law = { id: 'l1', country: 'R', title: 'Law', status: 'active' } as unknown as Law

describe('applyEvents', () => {
  it('ignores events before run.started', () => {
    const r = applyEvents(null, emptySeries(), [ev('clock.month', { month: 1, sim_date: '2025-01-01' })])
    expect(r.world).toBeNull()
  })

  it('creates a world on run.started and resets series', () => {
    const r = start()
    expect(r.world?.countries.R.bills).toEqual({})
    expect(r.series.months).toEqual([0])
  })

  it('does not mutate inputs and keeps identity when nothing changed', () => {
    const a = start()
    const frozen = JSON.stringify(a)
    const b = applyEvents(a.world, a.series, [ev('bill.updated', { bill }, 'R')])
    expect(JSON.stringify(a)).toBe(frozen)
    expect(b.world).not.toBe(a.world)
    const stale = { ...ev('run.paused', {}), id: 1 }
    const c = applyEvents(b.world, b.series, [stale])
    expect(c.world).toBe(b.world)
  })

  it('upserts bills, laws, votes and is idempotent', () => {
    const a = start()
    const e1 = ev('bill.updated', { bill }, 'R')
    const e2 = ev('bill.updated', { bill: { ...bill, stage: 'enacted' } }, 'R')
    const b = applyEvents(a.world, a.series, [e1, e2, ev('law.updated', { law, change: 'enacted' }, 'R')])
    expect(b.world?.countries.R.bills.b1.stage).toBe('enacted')
    expect(Object.keys(b.world!.countries.R.laws)).toEqual(['l1'])
    expect(b.world?.last_event_id).toBe(e2.id + 1)
  })

  it('appends metrics.monthly to series and aligns countries by month', () => {
    const a = start()
    const r = applyEvents(a.world, a.series, [
      ev('metrics.monthly', { month: 1, metrics: { unemployment: 5.1 } }, 'R', 1),
      ev('metrics.monthly', { month: 1, metrics: { unemployment: 5.2 } }, 'D', 1),
      ev('metrics.monthly', { month: 2, metrics: { unemployment: 5.0 } }, 'R', 2),
    ])
    expect(r.series.months).toEqual([0, 1, 2])
    expect(r.series.series.R.unemployment.slice(1)).toEqual([5.1, 5.0])
    expect(r.series.series.D.unemployment[1]).toBe(5.2)
    expect(r.world?.countries.R.metrics.unemployment).toBe(5.0)
  })

  it('replaces a repeated month instead of duplicating', () => {
    const a = start()
    const r = applyEvents(a.world, a.series, [
      ev('metrics.monthly', { month: 1, metrics: { gini: 0.46 } }, 'R'),
      ev('metrics.monthly', { month: 1, metrics: { gini: 0.47 } }, 'R'),
    ])
    expect(r.series.months).toEqual([0, 1])
    expect(r.series.series.R.gini[1]).toBe(0.47)
  })

  it('handles shocks, institutions, shutdowns, budget and merges', () => {
    const a = start()
    const shock = { id: 's1', type: 'recession', name: 'Downturn', start_month: 5, duration_months: 12, severity: 0.5, effects: {}, target_role: null, description: '' }
    const r = applyEvents(a.world, a.series, [
      ev('shock.started', { shock }),
      ev('shock.ended', { shock: { ...shock, duration_months: 10 } }),
      ev('shutdown.started', { reason: 'x' }, 'D'),
      ev('budget.passed', { bill_id: 'b', sim_year: 2026 }, 'D'),
      ev('levers.changed', { levers: { minimum_wage: 9 } }, 'L'),
      ev('levers.changed', { levers: { tax_sales: 3 } }, 'L'),
    ])
    expect(r.world!.shock_schedule).toHaveLength(1)
    expect(r.world!.shock_schedule[0].duration_months).toBe(10)
    expect(r.world!.countries.D.institutions.shutdown_active).toBe(true)
    expect(r.world!.countries.D.institutions.budget_year_passed).toBe(2026)
    expect(r.world!.countries.L.levers).toEqual({ minimum_wage: 9, tax_sales: 3 })
    const r2 = applyEvents(r.world, r.series, [ev('shutdown.ended', {}, 'D')])
    expect(r2.world!.countries.D.institutions.shutdown_active).toBe(false)
  })

  it('caps posts and upserts polls, elections, precedents, cases, justices', () => {
    const a = start()
    const posts = Array.from({ length: 230 }, (_, i) => ev('citizen.post', { post: { id: `p${i}`, country: 'R', text: 'x' } }, 'R'))
    const r = applyEvents(a.world, a.series, [
      ...posts,
      ev('poll.result', { poll: { country: 'R', month: 3, approval: 40 } }, 'R'),
      ev('poll.result', { poll: { country: 'R', month: 3, approval: 42 } }, 'R'),
      ev('election.held', { election: { id: 'e1', country: 'R', month: 11 } }, 'R'),
      ev('precedent.added', { precedent: { id: 'pr1', country: 'R' } }, 'R'),
      ev('case.updated', { case: { id: 'c1', country: 'R', stage: 'petition' } }, 'R'),
      ev('case.updated', { case: { id: 'c1', country: 'R', stage: 'decided' } }, 'R'),
      ev('justice.nominated', { justice: { id: 'j1', country: 'R', active: false } }, 'R'),
      ev('justice.confirmed', { justice: { id: 'j1', country: 'R', active: true } }, 'R'),
    ])
    const R = r.world!.countries.R
    expect(R.posts).toHaveLength(200)
    expect(R.posts.at(-1)?.id).toBe('p229')
    expect(R.polls).toHaveLength(1)
    expect(R.polls[0].approval).toBe(42)
    expect(R.elections).toHaveLength(1)
    expect(R.precedents).toHaveLength(1)
    expect(R.cases.c1.stage).toBe('decided')
    expect(R.justices.j1.active).toBe(true)
  })

  it('covers every event type in EVENT_PAYLOADS without throwing', () => {
    const a = start()
    const samples: Record<string, Record<string, unknown>> = {
      'run.started': { config: cfg },
      'clock.month': { month: 3, sim_date: '2025-03-01' },
      'score.snapshot': { score: { month: 3, country: 'R', category_scores: {}, overall: 100, preset: 'balanced' } },
      'executive_order.issued': { order: { id: 'o1', country: 'R' }, law: { id: 'l2', country: 'R' } },
      'institutions.updated': { institutions: { president_id: 'x' }, factions_balance: { R_POP: 5 } },
      'politicians.updated': { politicians: { p1: { id: 'p1' } } },
      'citizens.updated': { citizens: { c1: { id: 'c1' } } },
      'external.updated': { external: ext(3) },
      'justice.rejected': { justice: { id: 'j2', country: 'R' } },
      'justice.vacated': { justice: { id: 'j2', country: 'R' }, reason: 'x' },
    }
    const events = Object.keys(EVENT_PAYLOADS).map((t) => ev(t, samples[t] ?? { bill, vote: { id: 'v', country: 'R' }, law, shock: { id: 's' }, case: { id: 'c', country: 'R' }, precedent: { id: 'p' }, election: { id: 'e', country: 'R' }, justice: { id: 'j', country: 'R' }, poll: { country: 'R', month: 1 }, post: { id: 'q', country: 'R' }, score: { month: 1, country: 'R', preset: 'x' }, month: 1, metrics: { a: 1 }, levers: {}, message: 'm', text: 'h', kind: 'k', sim_year: 2025, reason: 'r' }, 'R'))
    expect(() => applyEvents(a.world, a.series, events)).not.toThrow()
    expect(Object.keys(EVENT_PAYLOADS).length).toBe(33)
  })
})

describe('external.updated', () => {
  it('sets world.external and replaces it on the next sample', () => {
    const a = start()
    expect(a.world?.external).toBeNull()
    const b = applyEvents(a.world, a.series, [ev('external.updated', { external: ext(3, 1.5) })])
    expect(b.world?.external?.world_demand_gap).toBe(1.5)
    const c = applyEvents(b.world, b.series, [ev('external.updated', { external: ext(6, -2) })])
    expect(c.world?.external?.month).toBe(6)
    expect(b.world?.external?.month).toBe(3)
  })

  it('builds a bounded, de-duplicated history and resets on run.started', () => {
    let h = applyExternalHistory([], [ev('external.updated', { external: ext(3) }), ev('external.updated', { external: ext(3, 4) }), ev('external.updated', { external: ext(6) })])
    expect(h.map((x) => x.month)).toEqual([3, 6])
    expect(h[0].world_demand_gap).toBe(4)
    const many = Array.from({ length: EXTERNAL_HISTORY_KEPT + 20 }, (_, i) => ev('external.updated', { external: ext((i + 1) * 3) }))
    h = applyExternalHistory(h, many)
    expect(h).toHaveLength(EXTERNAL_HISTORY_KEPT)
    expect(h.at(-1)?.month).toBe((EXTERNAL_HISTORY_KEPT + 20) * 3)
    expect(applyExternalHistory(h, [ev('run.started', { config: cfg })])).toEqual([])
  })

  it('keeps identity when no external events arrive', () => {
    const h = applyExternalHistory([], [ev('external.updated', { external: ext(3) })])
    expect(applyExternalHistory(h, [ev('clock.month', { month: 4, sim_date: '' })])).toBe(h)
  })
})

describe('applyFeed', () => {
  it('collects headlines without duplicates and warnings', () => {
    const e = ev('headline', { text: 'Hello', kind: 'law' }, 'R')
    const f = applyFeed(emptyFeed(), [e, e, ev('llm.warning', { message: 'slow', provider: 'ollama' })])
    expect(f.headlines).toHaveLength(1)
    expect(f.warnings[0].message).toBe('slow')
  })
})
