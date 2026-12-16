import { useSim } from '../stores/sim'
import { backend, meta } from './backend'

/** Starts the demo feed: a generated 20-year run that plays back live. `?month=N` sets how far it is pre-played. */
export function startMockSource(): () => void {
  const q = new URLSearchParams(window.location.search)
  const preplay = Number(q.get('month') ?? 30)
  const profile = (q.get('profile') as 'local' | 'plan' | 'api' | 'mock' | null) ?? 'plan'
  const world_mode = q.get('world') === 'connected' ? 'connected' : 'isolated'
  backend.begin({ ...meta.default_config, llm_profile: profile, world_mode, label: 'Demo run' }, Number.isFinite(preplay) ? preplay : 30, q.get('paused') === '1' ? 'paused' : 'running')
  const sim = useSim.getState()
  sim.setConnection('demo')
  sim.installSnapshot(backend.snapshot(), backend.series)
  sim.mergeExternal((backend.run?.byMonth.slice(0, backend.cursor + 1) ?? []).flat())
  return () => backend.stop()
}
