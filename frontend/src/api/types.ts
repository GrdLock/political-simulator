import type {
  AttributionPayload,
  EventsPage,
  LLMStatus,
  MetaPayload,
  ParameterGroup,
  PolicyCatalogEntry,
  RunConfig,
  RunStatus,
  RunSummary,
  SeriesPayload,
  StatePayload,
} from '../types/contracts'

export type LlmProfile = RunConfig['llm_profile']

/** Everything the UI needs from the backend. `http.ts` talks to FastAPI, `mock/api.ts` fakes it. */
export interface Api {
  health(): Promise<{ status: string; llm: LLMStatus }>
  meta(): Promise<MetaPayload>
  catalog(): Promise<PolicyCatalogEntry[]>
  parameters(): Promise<ParameterGroup[]>
  doc(name: 'methodology' | 'constitution'): Promise<{ markdown: string }>
  state(): Promise<StatePayload>
  series(metrics?: string[]): Promise<SeriesPayload>
  attribution(lawId: string): Promise<AttributionPayload>
  startRun(config: RunConfig): Promise<RunStatus>
  pause(): Promise<RunStatus>
  resume(): Promise<RunStatus>
  save(): Promise<RunStatus>
  setSpeed(minutesPerYear: number): Promise<RunStatus>
  setProfile(profile: LlmProfile): Promise<RunStatus>
  runs(): Promise<RunSummary[]>
  loadRun(runId: string): Promise<StatePayload>
  deleteRun(runId: string): Promise<{ ok: boolean }>
  runEvents(runId: string, after?: number, limit?: number): Promise<EventsPage>
}

export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}
