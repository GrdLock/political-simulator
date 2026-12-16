import { applyEvents, applyFeed, emptyFeed, emptySeries, type Feed } from '../../stores/reducer'
import type { SeriesPayload, SimEvent, WorldState } from '../../types/contracts'

/** Local replay state. Never touches the live store. */
export interface Frame { world: WorldState | null; series: SeriesPayload; feed: Feed; month: number; count: number }

export const CHECKPOINT_MONTHS = 12

export interface Timeline {
  events: SimEvent[]
  totalMonths: number
  /** checkpoints[k] is the state after all events with month <= k * CHECKPOINT_MONTHS. */
  checkpoints: Frame[]
  shockMonths: { month: number; label: string }[]
  electionMonths: { month: number; label: string }[]
}

/** Index of the first event whose month is greater than `month` (events are ordered by month, then id). */
export function countThrough(events: SimEvent[], month: number): number {
  let lo = 0
  let hi = events.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (events[mid].month <= month) lo = mid + 1
    else hi = mid
  }
  return lo
}

const start = (): Frame => ({ world: null, series: emptySeries(), feed: emptyFeed(), month: -1, count: 0 })

export function advance(frame: Frame, events: SimEvent[], month: number): Frame {
  const to = countThrough(events, month)
  if (to <= frame.count) return { ...frame, month }
  const batch = events.slice(frame.count, to)
  const { world, series } = applyEvents(frame.world, frame.series, batch)
  return { world, series, feed: applyFeed(frame.feed, batch), month, count: to }
}

export function buildTimeline(raw: SimEvent[]): Timeline {
  const events = raw.slice().sort((a, b) => a.month - b.month || a.id - b.id)
  const totalMonths = events.reduce((m, e) => Math.max(m, e.month), 0)
  const checkpoints: Frame[] = []
  let f = start()
  for (let m = 0; m <= totalMonths; m += CHECKPOINT_MONTHS) {
    f = advance(f, events, m)
    checkpoints.push(f)
  }
  const seen = new Set<string>()
  const shockMonths: Timeline['shockMonths'] = []
  const electionMonths: Timeline['electionMonths'] = []
  for (const e of events) {
    if (e.type === 'shock.started') {
      const s = (e.payload as { shock: { name: string } }).shock
      shockMonths.push({ month: e.month, label: s.name })
    } else if (e.type === 'election.held') {
      const el = (e.payload as { election: { phase: string; kind: string } }).election
      const key = `${e.month}-${el.phase}`
      if (el.phase === 'general' && !seen.has(key)) { seen.add(key); electionMonths.push({ month: e.month, label: 'General election' }) }
    }
  }
  return { events, totalMonths, checkpoints, shockMonths, electionMonths }
}

/** State at `month`, starting from the cached frame when it is behind the target, else from the nearest earlier checkpoint. */
export function frameAt(tl: Timeline, month: number, cached?: Frame): Frame {
  const m = Math.max(0, Math.min(month, tl.totalMonths))
  const cp = tl.checkpoints[Math.min(tl.checkpoints.length - 1, Math.floor(m / CHECKPOINT_MONTHS))]
  const base = cached && cached.month <= m && cached.month >= cp.month ? cached : cp
  return advance(base, tl.events, m)
}
