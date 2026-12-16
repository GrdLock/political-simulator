import type {
  Amendment,
  Bill,
  Citizen,
  CitizenPost,
  CompiledBill,
  Committee,
  CourtCase,
  DebateExcerpt,
  ElectionResult,
  ExecutiveOrder,
  Faction,
  Institutions,
  Justice,
  JusticeOpinion,
  Law,
  LeverChange,
  MetaPayload,
  PolicyCatalogEntry,
  Politician,
  PollResult,
  Precedent,
  RunConfig,
  ScoreSnapshot,
  Shock,
  SimEvent,
  Vote,
  FactionTally,
} from '../types/contracts'
import { COUNTRY_IDS, type CountryId } from '../lib/countries'
import { categoryScores, overallScore } from '../lib/score'
import { calendarOf } from '../lib/time'
import { makeRng, type Rng } from './rng'
import { CONNECTED_CATALOG, CONNECTED_METRICS, buildConnectedModel, connectedShocks } from './connected'
import {
  CASE_QUESTIONS, DEBATE, DISTRICT_WORDS, FIRST, HEADLINE, HOLDINGS, JOBS, LAST, PHILOSOPHIES, POST_TEMPLATES, RATIONALES, REGIONS, TOPICS,
} from './text'

type Stage = Bill['stage']
type Chamber = 'house' | 'senate'
const AXES = ['market', 'austerity', 'tradition', 'authority', 'green'] as const

export interface GeneratedRun {
  /** Events grouped by simulated month; index 0 holds run.started and the baseline. Ids are strictly increasing. */
  byMonth: SimEvent[][]
  totalMonths: number
  config: RunConfig
}

interface RawEvent {
  month: number
  type: SimEvent['type']
  country: CountryId | null
  payload: Record<string, unknown>
}

const COMMITTEE_FOR: Record<string, string> = {
  taxes: 'ways_means', spending: 'appropriations', healthcare: 'health', minimum_wage: 'commerce_labor', labor: 'commerce_labor',
  business_regulation: 'commerce_labor', environment_energy: 'energy_environment', housing_zoning: 'commerce_labor', education: 'education',
  safety_net: 'health', criminal_justice: 'judiciary', guns: 'judiciary', monetary: 'ways_means', civil_liberties: 'judiciary',
  government_structure: 'rules', trade: 'commerce_labor', immigration: 'judiciary', foreign_policy: 'rules',
}
const COMMITTEE_NAMES: Record<string, [string, Chamber]> = {
  ways_means: ['Ways and Means', 'house'], appropriations: ['Appropriations', 'house'], health: ['Health', 'senate'], judiciary: ['Judiciary', 'senate'],
  commerce_labor: ['Commerce and Labor', 'house'], energy_environment: ['Energy and Environment', 'senate'], education: ['Education', 'house'], rules: ['Rules', 'house'],
}
const EFFECT_POOL: Record<string, string[]> = {
  taxes: ['gdp_per_capita', 'median_income', 'deficit', 'debt_to_gdp', 'business_formation', 'poverty_rate'],
  spending: ['gdp_growth', 'deficit', 'debt_to_gdp', 'mobility', 'job_growth'],
  healthcare: ['coverage_rate', 'health_cost_per_capita', 'life_expectancy', 'health_outcomes'],
  minimum_wage: ['median_income', 'unemployment', 'poverty_rate', 'job_growth'],
  labor: ['unemployment', 'job_growth', 'median_income', 'business_formation'],
  business_regulation: ['business_formation', 'economic_freedom', 'gdp_growth', 'environmental_quality'],
  environment_energy: ['emissions', 'environmental_quality', 'gdp_per_capita'],
  housing_zoning: ['poverty_rate', 'life_satisfaction', 'median_income'],
  education: ['education_attainment', 'mobility', 'trust_in_government'],
  safety_net: ['poverty_rate', 'gini', 'life_satisfaction'],
  criminal_justice: ['violent_crime', 'incarceration_rate', 'recidivism', 'property_crime'],
  guns: ['violent_crime', 'civil_liberties'],
  monetary: ['inflation_deviation', 'gdp_growth', 'unemployment'],
  civil_liberties: ['civil_liberties', 'trust_in_government'],
  government_structure: ['trust_in_government', 'approval', 'economic_freedom'],
  trade: ['exports_gdp', 'imports_gdp', 'trade_balance', 'gdp_growth'],
  immigration: ['population_millions', 'net_migration_rate', 'median_income', 'unemployment'],
  foreign_policy: ['foreign_relations', 'trade_balance', 'approval'],
}
const SHOCK_WEIGHTS: Record<string, Record<string, number>> = {
  recession: { economy: 1, wellbeing: 0.5, opportunity: 0.5, safety: 0.1 },
  pandemic: { health: 1, wellbeing: 0.6, economy: 0.6 },
  natural_disaster: { economy: 0.4, sustainability: 0.5, wellbeing: 0.3 },
  financial_panic: { economy: 0.9, sustainability: 0.4 },
  tech_boom: { economy: 0.8, opportunity: 0.2 },
  scandal: { wellbeing: 0.5 },
  global_slump: { economy: 0.6, opportunity: 0.2 },
  energy_price_spike: { economy: 0.4, sustainability: 0.2 },
  foreign_conflict: { economy: 0.3, safety: 0.3, wellbeing: 0.2 },
  refugee_crisis: { wellbeing: 0.1 },
  war: { economy: 0.6, wellbeing: 0.4, health: 0.2, sustainability: 0.4 },
  terrorism: { economy: 0.3, safety: 0.2 },
  cyberattack: { economy: 0.3, wellbeing: 0.1 },
  civil_unrest: { safety: 0.6, wellbeing: 0.5, economy: 0.2 },
}

const pad = (n: number) => String(n).padStart(2, '0')
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v))
const round = (v: number, d = 2) => Number(v.toFixed(d))

function simDate(month: number, startYear: number) {
  const c = calendarOf(month, startYear)
  return `${c.year}-${pad(c.moy)}-01`
}

function shockSchedule(rng: Rng, total: number): Shock[] {
  const mk = (id: string, type: Shock['type'], name: string, frac: number, dur: number, sev: number, effects: Shock['effects'], description: string, target: string | null = null): Shock => ({
    id, type, name, start_month: Math.round(total * frac) + rng.int(-4, 4), duration_months: dur, severity: sev, effects, target_role: target, description,
  })
  return [
    mk('shock-1', 'recession', 'Economic downturn', 0.24, 18, 0.7, { demand: -2.5, unemployment: 2, trust: -4 }, 'A broad fall in demand lifts unemployment in all three countries.'),
    mk('shock-2', 'natural_disaster', 'Major flood season', 0.42, 4, 0.5, { capital_destruction: 1.5, emergency_spending: 0.6, environment: -6 }, 'Flooding damages infrastructure across several regions.'),
    mk('shock-3', 'pandemic', 'Respiratory illness wave', 0.55, 14, 0.8, { mortality: 1.2, health_cost: 8, demand: -1.5, trust: -3 }, 'A fast-spreading illness raises mortality and strains health systems.'),
    mk('shock-4', 'scandal', 'Procurement scandal', 0.68, 3, 0.4, { trust: -8 }, 'A procurement scandal reduces trust in the executive branch.', 'president'),
    mk('shock-5', 'tech_boom', 'Productivity surge', 0.78, 24, 0.6, { tfp: 6, demand: 1 }, 'A wave of new technology lifts productivity.'),
    mk('shock-6', 'financial_panic', 'Credit market panic', 0.9, 6, 0.55, { credit: 0.8, demand: -1.2 }, 'Credit conditions tighten sharply.'),
  ].filter((s) => s.start_month > 6 && s.start_month + s.duration_months < total + 12)
}

