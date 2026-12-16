import { useState, type ReactNode } from 'react'
import { Hourglass, Moon, Pause, Play, Plus, Sun, Turtle } from 'lucide-react'
import { Badge, Button, Tooltip } from '../components/primitives'
import { isMock, isSnapshot } from '../api'
import { useSim, type Connection } from '../stores/sim'
import { usePrefs } from '../stores/prefs'
import { calendarOf, monthLabel } from '../lib/time'
import { cn } from '../lib/cn'
import { SNAPSHOT_NOTE } from '../snapshot/api'
import { runActions } from './actions'
import { YearRuler } from './YearRuler'
import { SpeedDial } from './SpeedDial'
import { LlmMeter } from './LlmMeter'
import { RunsMenu } from './RunsMenu'
import { NewRunDialog } from './NewRunDialog'

const CONN: Record<Connection, { label: string; dot: string }> = {
  live: { label: 'Live', dot: 'bg-good' },
  snapshot: { label: 'Saved snapshot', dot: 'bg-accent' },
  demo: { label: 'Demo feed', dot: 'bg-accent' },
  connecting: { label: 'Connecting', dot: 'bg-warn pulse-dot' },
  reconnecting: { label: 'Reconnecting', dot: 'bg-warn pulse-dot' },
  offline: { label: 'Offline', dot: 'bg-bad' },
}

const STATE_LABEL: Record<string, string> = { idle: 'No run', running: 'Running', paused: 'Paused', holding: 'On hold', finished: 'Finished', error: 'Error' }

/** Buttons that change runs. Shown but switched off in an exported page, so it looks the same as the app. */
function RunControls({ className, children }: { className: string; children: ReactNode }) {
  return <fieldset disabled={isSnapshot} title={isSnapshot ? SNAPSHOT_NOTE : undefined} className={cn('m-0 border-0 p-0', className)}>{children}</fieldset>
}

export function CommandBar() {
  const status = useSim((s) => s.status)
  const world = useSim((s) => s.world)
  const connection = useSim((s) => s.connection)
  const meta = useSim((s) => s.meta)
  const theme = usePrefs((s) => s.theme)
  const toggleTheme = usePrefs((s) => s.toggleTheme)
  const [newRun, setNewRun] = useState(false)

  const state = status?.state ?? 'idle'
  const startYear = world?.run_config.start_year ?? meta?.default_config.start_year ?? 2025
  const month = status?.month ?? world?.month ?? 0
  const total = status?.total_months ?? (world?.run_config.years ?? 20) * 12
  const cal = calendarOf(month, startYear)
  const years = Math.round(total / 12)
  const conn = CONN[connection]
  const waiting = status?.waiting_on ?? []
  const behind = status?.behind_seconds ?? 0

  return (
    <header className="sticky top-0 z-30 border-b border-line bg-[var(--bg)]/80 backdrop-blur-xl">
      <div aria-hidden className="triband h-[3px] w-full" />
      <div className="flex items-center gap-4 px-5 pt-2.5">
        <div className="shrink-0">
          <div className="num font-mono text-xl font-medium leading-6 tracking-tight text-ink" aria-label="Simulated date">{state === 'idle' ? '——' : monthLabel(month, startYear)}</div>
          <div className="text-xs text-ink-2">{state === 'idle' ? 'No run in progress' : cal.baseline ? 'Baseline' : `Year ${cal.yearIndex} of ${years}`}</div>
        </div>
        <div className="min-w-[160px] max-w-[460px] flex-1"><YearRuler month={state === 'idle' ? 0 : month} total={total} monthProgress={status?.month_progress ?? 0} startYear={startYear} /></div>
        <RunControls className="flex shrink-0 items-center gap-2">
          {state === 'running' && <Button variant="secondary" onClick={() => runActions.pause()}><Pause size={15} />Pause</Button>}
          {(state === 'paused' || state === 'holding') && <Button variant="primary" onClick={() => runActions.resume()}><Play size={15} />Resume</Button>}
          {(state === 'idle' || state === 'finished' || state === 'error') && <Button variant="primary" onClick={() => setNewRun(true)}><Play size={15} />Start run</Button>}
          {(state === 'running' || state === 'paused' || state === 'holding') && <Button onClick={() => setNewRun(true)} title="Start a new run"><Plus size={15} />New</Button>}
        </RunControls>
        <RunControls className="ml-auto shrink-0"><SpeedDial /></RunControls>
        <RunControls className="shrink-0"><RunsMenu /></RunControls>
      </div>
      <div className="flex items-center gap-3 whitespace-nowrap px-5 pb-2 pt-2 text-xs">
        <Badge tone={state === 'running' ? 'good' : state === 'holding' || state === 'error' ? 'warn' : 'neutral'}>{STATE_LABEL[state]}</Badge>
        {status?.run_id && <span className="num text-ink-2">Seed <b className="font-medium text-ink">{status.seed}</b></span>}
        {status?.run_id && status.world_mode !== 'connected' && <Badge tone={status.open_mode ? 'accent' : 'neutral'} title={status.open_mode ? 'Any party can win elections; countries keep their starting label.' : 'Party control is locked; factions compete inside each party.'}>{status.open_mode ? 'Open mode' : 'Locked parties'}</Badge>}
        {status?.run_id && status.world_mode === 'connected' && <Badge tone="accent" title="Trade, migration and an outside world link the three countries. Results are not independent of each other.">Connected world</Badge>}
        {isMock && <Badge tone="warn" title="This is generated sample data, not a real run.">Demo data</Badge>}
        <LlmMeter />
        {waiting.length > 0 && (
          <span className="inline-flex min-w-0 flex-1 items-center gap-1.5 text-ink-2"><Hourglass size={13} className="shrink-0" /><span className="truncate">Waiting on {waiting.join(', ')}</span></span>
        )}
        {behind > 15 && state === 'running' && (
          <Tooltip content="The simulation is slower than the pace you set. Pick a slower pace or switch to a faster model profile."><span><Badge tone="warn"><Turtle size={12} />Behind pace by {Math.round(behind)}s</Badge></span></Tooltip>
        )}
        <div className="ml-auto flex shrink-0 items-center gap-3 pl-2">
          <span className="inline-flex items-center gap-1.5 text-ink-2" role="status"><span className={cn('h-2 w-2 rounded-full', conn.dot)} />{conn.label}</span>
          <Button variant="ghost" size="sm" onClick={toggleTheme} aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'} title="Toggle theme">{theme === 'dark' ? <Sun size={15} /> : <Moon size={15} />}</Button>
        </div>
      </div>
      <NewRunDialog open={newRun} onClose={() => setNewRun(false)} />
    </header>
  )
}
