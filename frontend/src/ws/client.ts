import { api } from '../api'
import { lastKnownEventId, useSim } from '../stores/sim'
import type { SimEvent, WsMessage } from '../types/contracts'

const wsUrl = () => `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`

export const backoffMs = (attempt: number, rand = Math.random()) => Math.min(10_000, 500 * 2 ** attempt) * (0.75 + rand * 0.5)

let resyncing = false
let buffer: SimEvent[] = []

/**
 * Fetches the full state and series, installs them, then applies buffered events newer than the snapshot.
 * Events that arrive during the fetch are buffered; those with id <= world.last_event_id are dropped.
 */
export async function resync(): Promise<void> {
  if (resyncing) return
  resyncing = true
  try {
    const [state, series] = await Promise.all([api.state(), api.series()])
    const sim = useSim.getState()
    const lastId = sim.installSnapshot(state, series)
    const rest = buffer.filter((e) => e.id > lastId)
    buffer = []
    resyncing = false
    sim.pushEvents(rest)
    if (state.world && sim.feed.headlines.length === 0) void backfillFeed(state.world.run_id, lastId)
    if (state.world?.run_config.world_mode === 'connected') void backfillExternal(state.world.run_id, lastId)
  } finally {
    resyncing = false
  }
}

/** Headlines are not part of the state snapshot, so recover recent ones from the event log. Best effort. */
async function backfillFeed(runId: string, lastId: number) {
  try {
    const page = await api.runEvents(runId, Math.max(0, lastId - 4000), 4000)
    useSim.getState().mergeFeed(page.events.filter((e) => (e.type === 'headline' || e.type === 'llm.warning') && e.id <= lastId))
  } catch {
    /* the live feed still fills in */
  }
}

/** The snapshot holds only the latest external state; rebuild the chart history from the event log. Best effort, bounded to 60 pages. */
async function backfillExternal(runId: string, lastId: number) {
  try {
    let after = 0
    for (let i = 0; i < 60; i++) {
      const page = await api.runEvents(runId, after, 5000)
      useSim.getState().mergeExternal(page.events.filter((e) => e.type === 'external.updated' && e.id <= lastId))
      if (page.next_after == null || page.next_after >= lastId) break
      after = page.next_after
    }
  } catch {
    /* the live feed still fills in */
  }
}

/** Opens the live socket with automatic reconnect (exponential backoff) and a full resync after every hello. */
export function startLive(): () => void {
  let stopped = false
  let ws: WebSocket | null = null
  let attempt = 0
  let timer: ReturnType<typeof setTimeout> | undefined

  const sim = () => useSim.getState()

  const scheduleReconnect = () => {
    if (stopped) return
    sim().setConnection(attempt >= 3 ? 'offline' : 'reconnecting')
    timer = setTimeout(open, backoffMs(attempt++))
  }

  const doResync = () => {
    buffer = []
    resync()
      .then(() => {
        attempt = 0
        sim().setConnection('live')
      })
      .catch(() => {
        // State fetch failed: close the socket so the reconnect path retries everything.
        ws?.close()
      })
  }

  function open() {
    if (stopped) return
    sim().setConnection(attempt === 0 ? 'connecting' : 'reconnecting')
    try {
      ws = new WebSocket(wsUrl())
    } catch {
      scheduleReconnect()
      return
    }
    const socket = ws
    socket.onmessage = (m) => {
      let msg: WsMessage
      try {
        msg = JSON.parse(m.data as string) as WsMessage
      } catch {
        return
      }
      if (msg.kind === 'hello') {
        if (msg.delta) sim().setStatus(msg.delta.status)
        doResync()
      } else if (msg.kind === 'delta') {
        if (msg.delta) sim().setStatus(msg.delta.status)
      } else if (msg.kind === 'events' && msg.events) {
        if (resyncing) buffer.push(...msg.events)
        else {
          const last = lastKnownEventId()
          sim().pushEvents(msg.events.filter((e) => e.id > last))
        }
      }
    }
    socket.onclose = () => {
      if (ws === socket) {
        ws = null
        scheduleReconnect()
      }
    }
    socket.onerror = () => socket.close()
  }

  open()
  return () => {
    stopped = true
    clearTimeout(timer)
    const s = ws
    ws = null
    s?.close()
  }
}
