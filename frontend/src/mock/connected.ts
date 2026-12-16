import type { BilateralFlow, ExternalState, PolicyCatalogEntry, Shock } from '../types/contracts'
import { COUNTRY_IDS, type CountryId } from '../lib/countries'
import type { Rng } from './rng'

/** Metric ids that only exist in connected runs. The generator derives them from the flow model below, not from its generic metric loop. */
export const CONNECTED_METRICS = ['population_millions', 'net_migration_rate', 'exports_gdp', 'imports_gdp', 'trade_balance', 'foreign_relations'] as const

const NODES = ['R', 'D', 'L', 'W'] as const
type Node = (typeof NODES)[number]
const GDP0 = 1000 // billions of baseline dollars; baseline exports and imports are 12% of this
const POP0 = 100 // millions
const pairId = (a: Node, b: Node) => [a, b].sort().join('-')

/** World-facing shocks added to connected runs. Fractions of the run length, so they scale with `years`. */
export function connectedShocks(rng: Rng, total: number): Shock[] {
  const mk = (id: string, type: Shock['type'], name: string, frac: number, dur: number, sev: number, effects: Shock['effects'], description: string): Shock => ({
    id, type, name, start_month: Math.round(total * frac) + rng.int(-2, 2), duration_months: dur, severity: sev, effects, target_role: null, description,
  })
  return [
    mk('shock-w1', 'global_slump', 'Global slump', 0.1, 12, 0.6, { demand: -1.5 }, 'Demand outside the three countries falls, which lowers exports to the outside world.'),
    mk('shock-w2', 'energy_price_spike', 'Energy price spike', 0.34, 8, 0.6, { inflation: 1.2 }, 'World energy prices rise for all three countries.'),
    mk('shock-w3', 'foreign_conflict', 'Foreign conflict', 0.6, 10, 0.5, { demand: -0.8 }, 'A conflict outside the three countries strains relations and disrupts trade routes.'),
    mk('shock-w4', 'refugee_crisis', 'Large displacement of people', 0.82, 9, 0.6, { demand: -0.3 }, 'Many people leave an affected region and some seek to move to the three countries.'),
  ].filter((s) => s.start_month > 3 && s.start_month + s.duration_months < total + 12)
}

export interface ConnectedModel {
  /** One sample per quarter, plus month 0. Index is the month. */
  external: Map<number, ExternalState>
  /** Monthly values for the connected metrics, per country. Month 0 equals the baseline. */
  metrics: Record<CountryId, Record<(typeof CONNECTED_METRICS)[number], number[]>>
}

const level = (s: Shock, t: number) => {
  const into = t - s.start_month
  if (into < 0) return 0
  return into <= s.duration_months ? Math.min(1, into / 3) : Math.exp(-(into - s.duration_months) / 8)
}

