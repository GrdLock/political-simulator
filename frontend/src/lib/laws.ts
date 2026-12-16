import type { Law, MetaPayload, MetricDef, PolicyLever } from '../types/contracts'

type Domain = PolicyLever['domain']

/** Policy domains that can plausibly move a metric of each engine module. Used to pick related laws. */
export const MODULE_DOMAINS: Record<string, Domain[]> = {
  macro: ['taxes', 'spending', 'business_regulation', 'monetary'],
  labor: ['labor', 'minimum_wage', 'business_regulation', 'safety_net'],
  prices: ['monetary', 'housing_zoning', 'taxes'],
  distribution: ['taxes', 'safety_net', 'minimum_wage', 'housing_zoning'],
  health: ['healthcare', 'safety_net'],
  wellbeing: ['healthcare', 'housing_zoning', 'safety_net', 'education'],
  trust: ['government_structure', 'civil_liberties'],
  crime: ['criminal_justice', 'guns'],
  education: ['education', 'spending'],
  freedom: ['civil_liberties', 'business_regulation', 'government_structure'],
  fiscal: ['taxes', 'spending', 'safety_net', 'healthcare'],
  environment: ['environment_energy'],
}

export function lawDomains(law: Law, meta: Pick<MetaPayload, 'levers'>): Domain[] {
  const byId = new Map(meta.levers.map((l) => [l.id, l.domain]))
  return Array.from(new Set(law.lever_changes.map((c) => byId.get(c.lever_id)).filter((d): d is Domain => !!d)))
}

/** True when the law touches a domain related to the metric. Laws with no lever changes (for example a budget) never match. */
export function lawRelatesToMetric(law: Law, def: MetricDef, meta: Pick<MetaPayload, 'levers'>): boolean {
  const wanted = MODULE_DOMAINS[def.module]
  if (!wanted) return true
  return lawDomains(law, meta).some((d) => wanted.includes(d))
}

/** Ranks laws for "top laws" lists: more instrument changes first, then larger budget impact, then most recent. */
export function rankLaws(laws: Law[]): Law[] {
  return laws.slice().sort((a, b) => b.lever_changes.length - a.lever_changes.length || Math.abs(b.budget_impact_estimate) - Math.abs(a.budget_impact_estimate) || b.enacted_month - a.enacted_month)
}
