import { create } from 'zustand'
import { startPopulation, withDebtMeta, withDebtSeries } from '../lib/debt'
import type { LLMStatus, MetaPayload, RunStatus, SeriesPayload, SimEvent, StatePayload, WorldState } from '../types/contracts'
import { applyEvents, applyExternalHistory, applyFeed, emptyFeed, emptySeries, pointOf, statusFromEvent, type ExternalPoint, type Feed } from './reducer'

export type Connection = 'connecting' | 'live' | 'reconnecting' | 'offline' | 'demo' | 'snapshot'

export interface SimStore {
  connection: Connection
  meta: MetaPayload | null
  metaError: string | null
  status: RunStatus | null
  world: WorldState | null
  series: SeriesPayload
  feed: Feed
  /** Connected runs: quarterly flows, relations and world gaps for the World view. Empty in isolated runs. */
  externalHistory: ExternalPoint[]
  /** True once the first state + series snapshot has been installed. */
  ready: boolean
  /** Health probe result (used for the Ollama warning when no run is active). */
  health: LLMStatus | null
  setConnection(c: Connection): void
  setMeta(m: MetaPayload): void
  setMetaError(e: string | null): void
  setStatus(s: RunStatus | null): void
  setHealth(h: LLMStatus | null): void
  /** Replace everything from a REST snapshot. Returns the id of the last event it already contains. */
  installSnapshot(state: StatePayload, series: SeriesPayload): number
  /** Queue live events. All events queued within a frame are reduced and rendered together. */
  pushEvents(events: SimEvent[]): void
  /** Merge headline/warning events fetched after a snapshot (older events than the live ones). */
  mergeFeed(events: SimEvent[]): void
  /** Merge `external.updated` events fetched after a snapshot into the chart history. */
  mergeExternal(events: SimEvent[]): void
  /** Reduce queued events now (used before a resync and in tests). */
  flush(): void
  reset(): void
}

let pending: SimEvent[] = []
let scheduled = false

export const useSim = create<SimStore>((set, get) => ({
  connection: 'connecting',
  meta: null,
  metaError: null,
  status: null,
  world: null,
  series: emptySeries(),
  feed: emptyFeed(),
  externalHistory: [],
  ready: false,
  health: null,
  setConnection: (connection) => set({ connection }),
  setMeta: (meta) => set({ meta: withDebtMeta(meta), metaError: null }),
  setMetaError: (metaError) => set({ metaError }),
  setStatus: (status) => set({ status }),
  setHealth: (health) => set({ health }),
  installSnapshot: (state, series) => {
    pending = []
    const sameRun = !!state.world && get().world?.run_id === state.world.run_id
    const ext = state.world?.external
    let externalHistory = sameRun ? get().externalHistory : []
    if (ext && !externalHistory.some((x) => x.month === ext.month)) externalHistory = [...externalHistory, pointOf(ext)].sort((a, b) => a.month - b.month)
    set({
      externalHistory,
      status: state.status,
      world: state.world,
      series: withDebtSeries(series, startPopulation(get().meta)),
      // headlines are not part of the snapshot; keep the ones already collected unless the run changed
      feed: sameRun ? get().feed : emptyFeed(),
      ready: true,
    })
    return state.world?.last_event_id ?? 0
  },
  pushEvents: (events) => {
    if (!events.length) return
    pending.push(...events)
    if (scheduled) return
    scheduled = true
    const run = () => {
      if (!scheduled) return
      scheduled = false
      get().flush()
    }
    // rAF is paused in background tabs, so race it against a timer.
    if (typeof requestAnimationFrame === 'function') requestAnimationFrame(run)
    setTimeout(run, 250)
  },
  mergeFeed: (events) => {
    const f = applyFeed(get().feed, events)
    set({ feed: { ...f, headlines: f.headlines.slice().sort((a, b) => a.id - b.id), warnings: f.warnings.slice().sort((a, b) => a.id - b.id) } })
  },
  mergeExternal: (events) => {
    const merged = applyExternalHistory(get().externalHistory, events)
    if (merged !== get().externalHistory) set({ externalHistory: merged })
  },
  flush: () => {
    scheduled = false
    if (!pending.length) return
    const batch = pending
    pending = []
    const s = get()
    const { world, series } = applyEvents(s.world, s.series, batch)
    let status = s.status
    for (const ev of batch) status = statusFromEvent(status, ev)
    set({ world, series: series === s.series ? series : withDebtSeries(series, startPopulation(s.meta)), feed: applyFeed(s.feed, batch), externalHistory: applyExternalHistory(s.externalHistory, batch), status })
  },
  reset: () => {
    pending = []
    set({ world: null, series: emptySeries(), feed: emptyFeed(), externalHistory: [], status: null, ready: false })
  },
}))

/** Largest event id seen so far, including events still queued. */
export function lastKnownEventId(): number {
  const w = useSim.getState().world
  return Math.max(w?.last_event_id ?? 0, ...pending.map((e) => e.id))
}
