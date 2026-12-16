import { ApiError, type Api } from '../api/types'
import type { CountryId } from '../lib/countries'
import type { AttributionPayload, EventsPage, MetaPayload, ParameterGroup, PolicyCatalogEntry, RunStatus, RunSummary, SeriesPayload, SimEvent, WorldState } from '../types/contracts'

/** Data the backend embeds in an exported page (backend/polsim/api/export.py). */
export interface SnapshotCore {
  exported_at: string
  meta: MetaPayload
  catalog: PolicyCatalogEntry[]
  parameters: ParameterGroup[]
  docs: Record<string, string>
  status: RunStatus
  world: WorldState
  series: SeriesPayload
  summary: RunSummary
  /** First and last event id of each `events-N` block. */
  event_pages: [number, number][]
}

export interface LawEffects {
  through_month: number
  actual: Partial<Record<CountryId, Record<string, number[]>>>
  without: Record<string, { country: CountryId; values: Record<string, number[]> }>
}

export type ReadBlock = <T>(name: string) => Promise<T>

/** Decodes one gzip + base64 block from the page. */
export const readPageBlock: ReadBlock = async <T>(name: string) => {
  const el = document.querySelector(`script[data-polsim="${name}"]`)
  if (!el?.textContent) throw new ApiError('This file is incomplete. Ask for it to be exported again.', 0)
  const raw = atob(el.textContent)
  const bytes = new Uint8Array(raw.length)
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i)
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))
  return (await new Response(stream).json()) as T
}

export const SNAPSHOT_NOTE = 'Not available in an exported file. It shows one run as it was when exported.'

/** The Api served from data inside the page. Anything that would change a run is refused. */
export function createSnapshotApi(read: ReadBlock): Api {
  let coreP: Promise<SnapshotCore> | undefined
  let effectsP: Promise<LawEffects> | undefined
  let page: { index: number; events: Promise<SimEvent[]> } | undefined
  const core = () => (coreP ??= read<SnapshotCore>('core'))
  const effects = () => (effectsP ??= read<LawEffects>('attribution'))
  const eventsOf = (index: number) => {
    if (page?.index !== index) page = { index, events: read<SimEvent[]>(`events-${index}`) }
    return page.events
  }
  const refuse = async (): Promise<never> => { throw new ApiError(SNAPSHOT_NOTE, 409) }

  return {
    health: async () => ({ status: 'ok', llm: (await core()).status.llm! }),
    meta: async () => (await core()).meta,
    catalog: async () => (await core()).catalog,
    parameters: async () => (await core()).parameters,
    doc: async (name) => ({ markdown: (await core()).docs[name] ?? '' }),
    state: async () => { const c = await core(); return { status: c.status, world: c.world } },
    series: async (metrics) => {
      const s = (await core()).series
      if (!metrics?.length) return s
      const pick = (m: Record<string, number[]>) => Object.fromEntries(Object.entries(m).filter(([k]) => metrics.includes(k)))
      return { months: s.months, series: Object.fromEntries(Object.entries(s.series).map(([c, m]) => [c, pick(m)])) as SeriesPayload['series'] }
    },
    attribution: async (lawId): Promise<AttributionPayload> => {
      const e = await effects()
      const law = e.without[lawId]
      if (!law) throw new ApiError('No effect estimate was exported for this law.', 404)
      const actual = e.actual[law.country] ?? {}
      const points = Object.keys(law.values).filter((m) => actual[m]).map((metric) => {
        const a = actual[metric]
        const b = law.values[metric]
        return { metric, months: a.map((_, i) => i), actual: a, without_law: b, effect_final: a[a.length - 1] - b[b.length - 1] }
      })
      return { law_id: lawId, country: law.country, through_month: e.through_month, points }
    },
    runs: async () => [(await core()).summary],
    runEvents: async (_id, after = 0, limit = 5000): Promise<EventsPage> => {
      const pages = (await core()).event_pages
      const out: SimEvent[] = []
      for (let i = pages.findIndex(([, last]) => last > after); i >= 0 && i < pages.length && out.length < limit; i++) {
        for (const ev of await eventsOf(i)) if (ev.id > after && out.length < limit) out.push(ev)
      }
      const last = out[out.length - 1]?.id
      const end = pages[pages.length - 1]?.[1] ?? 0
      return { events: out, next_after: last !== undefined && last < end ? last : null }
    },
    startRun: refuse, pause: refuse, resume: refuse, save: refuse, setSpeed: refuse, setProfile: refuse, loadRun: refuse,
    deleteRun: refuse, startExport: refuse, exportStatus: refuse,
  }
}

export const snapshotApi = createSnapshotApi(readPageBlock)
