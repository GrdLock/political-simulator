import { api, isMock, isSnapshot } from '../api'
import { useSim } from '../stores/sim'
import { resync, startLive } from './client'

/** Loads meta (retrying until the backend answers), then starts the live feed. Returns a stop function. */
export function bootstrap(): () => void {
  let stopped = false
  let stopLive: (() => void) | undefined
  let healthTimer: ReturnType<typeof setInterval> | undefined

  const loadMeta = async () => {
    let attempt = 0
    while (!stopped) {
      try {
        useSim.getState().setMeta(await api.meta())
        return true
      } catch (e) {
        useSim.getState().setMetaError(e instanceof Error ? e.message : 'Cannot load metadata')
        useSim.getState().setConnection('offline')
        await new Promise((r) => setTimeout(r, Math.min(8000, 800 * 2 ** attempt++)))
      }
    }
    return false
  }

  const pollHealth = async () => {
    try {
      useSim.getState().setHealth((await api.health()).llm)
    } catch {
      /* connection status already reflects this */
    }
  }

  void (async () => {
    if (!(await loadMeta())) return
    if (isSnapshot) {
      await resync()
      useSim.getState().setConnection('snapshot')
      return
    }
    if (isMock) {
      const { startMockSource } = await import('../mock/player')
      if (stopped) return
      stopLive = startMockSource()
    } else stopLive = startLive()
    void pollHealth()
    healthTimer = setInterval(pollHealth, 15_000)
  })()

  return () => {
    stopped = true
    stopLive?.()
    clearInterval(healthTimer)
  }
}
