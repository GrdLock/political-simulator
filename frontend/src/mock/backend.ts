import metaJson from './fixtures/meta.json'
import catalogJson from './fixtures/catalog.json'
import docsJson from './fixtures/docs.json'
import type {
  LLMStatus,
  MetaPayload,
  ModelUsage,
  PolicyCatalogEntry,
  RunConfig,
  RunStatus,
  RunSummary,
  SeriesPayload,
  SimEvent,
  StatePayload,
  WorldState,
} from '../types/contracts'
import { applyEvents, emptySeries } from '../stores/reducer'
import { useSim } from '../stores/sim'
import { calendarOf } from '../lib/time'
import { categoryScores, overallScore } from '../lib/score'
import { COUNTRY_IDS } from '../lib/countries'
import { generateRun, type GeneratedRun } from './generator'

export const meta = metaJson as unknown as MetaPayload
export const catalog = catalogJson as unknown as PolicyCatalogEntry[]
export const docs = docsJson as { constitution: string }

/** Demo time is this many times faster than the real pace the speed dial shows. */
export const DEMO_SPEED_FACTOR = 30
const TICK_MS = 200
const HOLD_MONTH = 150

const PRICING: Record<string, { input: number; output: number }> = { 'claude-sonnet-5-5': { input: 2, output: 10 }, 'claude-haiku-5-5': { input: 0.1, output: 0.5 } }

interface Held {
  config: RunConfig
  run: GeneratedRun
}

class MockBackend {
  config: RunConfig = { ...meta.default_config, llm_profile: 'plan', label: 'Demo run' }
  run: GeneratedRun | null = null
  runId: string | null = null
  state: RunStatus['state'] = 'idle'
  holdReason = ''
  cursor = 0
  progress = 0
  world: WorldState | null = null
  series: SeriesPayload = emptySeries()
  usage: Record<string, ModelUsage> = {}
  timer: ReturnType<typeof setInterval> | undefined
  holdDone = false
  saved: RunSummary[] = []
  cache = new Map<string, Held>()
  seeded = false

  get totalMonths() {
    return this.run?.totalMonths ?? this.config.years * 12
  }

  private apply(events: SimEvent[]) {
    const r = applyEvents(this.world, this.series, events)
    this.world = r.world
    this.series = r.series
  }

  /** Generate a run and silently fast-forward `preplay` months. */
  begin(config: RunConfig, preplay = 0, state: RunStatus['state'] = 'running', runId?: string) {
    this.stop()
    this.config = { ...(config as RunConfig) }
    this.run = generateRun(meta, catalog, config)
    this.runId = runId ?? `demo-${config.seed}-${Date.now().toString(36)}`
    this.world = null
    this.series = emptySeries()
    this.usage = {}
    this.cursor = 0
    this.progress = 0
    this.holdDone = false
    this.holdReason = ''
    this.apply(this.run.byMonth[0])
    for (let m = 1; m <= Math.min(preplay, this.totalMonths); m++) {
      this.apply(this.run.byMonth[m])
      this.cursor = m
      this.accrueUsage()
    }
    const w = this.world as WorldState | null
    if (w) this.world = { ...w, run_id: this.runId }
    this.state = this.cursor >= this.totalMonths ? 'finished' : state
    if (this.state === 'running') this.startTimer()
  }

  private startTimer() {
    clearInterval(this.timer)
    this.timer = setInterval(() => this.tick(), TICK_MS)
  }

  stop() {
    clearInterval(this.timer)
    this.timer = undefined
  }

  private monthMs() {
    const mpy = this.config.minutes_per_year
    return mpy <= 0 ? 60 : ((mpy * 60) / 12 / DEMO_SPEED_FACTOR) * 1000
  }

  private tick() {
    if (this.state !== 'running' || !this.run) return
    this.progress += TICK_MS / this.monthMs()
    if (this.progress >= 1) {
      this.progress = 0
      const next = this.cursor + 1
      if (next > this.totalMonths) return
      if (this.config.llm_profile === 'plan' && next === HOLD_MONTH && !this.holdDone) {
        this.holdDone = true
        this.state = 'holding'
        this.holdReason = 'Your Claude plan limit was reached. Switch to Local to continue now, or resume after the limit resets.'
        this.publishStatus()
        return
      }
      const events = this.run.byMonth[next]
      this.cursor = next
      this.apply(events)
      this.accrueUsage()
      if (next >= this.totalMonths) {
        this.state = 'finished'
        this.stop()
      }
      useSim.getState().pushEvents(events)
    }
    this.publishStatus()
  }

  private accrueUsage() {
    const p = this.config.llm_profile
    if (p === 'mock') return
    const add = (model: string, provider: string, calls: number, inT: number, outT: number) => {
      const u = (this.usage[model] ??= { model, provider, calls: 0, failures: 0, input_tokens: 0, cached_input_tokens: 0, output_tokens: 0, usd_equivalent: 0 })
      u.calls += calls
      u.input_tokens += inT
      u.output_tokens += outT
      u.cached_input_tokens += Math.round(inT * 0.6)
      if (provider !== 'ollama') u.usd_equivalent = (u.input_tokens * PRICING[model].input + u.output_tokens * PRICING[model].output) / 1e6
      if (this.cursor % 17 === 0) u.failures += 1
    }
    add('qwen3.5:9b', 'ollama', p === 'local' ? 230 : 140, p === 'local' ? 93_000 : 38_000, p === 'local' ? 32_000 : 12_000)
    if (p !== 'local') {
      const prov = p === 'api' ? 'anthropic' : 'claude_cli'
      add('claude-haiku-5-5', prov, 80, 26_000, 7_000)
      add('claude-sonnet-5-5', prov, 22, 60_000, 20_000)
    }
  }