/** A small deterministic stand-in for the connected engine: slow-moving flows, relations and world gaps that respond to world shocks. */
export function buildConnectedModel(root: Rng, total: number, shocks: Shock[]): ConnectedModel {
  const r = root.fork('connected')
  const world = shocks.filter((s) => ['global_slump', 'energy_price_spike', 'foreign_conflict', 'refugee_crisis'].includes(s.type))
  const sum = (type: Shock['type'], t: number) => world.filter((s) => s.type === type).reduce((a, s) => a + level(s, t) * s.severity, 0)

  // Slow country-specific drifts so the three lines are not identical.
  const open: Record<CountryId, number> = { R: 0, D: 0, L: 0 }
  const mobility: Record<CountryId, number> = { R: 0, D: 0, L: 0 }
  const rel: Record<string, number> = {}
  for (let i = 0; i < NODES.length; i++) for (let j = i + 1; j < NODES.length; j++) rel[pairId(NODES[i], NODES[j])] = 0.2
  let dGap = 0
  let pGap = 0
  const pop: Record<CountryId, number> = { R: POP0, D: POP0, L: POP0 }

  const external = new Map<number, ExternalState>()
  const metrics = Object.fromEntries(COUNTRY_IDS.map((c) => [c, Object.fromEntries(CONNECTED_METRICS.map((m) => [m, [] as number[]]))])) as ConnectedModel['metrics']

  for (let t = 0; t <= total; t++) {
    if (t > 0) {
      dGap = 0.93 * dGap + r.normal(0, 0.35)
      pGap = 0.93 * pGap + r.normal(0, 0.7)
      for (const c of COUNTRY_IDS) {
        open[c] = 0.97 * open[c] + r.normal(0, 0.012)
        mobility[c] = 0.96 * mobility[c] + r.normal(0, 0.07)
      }
      for (const k of Object.keys(rel)) {
        const w = k.includes('W') ? sum('foreign_conflict', t) * 0.35 : 0
        rel[k] += 0.06 * (0.2 - w - rel[k]) + r.normal(0, 0.012)
        rel[k] = Math.max(-1, Math.min(1, rel[k]))
      }
    }
    const demand = dGap - 2.2 * sum('global_slump', t)
    const price = pGap + 24 * sum('energy_price_spike', t) + 6 * sum('foreign_conflict', t)
    const gdp = GDP0 * (1 + 0.02 * (t / 12))

    const flows: BilateralFlow[] = []
    const exportsOf: Record<CountryId, number> = { R: 0, D: 0, L: 0 }
    const importsOf: Record<CountryId, number> = { R: 0, D: 0, L: 0 }
    const migIn: Record<CountryId, number> = { R: 0, D: 0, L: 0 }
    const migOut: Record<CountryId, number> = { R: 0, D: 0, L: 0 }
    const growth = gdp / GDP0
    for (const s of NODES) {
      for (const d of NODES) {
        if (s === d || (s === 'W' && d === 'W')) continue
        const toW = d === 'W'
        const fromW = s === 'W'
        const base = toW || fromW ? 70 : 25 // exports per year, billions
        const sc = s as CountryId
        const dc = d as CountryId
        const relDev = rel[pairId(s, d)] - 0.2
        let ex = base * growth * (1 + 0.5 * relDev)
        if (toW) ex *= 1 + 0.014 * demand + 0.8 * open[sc]
        else if (fromW) ex *= 1 + 0.004 * price + 0.5 * open[dc]
        else ex *= 1 + 0.6 * (open[sc] + open[dc]) / 2
        let mig = toW || fromW ? 25 : 15 // thousands of people per year
        mig *= 1 + 0.5 * relDev
        if (fromW) mig *= 1 + 1.6 * sum('refugee_crisis', t) + 1.3 * mobility[dc]
        else if (toW) mig *= 1 - 0.25 * mobility[sc] + 0.02 * sum('global_slump', t)
        else mig *= 1 + 0.5 * (mobility[dc] - mobility[sc])
        const f: BilateralFlow = { source: s, target: d, exports: Number(ex.toFixed(2)), migrants: Number(Math.max(0, mig).toFixed(2)) }
        flows.push(f)
        if (s !== 'W') { exportsOf[sc] += f.exports; migOut[sc] += f.migrants }
        if (d !== 'W') { importsOf[dc] += f.exports; migIn[dc] += f.migrants }
      }
    }
    // Baseline is exactly balanced, so month 0 is the baseline in every metric.
    for (const c of COUNTRY_IDS) {
      const net = t === 0 ? 0 : migIn[c] - migOut[c]
      if (t > 0) pop[c] += (pop[c] * 0.003) / 12 + net / 1000 / 12
      const ex = t === 0 ? 12 : (exportsOf[c] / gdp) * 100
      const im = t === 0 ? 12 : (importsOf[c] / gdp) * 100
      const others = NODES.filter((n) => n !== c)
      const fr = (others.reduce((a, n) => a + rel[pairId(c, n)], 0) / others.length) * 100
      const m = metrics[c]
      m.population_millions.push(Number(pop[c].toFixed(3)))
      m.net_migration_rate.push(Number((net / pop[c]).toFixed(3)))
      m.exports_gdp.push(Number(ex.toFixed(3)))
      m.imports_gdp.push(Number(im.toFixed(3)))
      m.trade_balance.push(Number((ex - im).toFixed(3)))
      m.foreign_relations.push(Number((t === 0 ? 20 : fr).toFixed(2)))
    }
    if (t % 3 === 0) {
      external.set(t, {
        month: t, world_demand_gap: Number(demand.toFixed(3)), world_price_gap: Number(price.toFixed(3)),
        relations: Object.fromEntries(Object.entries(rel).map(([k, v]) => [k, Number(v.toFixed(3))])), flows, latent: {},
      })
    }
  }
  return { external, metrics }
}