export function generateRun(meta: MetaPayload, catalog: PolicyCatalogEntry[], config: RunConfig): GeneratedRun {
  const total = Math.max(12, Math.round(config.years * 12))
  const root = makeRng(config.seed * 7919 + 13)
  const raw: RawEvent[] = []
  const emit = (month: number, type: SimEvent['type'], country: CountryId | null, payload: Record<string, unknown>) => {
    if (month <= total) raw.push({ month: Math.max(0, month), type, country, payload })
  }
  const startYear = config.start_year
  const connected = config.world_mode === 'connected'
  /** Other parties exist: connected worlds and Open Mode. Isolated runs with Open Mode off keep one party per country. */
  const mixed = connected || config.open_mode
  const metrics = meta.metrics.filter((m) => connected || !m.connected_only)
  const catalogAll = connected ? [...catalog, ...CONNECTED_CATALOG] : catalog
  const metricById = new Map(metrics.map((m) => [m.id, m]))
  const cfgSim = { houseSize: Math.min(config.house_size, 61), senateSize: Math.min(config.senate_size, 21), citizens: 24, contested: 0.12 }
  const baseShocks = shockSchedule(root.fork('shocks'), total)
  const shocks = connected ? [...baseShocks, ...connectedShocks(root.fork('world-shocks'), total)].sort((a, b) => a.start_month - b.start_month) : baseShocks
  const model = connected ? buildConnectedModel(root, total, shocks) : null
  const balanced = meta.presets.find((p) => p.id === 'balanced')?.weights ?? {}

  emit(0, 'run.started', null, { config })

  // Shared shock events (identical for all countries)
  for (const s of shocks) {
    emit(s.start_month, 'shock.started', null, { shock: s })
    emit(s.start_month + s.duration_months, 'shock.ended', null, { shock: s })
    emit(s.start_month, 'headline', null, { text: HEADLINE.shock(s.name), kind: 'shock', ref_id: s.id })
    emit(s.start_month + s.duration_months, 'headline', null, { text: HEADLINE.shockEnd(s.name), kind: 'shock', ref_id: s.id })
  }

  if (model) for (const [m, external] of model.external) emit(m, 'external.updated', null, { external })

  // Shared world noise per metric (independent of country, so it is identical for all three)
  const worldNoise = new Map<string, number[]>()
  for (const m of metrics) {
    const r = root.fork(`world:${m.id}`)
    const arr = [0]
    for (let t = 1; t <= total; t++) arr.push(0.92 * arr[t - 1] + r.normal(0, 0.06 * m.normalization.scale))
    worldNoise.set(m.id, arr)
  }
  const sharedSlope = new Map(metrics.map((m) => [m.id, (m.higher_is_better ? 1 : -1) * 0.3 + root.fork(`slope:${m.id}`).normal(0, 0.3)]))

  for (const cid of COUNTRY_IDS) {
    const rng = root.fork(`country:${cid}`)
    const countryName = meta.countries.find((c) => c.id === cid)?.name ?? `Country ${cid}`
    const factions: Faction[] = meta.factions.filter((f) => f.party === cid)
    /** Isolated: only the home party's factions exist. Connected: every party's factions can hold seats and win office. */
    const poolFactions: Faction[] = mixed ? meta.factions : factions
    const partyName = (p: string) => meta.countries.find((c) => c.id === p)?.party_name ?? p
    const nm = () => `${rng.pick(FIRST)} ${rng.pick(LAST)}`

    // ---------------- politicians ----------------
    const makePol = (id: string, role: Politician['role'], faction: Faction, month: number): Politician => {
      const lean = { R: round(rng.next() * 0.4 + 0.2, 2), D: 0, L: 0, I: 0 }
      lean.D = round(rng.next() * 0.3 + 0.15, 2)
      lean.L = round(rng.next() * 0.1 + 0.05, 2)
      lean.I = round(Math.max(0.05, 1 - lean.R - lean.D - lean.L), 2)
      return {
        id, country: cid, name: nm(), role, party: faction.party as Politician['party'], faction: faction.id,
        district_profile: {
          name: `${rng.pick(DISTRICT_WORDS)} ${rng.pick(['North', 'South', 'East', 'West', 'Central'])}`,
          region: rng.int(0, 7), urban_share: round(rng.next(), 2), median_income: rng.int(38, 78) * 1000, senior_share: round(0.1 + rng.next() * 0.15, 2), lean,
        },
        ideology_vector: Object.fromEntries(AXES.map((a) => [a, round(clamp((faction.ideology[a] ?? 0) + rng.normal(0, 0.12), -1, 1), 2)])),
        ambition: round(rng.next(), 2), approval: round(rng.int(38, 66), 0), age: rng.int(38, 71),
        bio: `Former ${rng.pick(JOBS)} from the ${rng.pick(REGIONS)}. Elected in ${startYear + Math.floor(month / 12) - rng.int(0, 6)}.`,
        interests: rng.shuffle(TOPICS).slice(0, 2), memory_summary: '',
        senate_class: role === 'senator' ? rng.int(1, 3) : null, term_ends_month: month + (role === 'senator' ? 72 : 24), terms_served: rng.int(0, 3),
        votes_cast: 0, loyalty: round(0.6 + rng.next() * 0.35, 2),
      }
    }
    const pickFaction = () => rng.weighted(poolFactions, (f) => f.initial_share * (f.party === cid ? 5 : 1))
    const house: Politician[] = Array.from({ length: cfgSim.houseSize }, (_, i) => makePol(`${cid}-h${i + 1}`, 'representative', pickFaction(), 0))
    const senate: Politician[] = Array.from({ length: cfgSim.senateSize }, (_, i) => makePol(`${cid}-s${i + 1}`, 'senator', pickFaction(), 0))
    let polSeq = 1
    // Presidency timeline: 4-year terms, at most two terms each
    type Term = { pol: Politician; start: number; end: number }
    const terms: Term[] = []
    const newPresident = (start: number, incumbent?: Politician) => {
      const pol = incumbent ?? { ...makePol(`${cid}-p${polSeq++}`, 'president', pickFaction(), start), terms_served: 0 }
      pol.role = 'president'
      terms.push({ pol, start, end: start + 48 - 1 })
    }
    newPresident(1)
    const vp = { ...makePol(`${cid}-vp1`, 'vice_president', pickFaction(), 0) }
    const presidentAt = (m: number) => (terms.find((t) => m >= t.start && m <= t.end) ?? terms[terms.length - 1]).pol

    // ---------------- institutions ----------------
    const committees: Record<string, Committee> = {}
    for (const id of Object.keys(COMMITTEE_NAMES)) {
      const [name, chamber] = COMMITTEE_NAMES[id]
      const pool = chamber === 'house' ? house : senate
      const members = rng.shuffle(pool).slice(0, Math.min(11, pool.length))
      committees[id] = { id, name, chamber, chair_id: members[0]?.id ?? null, member_ids: members.map((p) => p.id) }
    }
    const roster = () => [...house, ...senate]
    const factionBalance = () => {
      const bal: Record<string, number> = Object.fromEntries(poolFactions.map((f) => [f.id, 0]))
      for (const p of roster()) bal[p.faction] = (bal[p.faction] ?? 0) + 1
      return bal
    }
    let budgetYear = 0
    const institutions = (month: number): Institutions => ({
      president_id: presidentAt(month).id, vice_president_id: vp.id,
      leadership: { speaker: house[0].id, house_majority_leader: house[1].id, senate_majority_leader: senate[0].id, senate_whip: senate[1].id },
      committees, congress_number: 119 + Math.floor((Math.max(month, 1) - 1) / 24), shutdown_active: false, budget_year_passed: budgetYear,
    })
    const polMap = (list: Politician[]) => Object.fromEntries(list.map((p) => [p.id, p]))
    emit(0, 'politicians.updated', cid, { politicians: polMap([...roster(), vp, ...terms.map((t) => t.pol)]) })
    emit(0, 'institutions.updated', cid, { institutions: institutions(1), factions_balance: factionBalance() })

    // ---------------- court ----------------
    const makeJustice = (seat: number, month: number, appointer: Politician): Justice => ({
      id: `${cid}-j${seat}-${Math.abs(month)}`, country: cid, name: nm(), seat, appointed_by: appointer.id, appointed_by_name: appointer.name,
      confirmation_vote: [rng.int(52, 71), rng.int(20, 45)], confirmed_month: month, judicial_philosophy: rng.pick(PHILOSOPHIES),
      ideology_vector: Object.fromEntries(AXES.map((a) => [a, round(rng.normal(0, 0.45), 2)])), age: rng.int(48, 68),
      bio: `Previously served on an appellate court for ${rng.int(6, 18)} years.`, opinion_ids: [], active: true,
    })
    type Seat = { justice: Justice; from: number; to: number }
    const seats: Seat[] = []
    for (let s = 1; s <= 9; s++) seats.push({ justice: makeJustice(s, -rng.int(6, 120), presidentAt(1)), from: -999, to: 9999 })
    const justicesAt = (m: number) => seats.filter((s) => m >= s.from && m <= s.to).map((s) => s.justice)
    for (const s of seats) emit(0, 'justice.confirmed', cid, { justice: s.justice })
    // two vacancies per run; one first nominee is rejected
    for (const [i, frac] of [[0, 0.33], [1, 0.72]] as const) {
      const vm = Math.round(total * frac) + rng.int(-6, 6)
      const seat = seats[rng.int(0, 8)]
      if (seat.to < 9999 || vm >= total - 8) continue
      seat.to = vm + 3
      const old = { ...seat.justice, active: false }
      emit(vm, 'justice.vacated', cid, { justice: old, reason: i === 0 ? 'Retirement' : 'Resignation' })
      emit(vm, 'headline', cid, { text: `${countryName}: Justice ${old.name} leaves the Court`, kind: 'court' })
      const appointer = presidentAt(vm)
      if (i === 1) {
        const rejected = { ...makeJustice(seat.justice.seat, vm + 1, appointer), active: false, confirmation_vote: [41, 55] as [number, number] }
        emit(vm + 1, 'justice.nominated', cid, { justice: rejected })
        emit(vm + 2, 'justice.rejected', cid, { justice: rejected })
      }
      const nominee = makeJustice(seat.justice.seat, vm + 3, appointer)
      emit(vm + 2, 'justice.nominated', cid, { justice: { ...nominee, active: false } })
      emit(vm + 3, 'justice.confirmed', cid, { justice: nominee })
      emit(vm + 3, 'headline', cid, { text: HEADLINE.justice(countryName, nominee.name), kind: 'court' })
      seats.push({ justice: nominee, from: vm + 3, to: 9999 })
    }

    // ---------------- policy state ----------------
    const leverState: Record<string, boolean | number | string> = Object.fromEntries(meta.levers.filter((l) => connected || !l.connected_only).map((l) => [l.id, l.baseline_value]))
    emit(0, 'levers.changed', cid, { levers: { ...leverState } })
    const leverById = new Map(meta.levers.map((l) => [l.id, l]))
    const precedents: Precedent[] = []
    const laws: Law[] = []
    const pushes: { metric: string; amount: number; from: number; ramp: number; until: number }[] = []
    const used = new Map<string, { m: number; enacted: boolean }>()
    const supportFor = (e: PolicyCatalogEntry, faction: string) => e.faction_support[faction] ?? e.party_support[cid]
    let billSeq = 0
    const billSpans: { bill: Bill; entry: PolicyCatalogEntry }[] = []
    let voteSeq = 0
    let lawSeq = 0
    let caseSeq = 0

    function castVote(entry: PolicyCatalogEntry, chamber: Chamber, stage: Vote['stage'], month: number, members: Politician[], billId: string | null, subject: string, rule: 'majority' | 'twothirds', bias = 0): Vote {
      const member_votes: Vote['member_votes'] = {}
      const rationales: Vote['rationales'] = {}
      const contested: string[] = []
      const tally: Record<string, FactionTally> = {}
      let yeas = 0
      let nays = 0
      for (const p of members) {
        const base = clamp(supportFor(entry, p.faction) + bias + rng.normal(0, 0.1), 0.02, 0.98)
        const r = rng.next()
        const v: 'yea' | 'nay' | 'abstain' = r < 0.025 ? 'abstain' : r < 0.025 + (1 - 0.025) * base ? 'yea' : 'nay'
        member_votes[p.id] = v
        if (Math.abs(base - 0.5) < cfgSim.contested) contested.push(p.id)
        const t = (tally[p.faction] ??= { faction: p.faction, yea: 0, nay: 0, abstain: 0 })
        if (v === 'yea') { t.yea++; yeas++ } else if (v === 'nay') { t.nay++; nays++ } else t.abstain++
      }
      for (const id of contested.slice(0, 4)) rationales[id] = rng.pick(RATIONALES)
      const threshold = rule === 'majority' ? Math.floor(members.length / 2) + 1 : Math.ceil((members.length * 2) / 3)
      const vote: Vote = {
        id: `${cid}-v${++voteSeq}`, country: cid, chamber, stage, bill_id: billId, subject, month, member_votes, rationales,
        contested_member_ids: contested, tally: Object.values(tally), yeas, nays, threshold, result: yeas >= threshold ? 'passed' : 'failed',
      }
      emit(month, 'vote.held', cid, { vote })
      return vote
    }

    function enact(entry: PolicyCatalogEntry, bill: Bill | null, month: number, source: Law['source'], title: string, summary: string, text: string): Law {
      const lever_changes: LeverChange[] = entry.lever_changes.map((lc) => {
        const from = leverState[lc.lever_id]
        const def = leverById.get(lc.lever_id)
        let to: boolean | number | string = lc.value
        if (lc.op === 'add' && typeof from === 'number' && typeof lc.value === 'number') {
          to = round(clamp(from + lc.value, def?.min ?? -Infinity, def?.max ?? Infinity), 2)
        }
        leverState[lc.lever_id] = to
        return { lever_id: lc.lever_id, from_value: from, to_value: to, phase_in_years: lc.phase_in_years, struck_month: null }
      })
      const law: Law = {
        id: `${cid}-law${++lawSeq}`, country: cid, bill_id: bill?.id ?? null, source, title, summary, text, enacted_month: month, effective_month: month + 3,
        ended_month: null, lever_changes, budget_impact_estimate: bill?.compiled?.budget_impact_estimate ?? 0.1,
        constitutional_tags: entry.constitutional_tags, status: 'active', court_history: [],
      }
      laws.push(law)
      emit(month, 'law.updated', cid, { law, change: 'enacted' })
      emit(month, 'headline', cid, { text: source === 'bill' ? HEADLINE.law(countryName, title) : `${countryName}: President signs executive order on ${entry.name.toLowerCase()}`, kind: 'law', ref_id: law.id })
      emit(law.effective_month, 'levers.changed', cid, { levers: Object.fromEntries(lever_changes.map((c) => [c.lever_id, c.to_value])) })
      // modeled effects on metrics: neutral random signs, ramped in
      const pool = EFFECT_POOL[entry.domain] ?? ['approval']
      for (const mid of rng.shuffle(pool).slice(0, rng.int(2, 3))) {
        const def = metricById.get(mid)
        if (!def) continue
        const phase = Math.max(...entry.lever_changes.map((l) => l.phase_in_years), 0.5)
        pushes.push({ metric: mid, amount: rng.normal(0, 0.14) * def.normalization.scale, from: law.effective_month, ramp: Math.round(phase * 12 + 6), until: 9999 })
      }
      if (entry.id !== 'budget') maybeChallenge(law, entry, month)
      return law
    }

    function maybeChallenge(law: Law, entry: PolicyCatalogEntry, month: number) {
      const p = entry.constitutional_tags.length ? 0.45 : 0.16
      if (!rng.chance(p)) return
      const filed = month + rng.int(1, 5)
      if (filed >= total) return
      const caseId = `${cid}-case${++caseSeq}`
      const base: CourtCase = {
        id: caseId, country: cid, name: `${rng.pick(LAST)} v. ${countryName}`, law_id: law.id, question: rng.pick(CASE_QUESTIONS),
        constitutional_tags: law.constitutional_tags, filed_month: filed, decided_month: null, stage: 'petition', cert_votes: [], ruling: null,
        vote_split: null, struck_levers: [], opinions: [], majority_summary: '', dissent_summary: '', cited_precedents: [],
      }
      emit(filed, 'case.updated', cid, { case: base })
      const court = justicesAt(filed + 1)
      const grant = court.filter(() => rng.chance(0.55))
      const granted = grant.length >= 4
      const certMonth = filed + 1
      const cert = { ...base, stage: (granted ? 'granted' : 'denied') as CourtCase['stage'], cert_votes: grant.map((j) => j.id) }
      emit(certMonth, 'case.updated', cid, { case: cert })
      if (!granted) return
      const decided = certMonth + rng.int(5, 10)
      if (decided > total) return
      const panel = justicesAt(decided)
      const strikeBias = entry.constitutional_tags.length ? 0.45 : 0.25
      const votes = panel.map((j) => ({ j, strike: rng.chance(strikeBias + j.ideology_vector.authority * -0.05) }))
      const strikes = votes.filter((v) => v.strike).length
      const ruling: CourtCase['ruling'] = strikes >= 5 ? (rng.chance(0.25) ? 'partial' : 'strike') : 'uphold'
      const majority = votes.filter((v) => (ruling === 'uphold' ? !v.strike : v.strike))
      const minority = votes.filter((v) => !majority.includes(v))
      const kindFor = (j: Justice, side: 'maj' | 'min'): JusticeOpinion['kind'] => (side === 'min' ? 'dissent' : j === majority[0].j ? 'majority' : 'concurrence')
      const vote = (v: { strike: boolean }): JusticeOpinion['vote'] => (v.strike ? (ruling === 'partial' ? 'partial' : 'strike') : 'uphold')
      const opinions: JusticeOpinion[] = []
      majority.slice(0, 2).forEach((v) => opinions.push({ id: `${caseId}-o${opinions.length + 1}`, case_id: caseId, justice_id: v.j.id, kind: kindFor(v.j, 'maj'), vote: vote(v), text: `The question presented is ${base.question.toLowerCase()} Applying the standard set out in our precedents, we conclude that the statute ${ruling === 'uphold' ? 'is within the legislature’s authority and stands' : 'cannot stand as written'}.` }))
      minority.slice(0, 1).forEach((v) => opinions.push({ id: `${caseId}-o${opinions.length + 1}`, case_id: caseId, justice_id: v.j.id, kind: 'dissent', vote: vote(v), text: 'I respectfully dissent. The text and history support the opposite reading, and the majority’s test is harder to administer.' }))
      const struck = ruling !== 'uphold' ? law.lever_changes.map((c) => c.lever_id) : []
      const decidedCase: CourtCase = {
        ...cert, stage: 'decided', decided_month: decided, ruling, vote_split: [majority.length, minority.length], struck_levers: struck, opinions,
        majority_summary: ruling === 'uphold' ? 'The statute falls within an enumerated power and does not burden a protected right.' : 'The statute exceeds the permitted scope or burdens a protected right without narrow tailoring.',
        dissent_summary: 'The dissent would apply a different standard and reach the opposite result.', cited_precedents: precedents.slice(-2).map((p) => p.id),
      }
      emit(decided, 'case.updated', cid, { case: decidedCase })
      const prec: Precedent = { id: `${cid}-prec${precedents.length + 1}`, country: cid, case_id: caseId, case_name: base.name, month: decided, tags: base.constitutional_tags, holding: rng.pick(HOLDINGS) }
      precedents.push(prec)
      emit(decided, 'precedent.added', cid, { precedent: prec })
      const item = { case_id: caseId, month: decided, ruling, summary: decidedCase.majority_summary }
      const updated: Law = { ...law, court_history: [item], status: ruling === 'strike' ? 'struck' : ruling === 'partial' ? 'partially_struck' : 'active', ended_month: ruling === 'strike' ? decided : null, lever_changes: law.lever_changes.map((c) => (ruling === 'uphold' ? c : { ...c, struck_month: decided })) }
      emit(decided, 'law.updated', cid, { law: updated, change: ruling === 'uphold' ? 'enacted' : ruling === 'strike' ? 'struck' : 'partially_struck' })
      emit(decided, 'headline', cid, { text: ruling === 'uphold' ? HEADLINE.upheld(countryName, base.name) : HEADLINE.struck(countryName, base.name), kind: 'court', ref_id: caseId })
      if (ruling !== 'uphold') {
        const rev: Record<string, boolean | number | string> = {}
        for (const c of law.lever_changes) if (leverState[c.lever_id] === c.to_value) leverState[c.lever_id] = rev[c.lever_id] = c.from_value
        emit(decided, 'levers.changed', cid, { levers: rev })
        for (const pu of pushes) if (pu.from === law.effective_month && pu.until === 9999) pu.until = decided
      }
    }

    function runBill(m0: number, entry: PolicyCatalogEntry, opts: { budget?: boolean; shutdown?: boolean } = {}) {
      const id = `${cid}-bill${++billSeq}`
      const origin: Chamber = rng.chance(0.6) ? 'house' : 'senate'
      const other: Chamber = origin === 'house' ? 'senate' : 'house'
      const chambers = { house, senate }
      const sponsor = rng.pick(chambers[origin])
      const year = startYear + Math.floor((m0 - 1) / 12)
      const title = opts.budget ? `Annual Budget Act for ${year + 1}` : `${entry.name} Act of ${year}`
      const committee = opts.budget ? 'appropriations' : (COMMITTEE_FOR[entry.domain] ?? 'rules')
      const levNames = entry.lever_changes.map((l) => leverById.get(l.lever_id)?.name ?? l.lever_id)
      const text = [
        `Section 1. Short title. This Act may be cited as the “${title}”.`,
        `Section 2. ${entry.description}`,
        ...entry.lever_changes.map((l, i) => `Section ${i + 3}. The instrument “${levNames[i]}” is ${l.op === 'add' ? `adjusted by ${l.value}` : `set to ${String(l.value)}`}, phased in over ${l.phase_in_years} year${l.phase_in_years === 1 ? '' : 's'}.`),
        `Section ${entry.lever_changes.length + 3}. Effective date. This Act takes effect three months after enactment.`,
      ].join('\n\n')
      const bill: Bill = {
        id, country: cid, title, sponsor_id: sponsor.id, cosponsors: rng.shuffle(chambers[origin]).slice(0, rng.int(0, 4)).map((p) => p.id), origin_chamber: origin,
        text, summary: opts.budget ? 'Sets revenue and spending levels for the next fiscal year.' : entry.description, catalog_refs: [entry.id],
        constitutional_tags: entry.constitutional_tags, committee, is_budget: !!opts.budget, stage: 'drafted', history: [], amendments: [], vote_ids: [], debate: [],
        compiled: null, introduced_month: m0, died_reason: '',
      }
      billSpans.push({ bill, entry })
      const step = (stage: Stage, month: number, chamber: Chamber | null, note = '') => {
        bill.stage = stage
        bill.history = [...bill.history, { stage, month, chamber, note }]
        emit(month, 'bill.updated', cid, { bill: structuredClone(bill) })
      }
      const die = (month: number, reason: string) => {
        bill.died_reason = reason
        step('died', month, null, reason)
      }
      const vote = (v: Vote) => { bill.vote_ids = [...bill.vote_ids, v.id]; return v }
      const debate = (): DebateExcerpt[] => {
        const speakers = rng.shuffle(chambers[origin]).slice(0, 4)
        return speakers.map((p) => {
          const stance = rng.weighted(['for', 'against', 'mixed'] as const, (s) => (s === 'for' ? supportFor(entry, p.faction) + 0.1 : s === 'against' ? 1 - supportFor(entry, p.faction) : 0.15))
          return { speaker_id: p.id, speaker_name: p.name, faction: p.faction, stance, text: rng.pick(DEBATE[stance]).replace('{topic}', TOPICS[rng.int(0, TOPICS.length - 1)]) }
        })
      }

      let t = m0
      step('drafted', t, null)
      step('introduced', t, origin)
      step('referred', t, origin, `Referred to ${COMMITTEE_NAMES[committee][0]}`)
      t += 1
      const compiled: CompiledBill = { bill_id: id, lever_changes: [], budget_impact_estimate: round(rng.next() * 1.2, 2), validation_errors: [] }
      bill.compiled = compiled
      if (rng.chance(0.4)) {
        const am: Amendment = { id: `${id}-a1`, sponsor_id: rng.pick(chambers[origin]).id, text: 'Extends the phase-in period and adds an annual reporting requirement.', adopted: rng.chance(0.7), month: t, chamber: origin }
        bill.amendments = [am]
      }
      step('committee_markup', t, origin)
      if (!opts.budget && rng.chance(0.42)) return die(t + 1, 'Not scheduled for a committee vote before the session ended')
      t += 1
      const cm = committees[committee]
      const members = cm.member_ids.map((pid) => roster().find((p) => p.id === pid)).filter((p): p is Politician => !!p)
      step('committee_vote', t, origin)
      const cv = vote(castVote(entry, cm.chamber, 'committee', t, members.length ? members : chambers[origin].slice(0, 11), id, title, 'majority', opts.budget ? 0.5 : 0))
      if (cv.result === 'failed') return die(t, 'Failed in committee')
      t += opts.budget ? 0 : 1
      step('scheduled', t, origin)
      t += opts.budget ? 1 : rng.int(0, 1)
      bill.debate = debate()
      step('floor_debate', t, origin)
      t += 1
      step('floor_vote', t, origin)
      const bias = opts.budget ? 0.5 : 0
      if (origin === 'senate' && !opts.budget) vote(castVote(entry, 'senate', 'cloture', t, senate, id, `${title} (cloture)`, 'twothirds', 0.05))
      const fv = vote(castVote(entry, origin, opts.budget ? 'budget' : 'floor', t, chambers[origin], id, title, 'majority', bias))
      if (fv.result === 'failed') return die(t, `Failed on the ${origin} floor`)
      t += 1
      step('other_chamber', t, other)
      t += opts.budget ? 0 : 1
      const ov = vote(castVote(entry, other, opts.budget ? 'budget' : 'floor', t, chambers[other], id, title, 'majority', bias - (opts.shutdown ? 0.6 : 0)))
      if (ov.result === 'failed') {
        if (opts.shutdown) {
          // budget impasse: passes two months later after a shutdown
          t += 2
          vote(castVote(entry, other, 'budget', t, chambers[other], id, `${title} (revised)`, 'majority', 0.5))
        } else return die(t, `Failed in the ${other}`)
      }
      if (rng.chance(0.15)) { t += 1; step('conference', t, null, 'Differences between the chambers reconciled') }
      t += opts.budget ? 1 : rng.int(0, 1)
      step('presented', t, null)
      const pres = presidentAt(t)
      const signP = opts.budget ? 1 : clamp(supportFor(entry, pres.faction) * 0.85 + 0.12, 0.05, 0.97)
      if (rng.chance(signP)) {
        step('signed', t, null)
        step('enacted', t, null)
        enact(entry, bill, t, 'bill', title, bill.summary, text)
        return { month: t, bill }
      }
      step('vetoed', t, null, 'Returned without signature')
      emit(t, 'headline', cid, { text: HEADLINE.veto(countryName, title), kind: 'law', ref_id: id })
      t += 1
      step('override_vote', t, origin)
      const o1 = vote(castVote(entry, 'house', 'override', t, house, id, `${title} (override)`, 'twothirds', 0.05))
      const o2 = vote(castVote(entry, 'senate', 'override', t, senate, id, `${title} (override)`, 'twothirds', 0.05))
      if (o1.result === 'passed' && o2.result === 'passed') {
        step('enacted', t, null, 'Veto overridden')
        enact(entry, bill, t, 'bill', title, bill.summary, text)
        return { month: t, bill }
      }
      die(t, 'Veto not overridden')
    }

    // ---------------- month loop ----------------
    const budgetEntry: PolicyCatalogEntry = {
      id: 'budget', name: 'Annual budget', description: 'Sets revenue and spending levels for the next fiscal year.', domain: 'spending', lever_changes: [] as unknown as PolicyCatalogEntry['lever_changes'],
      party_support: { R: 0.7, D: 0.7, L: 0.7 }, faction_support: Object.fromEntries(meta.factions.map((f) => [f.id, 0.7])),
      support_sources: [{ title: 'Demo', url: '', note: '' }], expected_effects: [], constitutional_tags: [],
    }
    const shutdownYears = new Set<number>()
    for (let y = 1; y <= config.years; y++) if (rng.chance(0.09)) shutdownYears.add(y)

    for (let m = 1; m <= total; m++) {
      const cal = calendarOf(m, startYear)
      // drafts: ~14 per year
      const nd = rng.chance(0.17) ? 2 : rng.chance(0.85) ? 1 : 0
      for (let k = 0; k < nd; k++) {
        const pool = catalogAll.filter((e) => {
          const u = used.get(e.id)
          return !u || m - u.m >= (u.enacted ? 96 : 14)
        })
        if (!pool.length) break
        const entry = rng.weighted(pool, (e) => 0.05 + e.party_support[cid] ** 1.5)
        const res = runBill(m, entry)
        used.set(entry.id, { m, enacted: !!res })
      }
      // annual budget: introduced in March, enacted by the September budget month
      if (cal.moy === 3 && cal.yearIndex >= 1) {
        const sd = shutdownYears.has(cal.yearIndex)
        runBill(m, budgetEntry, { budget: true, shutdown: sd })
        const bm = m + 6
        if (sd && bm + 2 <= total) {
          emit(bm + 1, 'shutdown.started', cid, { reason: 'Budget not enacted by the start of the fiscal year' })
          emit(bm + 1, 'headline', cid, { text: HEADLINE.shutdown(countryName), kind: 'budget' })
          emit(bm + 2, 'shutdown.ended', cid, {})
          emit(bm + 2, 'headline', cid, { text: HEADLINE.reopen(countryName), kind: 'budget' })
          emit(bm + 2, 'budget.passed', cid, { bill_id: `${cid}-bill${billSeq}`, sim_year: cal.year + 1 })
        } else emit(bm, 'budget.passed', cid, { bill_id: `${cid}-bill${billSeq}`, sim_year: cal.year + 1 })
        budgetYear = cal.year + 1
      }
      // party switching (connected worlds only): a sitting legislator changes party now and then
      if (connected && m > 6 && m % 2 === 0 && rng.chance(0.2)) {
        const list = rng.chance(0.7) ? house : senate
        const idx = rng.int(0, list.length - 1)
        const old = list[idx]
        const newParty = rng.pick(COUNTRY_IDS.filter((c) => c !== old.party))
        const nf = rng.weighted(meta.factions.filter((f) => f.party === newParty), (f) => f.initial_share)
        const np: Politician = { ...old, party: newParty, faction: nf.id, ideology_vector: Object.fromEntries(AXES.map((a) => [a, round(0.65 * (old.ideology_vector[a] ?? 0) + 0.35 * (nf.ideology[a] ?? 0), 3)])) }
        list[idx] = np
        emit(m, 'politicians.updated', cid, { politicians: polMap([np]) })
        emit(m, 'headline', cid, { text: `${old.name} leaves the ${partyName(old.party)} and joins the ${partyName(newParty)}`, kind: 'party_switch', ref_id: np.id })
        emit(m, 'institutions.updated', cid, { institutions: institutions(m), factions_balance: factionBalance() })
      }
      // executive orders: at most one per year, about half of years
      if (cal.moy === 4 && cal.yearIndex > 1 && rng.chance(0.55)) {
        const eo = catalogAll.filter((e) => !used.has(e.id) && e.lever_changes.length === 1 && e.lever_changes[0].op === 'add')
        if (eo.length) {
          const entry = rng.weighted(eo, (e) => 0.05 + e.party_support[cid])
          used.set(entry.id, { m, enacted: true })
          const pres = presidentAt(m)
          const title = `Executive Order ${cal.year}-${rng.int(10, 99)}: ${entry.name}`
          const law = enact(entry, null, m, 'executive_order', title, entry.description, `By the authority vested in the President, ${entry.description.toLowerCase()}`)
          const order: ExecutiveOrder = { id: `${cid}-eo${cal.year}`, country: cid, president_id: pres.id, title, text: law.text, month: m, law_id: law.id }
          // enact() already emitted law.updated; the order event repeats the law so consumers see both
          emit(m, 'executive_order.issued', cid, { order, law })
        }
      }
      // elections (November) with primaries in June
      if (cal.moy === 6 && cal.yearIndex % 2 === 0) emitElection(m, cal.yearIndex, 'primary')
      if (cal.moy === 11 && cal.yearIndex % 2 === 0) emitElection(m, cal.yearIndex, 'general')
      // inauguration (January) after presidential elections
      if (cal.moy === 1 && cal.yearIndex > 1 && (cal.yearIndex - 1) % 4 === 0) {
        const last = terms[terms.length - 1]
        if (last.end < m) {
          const inc = last.pol.terms_served < 1 && rng.chance(0.55) ? last.pol : undefined
          if (inc) inc.terms_served += 1
          newPresident(m, inc)
          const t = terms[terms.length - 1]
          emit(m, 'politicians.updated', cid, { politicians: polMap([t.pol]) })
          emit(m, 'institutions.updated', cid, { institutions: institutions(m), factions_balance: factionBalance() })
        }
      }
    }

    function emitElection(m: number, year: number, phase: 'primary' | 'general') {
      const kinds: ElectionResult['kind'][] = ['house', 'senate']
      if (year % 4 === 0) kinds.push('president')
      for (const kind of kinds) {
        const pool = kind === 'house' ? house : kind === 'senate' ? senate.filter((s) => s.senate_class === ((year / 2) % 3) + 1) : [presidentAt(m)]
        const before = factionBalance()
        const seatsList = kind === 'president' ? [] : pool
        const changed: Politician[] = []
        const races = (kind === 'president' ? [presidentAt(m)] : seatsList).slice(0, 8).map((incumbent, i) => {
          const names = rng.shuffle(poolFactions).slice(0, rng.int(2, 3))
          const shares = names.map(() => rng.next() + 0.4)
          const sum = shares.reduce((a, b) => a + b, 0)
          const winnerIdx = shares.indexOf(Math.max(...shares))
          const incWon = rng.chance(0.68)
          const f = incWon ? poolFactions.find((x) => x.id === incumbent.faction) ?? names[winnerIdx] : names[winnerIdx]
          const winnerName = incWon ? incumbent.name : nm()
          if (phase === 'general' && !incWon && kind !== 'president') {
            const list = kind === 'house' ? house : senate
            const idx = list.findIndex((p) => p.id === incumbent.id)
            if (idx >= 0) {
              const np = makePol(`${cid}-${kind === 'house' ? 'h' : 's'}n${polSeq++}`, kind === 'house' ? 'representative' : 'senator', f, m)
              np.name = winnerName
              np.senate_class = incumbent.senate_class
              list[idx] = np
              changed.push(np, { ...incumbent, role: 'former' })
            }
          }
          return {
            seat: kind === 'president' ? 'President' : incumbent.district_profile.name || `Seat ${i + 1}`, winner_id: incWon ? incumbent.id : `${cid}-cand${polSeq}`, winner_name: winnerName,
            winner_party: f.party, winner_faction: f.id, vote_shares: Object.fromEntries(names.map((n, j) => [`${n.short}${j === winnerIdx ? ' (winner)' : ''}`, round(shares[j] / sum, 3)])), incumbent_won: incWon,
          }
        })
        const after = factionBalance()
        const pv = rng.shuffle(poolFactions).map((f) => ({ f, v: rng.next() + 0.3 }))
        const ps = pv.reduce((a, b) => a + b.v, 0)
        const id = `${cid}-el-y${year}-${kind}-${phase}`
        const el: ElectionResult = {
          id, country: cid, month: m, kind, phase, turnout: round(0.48 + rng.next() * 0.2, 3), popular_vote: Object.fromEntries(pv.map((x) => [x.f.id, round(x.v / ps, 3)])),
          seats_before: before, seats_after: phase === 'general' ? after : before, races,
          summary: `${phase === 'primary' ? 'Primary' : 'General'} election for the ${kind === 'president' ? 'presidency' : kind}. Turnout was ${Math.round(48 + rng.next() * 20)}%.`,
        }
        emit(m, 'election.held', cid, { election: el })
        if (phase === 'general') {
          emit(m, 'headline', cid, { text: HEADLINE.election(countryName, kind === 'president' ? 'Presidential' : kind === 'house' ? 'House' : 'Senate'), kind: 'election', ref_id: id })
          if (changed.length) emit(m, 'politicians.updated', cid, { politicians: polMap(changed) })
        }
      }
      if (phase === 'general') emit(m, 'institutions.updated', cid, { institutions: institutions(m), factions_balance: factionBalance() })
    }

    // ---------------- metric series ----------------
    const lawPushes = pushes
    const series: Record<string, number[]> = {}
    const baseline = meta.metric_baselines
    for (const def of metrics) {
      const modeled = model && (CONNECTED_METRICS as readonly string[]).includes(def.id) ? model.metrics[cid][def.id as (typeof CONNECTED_METRICS)[number]] : null
      if (modeled) {
        series[def.id] = modeled.map((v) => round(clamp(v, def.plausible_min, def.plausible_max), def.decimals + 1))
        continue
      }
      const r = rng.fork(`m:${def.id}`)
      const scale = def.normalization.scale
      const slope = sharedSlope.get(def.id)! + r.normal(0, 0.45)
      const wn = worldNoise.get(def.id)!
      const vals: number[] = []
      let cn = 0
      for (let t = 0; t <= total; t++) {
        cn = 0.9 * cn + r.normal(0, 0.035 * scale)
        let v = baseline[def.id] + slope * scale * (t / 240) + wn[t] + cn
        for (const s of shocks) {
          const into = t - s.start_month
          if (into < 0) continue
          const level = into <= s.duration_months ? Math.min(1, into / 3) : Math.exp(-(into - s.duration_months) / 10)
          const w = SHOCK_WEIGHTS[s.type]?.[def.category] ?? 0
          if (w === 0 || level < 0.01) continue
          const dir = s.type === 'tech_boom' ? 1 : -1
          const good = def.higher_is_better ? 1 : -1
          v += dir * good * w * s.severity * 0.5 * scale * level
        }
        for (const p of lawPushes) {
          if (p.metric !== def.id || t < p.from) continue
          const end = Math.min(t, p.until)
          v += p.amount * Math.min(1, (end - p.from) / p.ramp) * (t > p.until ? Math.exp(-(t - p.until) / 12) : 1)
        }
        vals.push(round(clamp(v, def.plausible_min, def.plausible_max), def.decimals + 1))
      }
      vals[0] = baseline[def.id]
      series[def.id] = vals
    }
    for (let t = 0; t <= total; t++) {
      emit(t, 'metrics.monthly', cid, { month: t, metrics: Object.fromEntries(metrics.map((d) => [d.id, series[d.id][t]])) })
    }
    // score snapshots every quarter
    for (let t = 3; t <= total; t += 3) {
      const vals = Object.fromEntries(metrics.map((d) => [d.id, series[d.id][t]]))
      const cs = categoryScores(vals, metrics, baseline)
      const snap: ScoreSnapshot = { month: t, country: cid, category_scores: cs, overall: overallScore(cs, balanced), preset: 'balanced' }
      emit(t, 'score.snapshot', cid, { score: snap })
    }

    // ---------------- citizens, posts, polls ----------------
    type PartyId = Citizen['party_id']
    const others = COUNTRY_IDS.filter((c) => c !== cid)
    // Isolated: everyone belongs to the home party. Connected or Open Mode: 60% home, 12% each other party, 16% independent (same counts in every country).
    const partyOf: PartyId[] = mixed
      ? rng.shuffle<PartyId>([...Array<PartyId>(Math.round(cfgSim.citizens * 0.6)).fill(cid), ...Array<PartyId>(Math.round(cfgSim.citizens * 0.12)).fill(others[0]), ...Array<PartyId>(Math.round(cfgSim.citizens * 0.12)).fill(others[1])])
      : []
    while (partyOf.length < cfgSim.citizens) partyOf.push(mixed ? 'I' : cid)
    const factionFor = (party: PartyId) => (party === 'I' ? '' : rng.weighted(meta.factions.filter((f) => f.party === party), (f) => f.initial_share).id)
    const citizens: Citizen[] = Array.from({ length: cfgSim.citizens }, (_, i) => {
      const pid = partyOf[i]
      return {
        id: `${cid}-cit${i + 1}`, country: cid, household_id: 1000 + i * 7, name: nm(), weight: round(0.5 + rng.next(), 2),
        demographics: { age: rng.int(19, 82), occupation: rng.pick(JOBS), region: rng.pick(REGIONS), education: rng.pick(['High school', 'Some college', 'Bachelor’s degree', 'Graduate degree']), household_income: rng.int(24, 140) * 1000 },
        party_id: pid, faction: factionFor(pid), ideology_vector: Object.fromEntries(AXES.map((a) => [a, round(rng.normal(0, 0.5), 2)])), issue_priorities: rng.shuffle(TOPICS).slice(0, 3),
        personality: rng.pick(['Pragmatic and cautious', 'Outspoken and community-minded', 'Quiet, follows local news closely', 'Skeptical of both big institutions and big promises']),
        life_feed: [], approval: 50, stance_on_bills: {}, opinion_history: [], memory_summary: 'Follows town hall coverage and talks about prices with neighbors.',
      }
    })
    const initialCitizens = citizens.map((c) => structuredClone(c))
    const apprSeries = series.approval
    for (let t = 1; t <= total; t++) {
      const approval = apprSeries[t]
      if (t % 3 === 0) {
        const changed: Record<string, Citizen> = {}
        for (const c of citizens) {
          if (t > 3 && !rng.chance(0.55)) continue
          if (connected && t > 3 && rng.chance(0.04)) {
            const options: PartyId[] = (['R', 'D', 'L', 'I'] as PartyId[]).filter((p) => p !== c.party_id)
            c.party_id = rng.pick(options)
            c.faction = factionFor(c.party_id)
          }
          const a = round(clamp(approval + rng.normal(0, 9) + (c.party_id === cid ? 8 : c.party_id === 'I' ? 0 : -6), 2, 98), 1)
          c.approval = a
          c.opinion_history = [...c.opinion_history, { month: t, approval: a, top_issues: c.issue_priorities }]
          c.life_feed = [...c.life_feed, { month: t, text: rng.pick(['Hours were cut at work this month.', 'Got a raise after a year at the same job.', 'Rent went up again.', 'Child started a new school.', 'Saw the doctor for the first time in two years.', 'Picked up extra shifts to cover bills.']), impact: round(rng.normal(0, 0.5), 2) }].slice(-8)
          changed[c.id] = structuredClone(c)
        }
        emit(t, 'citizens.updated', cid, { citizens: changed })
        const issues = rng.shuffle(TOPICS).slice(0, 5)
        let rem = 1
        const top = issues.map((s, i) => { const sh = round(i === 4 ? rem : rem * (0.3 + rng.next() * 0.15), 3); rem -= sh; return [s, sh] as [string, number] })
        const poll: PollResult = { country: cid, month: t, approval: round(clamp(approval + rng.normal(0, 3), 5, 95), 1), top_issues: top, bill_support: pendingSupport(t), sample_size: 150 }
        emit(t, 'poll.result', cid, { poll })
      }
      const n = rng.int(1, 3)
      for (let k = 0; k < n; k++) {
        const c = rng.pick(citizens)
        const sent = clamp((approval - 50) / 50 + rng.normal(0, 0.4), -1, 1)
        const tone = sent > 0.2 ? 'pos' : sent < -0.2 ? 'neg' : 'neu'
        const topic = c.issue_priorities[rng.int(0, 2)]
        const post: CitizenPost = {
          id: `${cid}-post${t}-${k}`, country: cid, citizen_id: c.id, citizen_name: c.name, month: t, channel: cal3(t) ? 'town_hall' : 'social_feed', group_id: `${cid}-g${rng.int(1, 4)}`,
          text: rng.pick(POST_TEMPLATES[tone]).replace('{topic}', topic), sentiment: round(sent, 2), topic,
        }
        emit(t, 'citizen.post', cid, { post })
      }
    }
    /** Support (0 to 1) for each bill still in progress at month t: weighted mean of faction support plus sampling noise. */
    function pendingSupport(t: number): Record<string, number> {
      const r = root.fork(`bs:${cid}:${t}`)
      const share = factions.reduce((a, f) => a + f.initial_share, 0) || 1
      const out: Record<string, number> = {}
      const live = billSpans.filter(({ bill }) => bill.introduced_month <= t && (bill.history.at(-1)?.month ?? 0) > t)
      for (const { bill, entry } of live.slice(0, 8)) {
        const base = factions.reduce((a, f) => a + f.initial_share * supportFor(entry, f.id), 0) / share
        out[bill.id] = round(clamp(base + r.normal(0, 0.04), 0.05, 0.95), 3)
      }
      return out
    }
    function cal3(t: number) {
      const moy = calendarOf(t, startYear).moy
      return moy === 3 || moy === 9
    }
    // initial citizens and the occasional LLM warning
    emit(0, 'citizens.updated', cid, { citizens: Object.fromEntries(initialCitizens.map((c) => [c.id, c])) })
  }

  emit(Math.round(total * 0.31), 'llm.warning', null, { message: 'Local model responses are slower than usual.', provider: 'ollama' })
  emit(total, 'run.finished', null, {})

  // ---- finalize: order by month, then insertion order; assign ids ----
  const byMonth: SimEvent[][] = Array.from({ length: total + 1 }, () => [])
  const order = raw.map((e, i) => ({ e, i })).sort((a, b) => a.e.month - b.e.month || a.i - b.i)
  const tsReal = Date.UTC(2026, 0, 1)
  for (const { e } of order) {
    byMonth[e.month].push({ id: 0, month: e.month, ts_sim: simDate(e.month, startYear), ts_real: '', country: e.country, type: e.type, payload: e.payload })
  }
  for (let m = 1; m <= total; m++) {
    byMonth[m].unshift({ id: 0, month: m, ts_sim: simDate(m, startYear), ts_real: '', country: null, type: 'clock.month', payload: { month: m, sim_date: simDate(m, startYear) } })
  }
  let n = 0
  for (const bucket of byMonth) for (const ev of bucket) { ev.id = ++n; ev.ts_real = new Date(tsReal + n * 1000).toISOString() }
  return { byMonth, totalMonths: total, config }
}

