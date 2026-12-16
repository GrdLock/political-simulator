import { useState } from 'react'
import { Download, FolderOpen, Save, Trash2 } from 'lucide-react'
import { api } from '../api'
import { Badge, Button, CountryGlyph, EmptyState, Popover, Skeleton } from '../components/primitives'
import { COUNTRY_IDS } from '../lib/countries'
import { formatScore } from '../lib/format'
import type { RunSummary } from '../types/contracts'
import { useSim } from '../stores/sim'
import { runActions } from './actions'
import { exportRun, useExport } from './exportRun'

export function RunsMenu() {
  const [runs, setRuns] = useState<RunSummary[] | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const current = useSim((s) => s.status?.run_id)
  const running = useSim((s) => s.status?.state === 'running')
  const exporting = useExport((s) => s.runId)
  const percent = useExport((s) => s.percent)
  const refresh = () => api.runs().then((r) => { setRuns(r); setErr(null) }).catch((e: Error) => setErr(e.message))
  return (
    <div className="flex items-center gap-1.5">
      <Button size="sm" onClick={() => runActions.save()} disabled={!current} title="Save the current run"><Save size={14} />Save</Button>
      <Button
        size="sm" disabled={!current || running || !!exporting} onClick={() => current && void exportRun(current)}
        title={running ? 'Pause the run to export it' : 'Export this run as one HTML file that anyone can open in a browser'}
      >
        <Download size={14} />{exporting ? <span className="num" role="status">Exporting {percent}%</span> : 'Export'}
      </Button>
      <Popover
        width={440}
        trigger={({ toggle }) => (
          <Button size="sm" onClick={() => { toggle(); void refresh() }}><FolderOpen size={14} />Load</Button>
        )}
      >
        <h3 className="mb-2 text-sm font-semibold">Saved runs</h3>
        {err && <p className="text-sm text-bad">{err}</p>}
        {!runs && !err && <div className="grid gap-2"><Skeleton className="h-10" /><Skeleton className="h-10" /></div>}
        {runs && runs.length === 0 && <EmptyState title="No saved runs" description="Use Save to keep the current run." className="py-6" />}
        <ul className="scroll-thin max-h-72 divide-y divide-line overflow-y-auto">
          {runs?.map((r) => (
            <li key={r.run_id} className="flex items-center gap-2 py-2">
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm text-ink">{r.label || `Seed ${r.seed}`}{r.run_id === current && <span className="ml-1.5 text-2xs text-accent-ink">current</span>}{r.world_mode === 'connected' && <Badge tone="accent" className="ml-1.5 align-middle">Connected world</Badge>}</div>
                <div className="num text-xs text-ink-3">Seed {r.seed}, month {r.month} of {r.total_months}, {r.state}{r.open_mode ? ', open mode' : ''}</div>
                <div className="num mt-0.5 flex gap-3 text-xs text-ink-2">
                  {COUNTRY_IDS.map((c) => <span key={c} className="inline-flex items-center gap-1"><CountryGlyph country={c} size={8} />{formatScore(r.overall[c] ?? NaN)}</span>)}
                </div>
              </div>
              <Button size="sm" onClick={async () => { await runActions.load(r.run_id) }}>Load</Button>
              <Button size="sm" variant="ghost" disabled={!!exporting || (running && r.run_id === current)} aria-label={`Export ${r.label || r.run_id}`} title="Export as an HTML file" onClick={() => void exportRun(r.run_id)}><Download size={14} /></Button>
              <Button size="sm" variant="ghost" aria-label={`Delete ${r.label}`} onClick={async () => { await runActions.remove(r.run_id); void refresh() }}><Trash2 size={14} /></Button>
            </li>
          ))}
        </ul>
      </Popover>
    </div>
  )
}