const entry = (id: string, name: string, domain: PolicyCatalogEntry['domain'], description: string, changes: [string, 'set' | 'add', boolean | number | string, number][], support: [number, number, number], tags: string[] = []): PolicyCatalogEntry => ({
  id, name, description, domain,
  lever_changes: changes.map(([lever_id, op, value, phase_in_years]) => ({ lever_id, op, value, phase_in_years })) as PolicyCatalogEntry['lever_changes'],
  party_support: { R: support[0], D: support[1], L: support[2] }, faction_support: {},
  support_sources: [{ title: 'Demo data', url: '', note: 'Illustrative entry for the demo generator.' }], expected_effects: [], constitutional_tags: tags,
})

/** Demo catalog entries for the three connected-only domains, used only when the demo run is connected. */
export const CONNECTED_CATALOG: PolicyCatalogEntry[] = [
  entry('demo_tariff_up', 'Raise the average tariff', 'trade', 'Raises the average tariff on imported goods.', [['trade_tariff', 'add', 6, 1]], [0.52, 0.48, 0.3]),
  entry('demo_tariff_down', 'Lower the average tariff', 'trade', 'Lowers the average tariff on imported goods.', [['trade_tariff', 'add', -2, 1]], [0.5, 0.52, 0.62]),
  entry('demo_trade_agreements', 'Deepen trade agreements', 'trade', 'Aligns standards and lowers non-tariff barriers with partners.', [['trade_agreements', 'add', 15, 2]], [0.5, 0.55, 0.6]),
  entry('demo_domestic_rules', 'Domestic purchasing rules', 'trade', 'Requires local content in public purchasing.', [['trade_domestic_preference', 'add', 15, 1]], [0.5, 0.5, 0.3]),
  entry('demo_admissions_up', 'Raise legal immigration level', 'immigration', 'Raises permanent admissions as a share of population.', [['imm_admissions', 'add', 0.2, 1]], [0.45, 0.55, 0.55]),
  entry('demo_admissions_down', 'Lower legal immigration level', 'immigration', 'Lowers permanent admissions as a share of population.', [['imm_admissions', 'add', -0.1, 1]], [0.55, 0.45, 0.4]),
  entry('demo_skill_selection', 'Skill-based selection', 'immigration', 'Gives more admissions to applicants selected by education, occupation or job offer.', [['imm_skill_priority', 'add', 20, 1]], [0.55, 0.5, 0.55]),
  entry('demo_border_enforcement', 'Border enforcement funding', 'immigration', 'Adds resources for border and interior enforcement.', [['imm_border_enforcement', 'add', 15, 1]], [0.55, 0.45, 0.4], ['due_process']),
  entry('demo_status_path', 'Path to legal status', 'immigration', 'Creates a route to legal status and work rights for long-term residents.', [['imm_legal_status_path', 'add', 20, 2]], [0.45, 0.55, 0.5]),
  entry('demo_foreign_aid', 'Foreign aid increase', 'foreign_policy', 'Raises development and humanitarian assistance abroad.', [['fp_foreign_aid', 'add', 0.2, 2]], [0.45, 0.55, 0.35]),
  entry('demo_engagement', 'Diplomatic engagement', 'foreign_policy', 'Deepens alliances and participation in international institutions.', [['fp_engagement', 'add', 15, 2]], [0.5, 0.55, 0.4]),
]
