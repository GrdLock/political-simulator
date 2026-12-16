import type {
  BilateralFlow,
  CountryState,
  ExternalState,
  Institutions,
  RunConfig,
  RunStatus,
  SeriesPayload,
  SimEvent,
  WorldState,
} from '../types/contracts'
import { COUNTRY_IDS, isCountryId, type CountryId } from '../lib/countries'

export const POSTS_KEPT = 200
export const HEADLINES_KEPT = 300

export interface Headline {
  id: number
  month: number
  country: CountryId | null
  text: string
  kind: string
  ref_id?: string
}

export interface Feed {
  headlines: Headline[]
  warnings: { id: number; message: string; provider?: string }[]
  error: string | null
}

export const emptySeries = (): SeriesPayload => ({ months: [], series: {} })
export const emptyFeed = (): Feed => ({ headlines: [], warnings: [], error: null })

export const emptyInstitutions = (): Institutions => ({
  president_id: null,
  vice_president_id: null,
  leadership: {},
  committees: {},
  congress_number: 1,
  shutdown_active: false,
  budget_year_passed: 0,
})

export function emptyCountry(id: CountryId): CountryState {
  return {
    id,
    name: `Country ${id}`,
    label_party: id,
    levers: {},
    metrics: {},
    latent: {},
    laws: {},
    bills: {},
    votes: {},
    executive_orders: {},
    institutions: emptyInstitutions(),
    politicians: {},
    justices: {},
    cases: {},
    precedents: [],
    citizens: {},
    posts: [],
    polls: [],
    elections: [],
    factions_balance: {},
    scores: [],
  }
}

export function emptyWorld(config: RunConfig, eventId = 0): WorldState {
  const countries: Record<string, CountryState> = {}
  for (const c of COUNTRY_IDS) countries[c] = emptyCountry(c)
  return {
    run_id: '',
    month: 0,
    sim_date: `${config.start_year}-01-01`,
    seed: config.seed,
    run_config: config,
    countries,
    shock_schedule: [],
    external: null,
    last_event_id: eventId,
  }
}

type P = Record<string, unknown>
const as = <T>(v: unknown) => v as T

function upsertBy<T>(list: T[], item: T, same: (a: T) => boolean): T[] {
  const i = list.findIndex(same)
  if (i === -1) return [...list, item]
  const next = list.slice()
  next[i] = item
  return next
}

/**
 * Pure reducer used for live updates, snapshot catch-up and replay.
 * Never mutates its inputs; unchanged inputs are returned by identity. Entities are upserted by id,
 * so applying the same event twice is harmless. Events before `run.started` on an empty world are ignored.
 */
