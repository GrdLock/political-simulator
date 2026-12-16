import { ApiError, type Api } from './types'

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError('Cannot reach the PolSim server. Check that the backend is running.', 0)
  }
  if (!res.ok) {
    let detail = res.statusText
    try {
      const j = (await res.json()) as { detail?: unknown }
      if (j.detail) detail = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* body was not JSON */
    }
    throw new ApiError(detail || `Request failed (${res.status})`, res.status)
  }
  return (await res.json()) as T
}

const get = <T>(p: string) => request<T>('GET', p)
const post = <T>(p: string, b?: unknown) => request<T>('POST', p, b ?? {})

export const httpApi: Api = {
  health: () => get('/api/health'),
  meta: () => get('/api/meta'),
  catalog: () => get('/api/catalog'),
  parameters: () => get('/api/parameters'),
  doc: (name) => get(`/api/docs/${name}`),
  state: () => get('/api/state'),
  series: (metrics) => get(`/api/series${metrics?.length ? `?metrics=${encodeURIComponent(metrics.join(','))}` : ''}`),
  attribution: (id) => get(`/api/laws/${encodeURIComponent(id)}/attribution`),
  startRun: (config) => post('/api/run/start', config),
  pause: () => post('/api/run/pause'),
  resume: () => post('/api/run/resume'),
  save: () => post('/api/run/save'),
  setSpeed: (minutes_per_year) => post('/api/run/speed', { minutes_per_year }),
  setProfile: (llm_profile) => post('/api/run/profile', { llm_profile }),
  runs: () => get('/api/runs'),
  loadRun: (id) => post(`/api/runs/${encodeURIComponent(id)}/load`),
  deleteRun: (id) => request('DELETE', `/api/runs/${encodeURIComponent(id)}`),
  runEvents: (id, after = 0, limit = 5000) => get(`/api/runs/${encodeURIComponent(id)}/events?after=${after}&limit=${limit}`),
  startExport: (id) => post(`/api/runs/${encodeURIComponent(id)}/export`),
  exportStatus: (id) => get(`/api/runs/${encodeURIComponent(id)}/export`),
}