  llm(): LLMStatus {
    const p = this.config.llm_profile
    const usage = Object.values(this.usage).map((u) => ({ ...u }))
    return {
      profile: p,
      claude_cli: p === 'plan' ? (this.state === 'holding' ? 'limit_reached' : 'ok') : 'unused',
      anthropic_api: p === 'api' ? 'ok' : 'unused',
      ollama: p === 'mock' ? 'unused' : p === 'local' && this.cursor >= 20 && this.cursor < 23 ? 'unreachable' : 'ok',
      usage,
      usd_equivalent_total: usage.reduce((a, u) => a + u.usd_equivalent, 0),
      warn_at: 50,
      hard_cap: 75,
      in_flight: this.state === 'running' ? 1 + (this.cursor % 3) : 0,
      queued: this.state === 'running' ? this.cursor % 5 : 0,
      warnings: [],
    }
  }

  status(): RunStatus {
    const cal = calendarOf(this.cursor, this.config.start_year)
    const running = this.state === 'running'
    return {
      run_id: this.runId, state: this.state, hold_reason: this.state === 'holding' ? this.holdReason : '', month: this.cursor,
      sim_date: this.world?.sim_date ?? `${cal.year}-${String(cal.moy).padStart(2, '0')}-01`, total_months: this.totalMonths,
      minutes_per_year: this.config.minutes_per_year, month_progress: this.progress,
      waiting_on: running ? [['Country R: drafting bills', 'Country D: committee debate', 'Country L: citizen town hall'][this.cursor % 3]] : [],
      behind_seconds: running && this.cursor % 9 === 0 ? 38 : 0, seed: this.config.seed, open_mode: this.config.open_mode, world_mode: this.config.world_mode, llm: this.runId ? this.llm() : null,
    }
  }

  idleStatus(): RunStatus {
    return { ...this.status(), run_id: null, state: 'idle', llm: null, month: 0 }
  }

  publishStatus() {
    useSim.getState().setStatus(this.runId ? this.status() : this.idleStatus())
  }

  snapshot(): StatePayload {
    return { status: this.runId ? this.status() : this.idleStatus(), world: this.world }
  }

  pause() {
    if (this.state === 'running') this.state = 'paused'
    this.stop()
    this.publishStatus()
    return this.status()
  }

  resume() {
    if (this.state === 'paused' || this.state === 'holding') {
      this.state = 'running'
      this.holdReason = ''
      if (this.cursor + 1 === HOLD_MONTH) this.holdDone = true
      this.startTimer()
    }
    this.publishStatus()
    return this.status()
  }

  save() {
    if (!this.runId) return this.status()
    const existing = this.saved.findIndex((r) => r.run_id === this.runId)
    const summary = this.summary(this.runId, this.config, this.cursor, this.state, this.series)
    if (existing >= 0) this.saved[existing] = summary
    else this.saved.unshift(summary)
    this.cache.set(this.runId, { config: this.config, run: this.run! })
    return this.status()
  }

  setSpeed(mpy: number) {
    this.config = { ...this.config, minutes_per_year: mpy }
    this.publishStatus()
    return this.status()
  }

  setProfile(p: RunConfig['llm_profile']) {
    this.config = { ...this.config, llm_profile: p }
    this.publishStatus()
    return this.status()
  }

  summary(runId: string, config: RunConfig, month: number, state: string, series: SeriesPayload): RunSummary {
    const weights = meta.presets[0].weights
    const idx = series.months.indexOf(month)
    const overall: Record<string, number> = {}
    for (const c of COUNTRY_IDS) {
      const vals: Record<string, number> = {}
      for (const [k, arr] of Object.entries(series.series[c] ?? {})) vals[k] = arr[idx]
      overall[c] = overallScore(categoryScores(vals, meta.metrics, meta.metric_baselines), weights)
    }
    return {
      run_id: runId, label: config.label || `Seed ${config.seed}`, created_at: new Date(Date.UTC(2026, 5, 1) + config.seed * 86_400_000).toISOString(), seed: config.seed,
      month, total_months: config.years * 12, state, open_mode: config.open_mode, world_mode: config.world_mode, governance: config.governance, llm_profile: config.llm_profile, overall,
    }
  }

  /** Two finished sample runs so Replay and load menus have content. */
  ensureSeeded() {
    if (this.seeded) return
    this.seeded = true
    for (const [seed, label, open, wm] of [[7, 'Seed 7 baseline', false, 'isolated'], [11, 'Seed 11 open mode', true, 'isolated'], [13, 'Seed 13 connected world', false, 'connected']] as const) {
      const config: RunConfig = { ...meta.default_config, seed, label, open_mode: open, world_mode: wm, llm_profile: 'local', years: 20 }
      const run = generateRun(meta, catalog, config)
      let w: WorldState | null = null
      let s = emptySeries()
      for (const b of run.byMonth) ({ world: w, series: s } = applyEvents(w, s, b))
      const id = `demo-sample-${seed}`
      this.cache.set(id, { config, run })
      this.saved.push(this.summary(id, config, run.totalMonths, 'finished', s))
    }
  }

  held(runId: string): Held | undefined {
    if (runId === this.runId && this.run) return { config: this.config, run: this.run }
    this.ensureSeeded()
    return this.cache.get(runId)
  }
}

export const backend = new MockBackend()
