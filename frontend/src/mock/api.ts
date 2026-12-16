import { ApiError, type Api } from '../api/types'
import { backend, catalog, docs, meta } from './backend'
import type { AttributionPayload, ParameterGroup, RunConfig } from '../types/contracts'
import { COUNTRY_IDS } from '../lib/countries'
import { makeRng } from './rng'

const delay = <T>(v: T, ms = 60) => new Promise<T>((r) => setTimeout(() => r(v), ms))

const PARAMS: ParameterGroup[] = [
  { module: 'macro', parameters: [
    { id: 'okun_coefficient', value: 0.5, low: 0.3, high: 0.7, unit: 'pp unemployment per pp output gap', source: 'modeling assumption', notes: 'Demo value. The real parameter table comes from the backend.' },
    { id: 'potential_growth', value: 1.8, low: 1.0, high: 2.6, unit: '% per year', source: 'modeling assumption', notes: 'Demo value.' },
  ] },
  { module: 'labor', parameters: [
    { id: 'min_wage_employment_elasticity', value: -0.1, low: -0.3, high: 0, unit: 'elasticity', source: 'modeling assumption', notes: 'Demo value.' },
  ] },
  { module: 'fiscal', parameters: [
    { id: 'tax_elasticity_taxable_income', value: 0.25, low: 0.1, high: 0.6, unit: 'elasticity', source: 'modeling assumption', notes: 'Demo value.' },
  ] },
]

export const mockApi: Api = {
  health: async () => delay({ status: 'ok', llm: backend.llm() }),
  meta: async () => delay(meta),
  catalog: async () => delay(catalog),
  parameters: async () => delay(PARAMS),
  doc: async (name) => delay({ markdown: name === 'constitution' ? docs.constitution : '# Methodology\n\nDemo data. The backend serves the real methodology document.' }),
  state: async () => delay(backend.snapshot()),
  series: async (metrics) => {
    const s = backend.series
    if (!metrics?.length) return delay(s)
    const pick = Object.fromEntries(COUNTRY_IDS.map((c) => [c, Object.fromEntries(metrics.map((m) => [m, s.series[c]?.[m] ?? []]))]))
    return delay({ months: s.months, series: pick })
  },
  attribution: async (lawId) => {
    const law = Object.values(backend.world?.countries ?? {}).flatMap((c) => Object.values(c.laws)).find((l) => l.id === lawId)
    if (!law) throw new ApiError('Law not found', 404)
    const through = backend.cursor
    const months = Array.from({ length: Math.max(1, through - law.enacted_month + 13) }, (_, i) => law.enacted_month - 12 + i).filter((m) => m >= 0)
    const rng = makeRng(lawId.length * 977 + law.enacted_month)
    const metrics = ['gdp_growth', 'unemployment', 'median_income'].map((metric) => {
      const arr = backend.series.series[law.country]?.[metric] ?? []
      const eff = rng.normal(0, 0.1) * (meta.metrics.find((m) => m.id === metric)?.normalization.scale ?? 1)
      const actual = months.map((m) => arr[backend.series.months.indexOf(m)] ?? NaN)
      const without = actual.map((a, i) => a - eff * Math.min(1, Math.max(0, (months[i] - law.effective_month) / 24)))
      return { metric, months, actual, without_law: without, effect_final: eff }
    })
    const out: AttributionPayload = { law_id: lawId, country: law.country, through_month: through, points: metrics }
    return delay(out, 250)
  },
  startRun: async (config: RunConfig) => {
    backend.begin(config, 0, 'running')
    return backend.status()
  },
  pause: async () => backend.pause(),
  resume: async () => backend.resume(),
  save: async () => backend.save(),
  setSpeed: async (m) => backend.setSpeed(m),
  setProfile: async (p) => {
    if (backend.state === 'running') throw new ApiError('The profile can only change while the run is paused or holding.', 409)
    return backend.setProfile(p)
  },
  runs: async () => {
    backend.ensureSeeded()
    return delay([...backend.saved])
  },
  loadRun: async (id) => {
    const h = backend.held(id)
    if (!h) throw new ApiError('Run not found', 404)
    const sum = backend.saved.find((r) => r.run_id === id)
    backend.begin(h.config, sum?.month ?? 0, 'paused', id)
    return backend.snapshot()
  },
  deleteRun: async (id) => {
    backend.saved = backend.saved.filter((r) => r.run_id !== id)
    return { ok: true }
  },
  startExport: async () => { throw new ApiError('Demo data cannot be exported. Start a real run first.', 409) },
  exportStatus: async () => ({ state: 'none', progress: 0, detail: '', filename: '' }),
  runEvents: async (id, after = 0, limit = 5000) => {
    const h = backend.held(id)
    if (!h) throw new ApiError('Run not found', 404)
    const flat = h.run.byMonth.flat().filter((e) => e.id > after)
    const events = flat.slice(0, limit)
    return delay({ events, next_after: flat.length > limit ? events[events.length - 1].id : null }, 30)
  },
}

