import type { BilateralFlow, ExternalState, MetaPayload, PolicyLever, Shock } from '../types/contracts'
import { COUNTRY_IDS, type CountryId } from './countries'
import { titleCase } from './format'

export type NodeId = CountryId | 'W'
export const NODE_IDS: readonly NodeId[] = ['R', 'D', 'L', 'W'] as const
export const NODE_NAMES: Record<NodeId, string> = { R: 'Country R', D: 'Country D', L: 'Country L', W: 'Outside world' }
export const NODE_SHORT: Record<NodeId, string> = { R: 'R', D: 'D', L: 'L', W: 'Outside' }

export const CONNECTED_DOMAINS: readonly PolicyLever['domain'][] = ['trade', 'immigration', 'foreign_policy']

const DOMAIN_LABELS: Partial<Record<PolicyLever['domain'], string>> = {
  trade: 'Trade',
  immigration: 'Immigration',
  foreign_policy: 'Foreign policy',
}
export const domainLabel = (d: string) => DOMAIN_LABELS[d as PolicyLever['domain']] ?? titleCase(d)

export const SHOCK_TYPE_LABEL: Record<Shock['type'], string> = {
  recession: 'Recession',
  pandemic: 'Pandemic',
  natural_disaster: 'Natural disaster',
  financial_panic: 'Financial panic',
  tech_boom: 'Technology boom',
  scandal: 'Scandal',
  global_slump: 'Global slump',
  energy_price_spike: 'Energy price spike',
  foreign_conflict: 'Foreign conflict',
  refugee_crisis: 'Large displacement of people',
  war: 'War',
  terrorism: 'Terrorist attack',
  cyberattack: 'Cyberattack',
  civil_unrest: 'Civil unrest',
}
export const shockLabel = (s: Pick<Shock, 'type' | 'name'>) => s.name || SHOCK_TYPE_LABEL[s.type] || titleCase(s.type)

/** Shocks that act through the outside world. They only occur in connected runs. */
export const WORLD_SHOCK_TYPES: readonly Shock['type'][] = ['global_slump', 'energy_price_spike', 'foreign_conflict', 'refugee_crisis']

/** Pair key as the backend writes it: ids sorted alphabetically and joined with a dash, for example `D-R` or `L-W`. */
export const pairKey = (a: NodeId, b: NodeId) => [a, b].sort().join('-')

export function relationOf(ext: Pick<ExternalState, 'relations'> | undefined, a: NodeId, b: NodeId): number | undefined {
  const v = ext?.relations[pairKey(a, b)]
  return typeof v === 'number' && Number.isFinite(v) ? v : undefined
}

export function flowBetween(flows: BilateralFlow[] | undefined, source: NodeId, target: NodeId): BilateralFlow | undefined {
  return flows?.find((f) => f.source === source && f.target === target)
}

/** Net migration (thousands per year) into `c`: arrivals from every other node minus departures to every other node. */
export function netMigration(flows: BilateralFlow[], c: CountryId): number {
  let n = 0
  for (const f of flows) {
    if (f.target === c && f.source !== c) n += f.migrants
    if (f.source === c && f.target !== c) n -= f.migrants
  }
  return n
}

/** Exports and imports (billions of baseline dollars per year) of `c`, with the outside world included as a partner. */
export function tradeOf(flows: BilateralFlow[], c: CountryId): { exports: number; imports: number; balance: number } {
  let ex = 0
  let im = 0
  for (const f of flows) {
    if (f.source === c && f.target !== c) ex += f.exports
    if (f.target === c && f.source !== c) im += f.exports
  }
  return { exports: ex, imports: im, balance: ex - im }
}

export const isConnectedOnly = (x: { connected_only?: boolean }) => !!x.connected_only

/** Meta with the connected-only metrics and levers removed. Memoize at the call site. */
export function visibleMeta(meta: MetaPayload, connected: boolean): MetaPayload {
  if (connected) return meta
  return { ...meta, metrics: meta.metrics.filter((m) => !m.connected_only), levers: meta.levers.filter((l) => !l.connected_only) }
}

export const COUNTRY_PAIRS: readonly [CountryId, CountryId][] = COUNTRY_IDS.flatMap((a, i) => COUNTRY_IDS.slice(i + 1).map((b) => [a, b] as [CountryId, CountryId]))