export function applyEvents(
  world: WorldState | null,
  series: SeriesPayload,
  events: SimEvent[],
): { world: WorldState | null; series: SeriesPayload } {
  const owned = new WeakSet<object>()
  const mut = <T extends object>(o: T): T => {
    if (owned.has(o)) return o
    const c = (Array.isArray(o) ? [...o] : { ...o }) as T
    owned.add(c)
    return c
  }
  let w = world
  let s = series

  const ownWorld = () => {
    w = mut(w as WorldState)
    return w
  }
  const ownCountry = (id: CountryId): CountryState => {
    const ww = ownWorld()
    ww.countries = mut(ww.countries)
    const cur = ww.countries[id] ?? emptyCountry(id)
    const next = mut(cur)
    ww.countries[id] = next
    return next
  }
  /** Own `cs[key]` (a record or array) and return it for mutation. */
  const ownField = <K extends keyof CountryState>(cs: CountryState, key: K): CountryState[K] => {
    const v = mut(cs[key] as object) as CountryState[K]
    cs[key] = v
    return v
  }

  for (const ev of events) {
    const p = ev.payload as P
    if (ev.type === 'run.started') {
      const cfg = as<RunConfig>(p.config)
      w = emptyWorld(cfg, ev.id)
      owned.add(w)
      s = { months: [0], series: {} }
      continue
    }
    if (!w) continue
    if (ev.id > w.last_event_id) ownWorld().last_event_id = ev.id
    const cid: CountryId | null = isCountryId(ev.country) ? ev.country : null

    switch (ev.type) {
      case 'clock.month': {
        const ww = ownWorld()
        ww.month = as<number>(p.month)
        ww.sim_date = as<string>(p.sim_date)
        break
      }
      case 'metrics.monthly': {
        if (!cid) break
        const month = as<number>(p.month)
        const metrics = as<Record<string, number>>(p.metrics)
        const cs = ownCountry(cid)
        cs.metrics = { ...cs.metrics, ...metrics }
        s = mut(s)
        s.months = mut(s.months)
        s.series = mut(s.series)
        let idx = s.months.length - 1
        if (idx < 0 || month > s.months[idx]) {
          s.months.push(month)
          idx = s.months.length - 1
        } else if (s.months[idx] !== month) {
          idx = s.months.indexOf(month)
        }
        if (idx < 0) break
        const bucket = (s.series[cid] = mut(s.series[cid] ?? {}))
        for (const [id, v] of Object.entries(metrics)) {
          const arr = (bucket[id] = mut(bucket[id] ?? []))
          while (arr.length < idx) arr.push(NaN)
          arr[idx] = v
        }
        break
      }
      case 'score.snapshot': {
        const sc = as<CountryState['scores'][number]>(p.score)
        const c = sc.country ?? cid
        if (!c) break
        const cs = ownCountry(c)
        cs.scores = upsertBy(cs.scores, sc, (x) => x.month === sc.month && x.preset === sc.preset)
        break
      }
      case 'levers.changed': {
        if (!cid) break
        const cs = ownCountry(cid)
        cs.levers = { ...cs.levers, ...as<CountryState['levers']>(p.levers) }
        break
      }
      case 'shock.started':
      case 'shock.ended': {
        const shock = as<WorldState['shock_schedule'][number]>(p.shock)
        const ww = ownWorld()
        ww.shock_schedule = upsertBy(ww.shock_schedule, shock, (x) => x.id === shock.id)
        break
      }
      case 'external.updated': {
        ownWorld().external = as<ExternalState>(p.external)
        break
      }
      case 'bill.updated': {
        const bill = as<CountryState['bills'][string]>(p.bill)
        const c = cid ?? bill.country
        ownField(ownCountry(c), 'bills')[bill.id] = bill
        break
      }
      case 'vote.held': {
        const vote = as<CountryState['votes'][string]>(p.vote)
        const c = cid ?? vote.country
        ownField(ownCountry(c), 'votes')[vote.id] = vote
        break
      }
      case 'law.updated': {
        const law = as<CountryState['laws'][string]>(p.law)
        const c = cid ?? law.country
        ownField(ownCountry(c), 'laws')[law.id] = law
        break
      }
      case 'executive_order.issued': {
        const order = as<CountryState['executive_orders'][string]>(p.order)
        const law = as<CountryState['laws'][string]>(p.law)
        const cs = ownCountry(cid ?? order.country)
        ownField(cs, 'executive_orders')[order.id] = order
        ownField(cs, 'laws')[law.id] = law
        break
      }
      case 'budget.passed': {
        if (!cid) break
        const cs = ownCountry(cid)
        cs.institutions = { ...cs.institutions, budget_year_passed: as<number>(p.sim_year) }
        break
      }
      case 'shutdown.started':
      case 'shutdown.ended': {
        if (!cid) break
        const cs = ownCountry(cid)
        cs.institutions = { ...cs.institutions, shutdown_active: ev.type === 'shutdown.started' }
        break
      }
      case 'institutions.updated': {
        if (!cid) break
        const cs = ownCountry(cid)
        cs.institutions = as<Institutions>(p.institutions)
        cs.factions_balance = as<Record<string, number>>(p.factions_balance)
        break
      }
      case 'politicians.updated': {
        if (!cid) break
        const cs = ownCountry(cid)
        cs.politicians = { ...cs.politicians, ...as<CountryState['politicians']>(p.politicians) }
        break
      }
      case 'justice.nominated':
      case 'justice.confirmed':
      case 'justice.rejected':
      case 'justice.vacated': {
        const j = as<CountryState['justices'][string]>(p.justice)
        ownField(ownCountry(cid ?? j.country), 'justices')[j.id] = j
        break
      }
      case 'case.updated': {
        const c = as<CountryState['cases'][string]>(p.case)
        ownField(ownCountry(cid ?? c.country), 'cases')[c.id] = c
        break
      }
      case 'precedent.added': {
        const pr = as<CountryState['precedents'][number]>(p.precedent)
        const cs = ownCountry(cid ?? pr.country)
        cs.precedents = upsertBy(cs.precedents, pr, (x) => x.id === pr.id)
        break
      }
      case 'election.held': {
        const el = as<CountryState['elections'][number]>(p.election)
        const cs = ownCountry(cid ?? el.country)
        cs.elections = upsertBy(cs.elections, el, (x) => x.id === el.id)
        break
      }
      case 'citizens.updated': {
        if (!cid) break
        const cs = ownCountry(cid)
        cs.citizens = { ...cs.citizens, ...as<CountryState['citizens']>(p.citizens) }
        break
      }
      case 'citizen.post': {
        const post = as<CountryState['posts'][number]>(p.post)
        const cs = ownCountry(cid ?? post.country)
        let posts = upsertBy(cs.posts, post, (x) => x.id === post.id)
        if (posts.length > POSTS_KEPT) posts = posts.slice(posts.length - POSTS_KEPT)
        cs.posts = posts
        break
      }
      case 'poll.result': {
        const poll = as<CountryState['polls'][number]>(p.poll)
        const cs = ownCountry(cid ?? poll.country)
        cs.polls = upsertBy(cs.polls, poll, (x) => x.month === poll.month)
        break
      }
      default:
        // run.paused, run.resumed, run.finished, run.error, headline, llm.warning carry no world data.
        break
    }
  }
  return { world: w, series: s }
}

