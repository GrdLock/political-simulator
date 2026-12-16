import { describe, expect, it } from 'vitest'
import { EVENT_PAYLOADS } from '../types/contracts'
import { applyEvents, emptySeries } from '../stores/reducer'
import { catalog, meta } from './backend'
import { generateRun } from './generator'

const cfg = { ...meta.default_config, seed: 42 }

describe('mock generator', () => {
  const t0 = performance.now()
  const a = generateRun(meta, catalog, cfg)
  const ms = performance.now() - t0
  const flat = a.byMonth.flat()

  it('is deterministic for a seed and differs across seeds', () => {
    const b = generateRun(meta, catalog, cfg)
    expect(JSON.stringify(b.byMonth)).toBe(JSON.stringify(a.byMonth))
    const c = generateRun(meta, catalog, { ...cfg, seed: 43 })
    expect(JSON.stringify(c.byMonth)).not.toBe(JSON.stringify(a.byMonth))
  })

  it('emits strictly increasing ids and covers every event type except run.paused/resumed/error/external.updated', () => {
    for (let i = 1; i < flat.length; i++) expect(flat[i].id).toBe(flat[i - 1].id + 1)
    const types = new Set(flat.map((e) => e.type))
    const missing = Object.keys(EVENT_PAYLOADS).filter((t) => !types.has(t as never))
    expect(missing.sort()).toEqual(['external.updated', 'run.error', 'run.paused', 'run.resumed'])
  })

  it('reduces to a populated world with 240 months of series and several laws, cases and elections per country', () => {
    const { world, series } = applyEvents(null, emptySeries(), flat)
    expect(series.months.length).toBe(241)
    for (const c of ['R', 'D', 'L']) {
      const cs = world!.countries[c]
      expect(Object.keys(cs.laws).length).toBeGreaterThan(20)
      expect(Object.keys(cs.bills).length).toBeGreaterThan(100)
      expect(Object.keys(cs.cases).length).toBeGreaterThan(3)
      expect(cs.elections.length).toBeGreaterThan(10)
      expect(Object.keys(cs.justices).length).toBeGreaterThanOrEqual(9)
      expect(cs.polls.length).toBe(80)
      expect(series.series[c].unemployment.length).toBe(241)
    }
    console.info(`generated ${flat.length} events in ${ms.toFixed(0)} ms; laws R/D/L`, ['R', 'D', 'L'].map((c) => Object.keys(world!.countries[c].laws).length))
  })

  it('polls pending bills so Pulse has bill support to show', () => {
    const { world } = applyEvents(null, emptySeries(), flat)
    for (const c of ['R', 'D', 'L']) {
      const withSupport = world!.countries[c].polls.filter((p) => Object.keys(p.bill_support).length > 0)
      expect(withSupport.length).toBeGreaterThan(0)
      for (const v of withSupport.flatMap((p) => Object.values(p.bill_support))) expect(v).toBeGreaterThan(0)
    }
  })

  it('puts every citizen in the home party in isolated runs, spread across its factions', () => {
    const { world } = applyEvents(null, emptySeries(), flat)
    for (const c of ['R', 'D', 'L']) {
      const cits = Object.values(world!.countries[c].citizens)
      expect(cits.every((x) => x.party_id === c && meta.factions.find((f) => f.id === x.faction)?.party === c)).toBe(true)
      expect(new Set(cits.map((x) => x.faction)).size).toBeGreaterThan(1)
    }
  })

  it('applies identical shocks to all countries', () => {
    const shocks = flat.filter((e) => e.type === 'shock.started')
    expect(shocks.every((e) => e.country === null)).toBe(true)
  })
})

describe('mock generator, connected world', () => {
  const run = generateRun(meta, catalog, { ...cfg, world_mode: 'connected' })
  const flat = run.byMonth.flat()
  const { world, series } = applyEvents(null, emptySeries(), flat)

  it('keeps isolated runs free of connected data', () => {
    const iso = generateRun(meta, catalog, cfg).byMonth.flat()
    expect(iso.some((e) => e.type === 'external.updated')).toBe(false)
    expect(iso.some((e) => e.type === 'metrics.monthly' && 'trade_balance' in (e.payload.metrics as object))).toBe(false)
    expect(iso.some((e) => e.type === 'shock.started' && (e.payload.shock as { type: string }).type === 'global_slump')).toBe(false)
  })

  it('starts with the same party mix in every country and lets people and members switch', () => {
    const first = applyEvents(null, emptySeries(), run.byMonth[0]).world!
    for (const c of ['R', 'D', 'L']) {
      const counts: Record<string, number> = {}
      for (const x of Object.values(first.countries[c].citizens)) counts[x.party_id] = (counts[x.party_id] ?? 0) + 1
      expect(counts[c]).toBe(14)
      expect(counts.I).toBe(4)
      expect(Object.values(first.countries[c].citizens).filter((x) => x.party_id === 'I').every((x) => x.faction === '')).toBe(true)
    }
    const switches = flat.filter((e) => e.type === 'headline' && e.payload.kind === 'party_switch')
    expect(switches.length).toBeGreaterThan(10)
    const parties = new Set(Object.values(world!.countries.R.politicians).map((p) => p.party))
    expect(parties.size).toBeGreaterThan(1)
  })

  it('covers every event type and emits quarterly external state', () => {
    const types = new Set(flat.map((e) => e.type))
    expect(Object.keys(EVENT_PAYLOADS).filter((t) => !types.has(t as never)).sort()).toEqual(['run.error', 'run.paused', 'run.resumed'])
    expect(flat.filter((e) => e.type === 'external.updated').length).toBe(81)
    expect(world!.external?.flows.length).toBe(12)
    expect(Object.keys(world!.external!.relations).sort()).toEqual(['D-L', 'D-R', 'D-W', 'L-R', 'L-W', 'R-W'])
  })

  it('starts every connected metric at its baseline and adds the new shock types', () => {
    for (const id of ['population_millions', 'net_migration_rate', 'exports_gdp', 'imports_gdp', 'trade_balance', 'foreign_relations']) {
      for (const c of ['R', 'D', 'L']) expect(series.series[c][id][0]).toBeCloseTo(meta.metric_baselines[id], 5)
      expect(series.series.R[id].length).toBe(241)
    }
    const types = new Set(world!.shock_schedule.map((s) => s.type))
    for (const t of ['global_slump', 'energy_price_spike', 'foreign_conflict', 'refugee_crisis']) expect(types.has(t as never)).toBe(true)
  })
})
