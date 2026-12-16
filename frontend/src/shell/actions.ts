import { api, ApiError } from '../api'
import { resync } from '../ws/client'
import { useSim } from '../stores/sim'
import { useToasts } from '../stores/toasts'
import type { RunConfig, RunStatus } from '../types/contracts'

async function perform(fn: () => Promise<RunStatus | void>, success?: string, opts: { resync?: boolean } = {}) {
  try {
    const res = await fn()
    if (res && typeof res === 'object' && 'state' in res) useSim.getState().setStatus(res)
    if (opts.resync) await resync()
    if (success) useToasts.getState().push(success, 'good')
    return true
  } catch (e) {
    useToasts.getState().push(e instanceof ApiError || e instanceof Error ? e.message : 'The request failed', 'bad')
    return false
  }
}

export const runActions = {
  start: (cfg: RunConfig) => perform(() => api.startRun(cfg), 'Run started', { resync: true }),
  pause: () => perform(() => api.pause()),
  resume: () => perform(() => api.resume()),
  save: () => perform(() => api.save(), 'Run saved'),
  speed: (minutesPerYear: number) => perform(() => api.setSpeed(minutesPerYear)),
  load: (id: string) => perform(async () => { await api.loadRun(id) }, 'Run loaded', { resync: true }),
  remove: (id: string) => perform(async () => { await api.deleteRun(id) }, 'Run deleted'),
  async switchToLocalAndResume() {
    const ok = await perform(() => api.setProfile('local'), 'Switched to Local')
    if (ok) await perform(() => api.resume())
  },
}