/** One quarterly sample of the connected world, kept for charts. */
export interface ExternalPoint {
  month: number
  world_demand_gap: number
  world_price_gap: number
  relations: Record<string, number>
  flows: BilateralFlow[]
}

export const EXTERNAL_HISTORY_KEPT = 240

export const pointOf = (e: ExternalState): ExternalPoint => ({
  month: e.month, world_demand_gap: e.world_demand_gap, world_price_gap: e.world_price_gap, relations: e.relations, flows: e.flows,
})

/**
 * Bounded history of `external.updated` samples (one per month key, oldest dropped past EXTERNAL_HISTORY_KEPT).
 * Same events as `applyEvents`; applying a sample twice is harmless.
 */
export function applyExternalHistory(history: ExternalPoint[], events: SimEvent[]): ExternalPoint[] {
  let out = history
  for (const ev of events) {
    if (ev.type === 'run.started') {
      out = out.length ? [] : out
      continue
    }
    if (ev.type !== 'external.updated') continue
    const ext = (ev.payload as P).external as ExternalState | undefined
    if (!ext) continue
    const pt = pointOf(ext)
    const i = out.findIndex((x) => x.month === pt.month)
    let next: ExternalPoint[]
    if (i >= 0) {
      next = out.slice()
      next[i] = pt
    } else {
      next = [...out, pt]
      if (next.length > 1 && next[next.length - 2].month > pt.month) next.sort((a, b) => a.month - b.month)
    }
    out = next.length > EXTERNAL_HISTORY_KEPT ? next.slice(next.length - EXTERNAL_HISTORY_KEPT) : next
  }
  return out
}

/** Headlines, warnings and run errors, kept outside the world snapshot. Same events as `applyEvents`. */
export function applyFeed(feed: Feed, events: SimEvent[]): Feed {
  let out = feed
  for (const ev of events) {
    const p = ev.payload as P
    if (ev.type === 'headline') {
      if (out.headlines.some((h) => h.id === ev.id)) continue
      const h: Headline = {
        id: ev.id,
        month: ev.month,
        country: isCountryId(ev.country) ? ev.country : null,
        text: as<string>(p.text),
        kind: as<string>(p.kind ?? 'general'),
        ref_id: p.ref_id as string | undefined,
      }
      const list = [...out.headlines, h]
      out = { ...out, headlines: list.length > HEADLINES_KEPT ? list.slice(-HEADLINES_KEPT) : list }
    } else if (ev.type === 'llm.warning') {
      const list = [...out.warnings, { id: ev.id, message: as<string>(p.message), provider: p.provider as string | undefined }]
      out = { ...out, warnings: list.slice(-20) }
    } else if (ev.type === 'run.error') {
      out = { ...out, error: as<string>(p.message) }
    } else if (ev.type === 'run.started') {
      out = emptyFeed()
    }
  }
  return out
}

/** Maps run.* events to a status state change so the command bar reacts before the next heartbeat. */
export function statusFromEvent(status: RunStatus | null, ev: SimEvent): RunStatus | null {
  if (!status) return status
  switch (ev.type) {
    case 'run.paused':
      return { ...status, state: 'paused' }
    case 'run.resumed':
      return { ...status, state: 'running', hold_reason: '' }
    case 'run.finished':
      return { ...status, state: 'finished', waiting_on: [] }
    case 'run.error':
      return { ...status, state: 'error', hold_reason: String((ev.payload as P).message ?? '') }
    default:
      return status
  }
}
