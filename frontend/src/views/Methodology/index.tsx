import { useEffect, useMemo, useState } from 'react'
import { Search } from 'lucide-react'
import { Badge, Card, EmptyState, ErrorState, PageHeader, Skeleton, WeightsEditor } from '../../components'
import { api } from '../../api'
import { useSim } from '../../stores/sim'
import { useConnected, useVisibleMeta } from '../../hooks'
import { INPUT_CLASS, sentence } from '../Pulse/common'
import { Markdown } from './markdown'
import type { ParameterGroup, Parameter } from '../../types/contracts'

function useLoad<T>(load: () => Promise<T>, deps: unknown[] = []) {
  const [state, setState] = useState<{ data?: T; error?: string; loading: boolean }>({ loading: true })
  const [n, setN] = useState(0)
  useEffect(() => {
    let live = true
    setState((s) => ({ ...s, loading: true, error: undefined }))
    load().then((data) => live && setState({ data, loading: false }), (e: unknown) => live && setState({ loading: false, error: e instanceof Error ? e.message : String(e) }))
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, n])
  return { ...state, retry: () => setN((x) => x + 1) }
}

export default function MethodologyView() {
  const connected = useConnected()
  const sensitivity = useSim((s) => s.world?.run_config.sensitivity ?? s.meta?.default_config.sensitivity ?? 'none')
  return (
    <>
      <PageHeader title="Methodology" description="How scores and outcomes are computed, and where every engine parameter comes from." />
      <div className="grid gap-4 px-5 pb-6 pt-4">
        <Card bodyClassName="text-sm">
          <p><strong>The AI picks policies. The model computes outcomes.</strong> Language models write and vote on bills, and their output is compiled into lever changes. Only those lever changes reach the outcome engine, which calculates every metric with fixed equations. No model output sets a metric directly.</p>
        </Card>
        <div className="grid grid-cols-[minmax(0,7fr)_minmax(0,5fr)] gap-4">
          <Doc />
          <div className="grid gap-4 self-start">
            <Scoring />
            {connected && <ConnectedNote />}
            <Card title="Weights and presets" subtitle="Weights only re-weight stored metrics. They never change what the engine computes." bodyClassName="grid gap-3">
              <WeightsEditor />
            </Card>
            <Card title="Sensitivity mode" bodyClassName="grid gap-2 text-sm">
              <p>Every parameter has a value and a plausible range (low and high). Sensitivity mode runs the same simulation with every parameter set to its low bound, or to its high bound, to show how much results depend on the parameter choices.</p>
              <p className="text-ink-2">Current run setting: <Badge tone={sensitivity === 'none' ? 'neutral' : 'accent'}>{sensitivity === 'none' ? 'Off, using values' : `Using ${sensitivity} bounds`}</Badge></p>
            </Card>
          </div>
        </div>
        <Parameters />
      </div>
    </>
  )
}

function Doc() {
  const { data, error, loading, retry } = useLoad(() => api.doc('methodology'))
  return (
    <Card title="Methodology document" className="self-start" bodyClassName="max-h-[760px] overflow-y-auto scroll-thin">
      {loading && <div className="grid gap-2"><Skeleton className="h-6 w-1/2" /><Skeleton /><Skeleton /><Skeleton className="w-2/3" /></div>}
      {error && <ErrorState title="Could not load the document" message={error} onRetry={retry} />}
      {data && (data.markdown.trim() ? <Markdown source={data.markdown} /> : <EmptyState title="The document is empty" />)}
    </Card>
  )
}

function Scoring() {
  const metrics = useVisibleMeta().metrics
  const scored = metrics.filter((m) => m.scored).length
  return (
    <Card title="Scoring formula" bodyClassName="grid gap-2 text-sm">
      <ol className="ml-5 grid list-decimal gap-1.5">
        <li>Each scored metric is normalized: <code className="rounded bg-sunken px-1 py-0.5 font-mono text-xs">100 + 100 × tanh(sign × (value − baseline) / scale)</code>. The starting value scores 100 and scores stay between 0 and 200.</li>
        <li>A category score is the equal-weighted mean of its normalized metrics ({scored} scored metrics in total).</li>
        <li>The overall score is the weighted mean of category scores. Weights are renormalized, so they need not add to one.</li>
      </ol>
      <p className="text-xs text-ink-3">Sign is +1 when higher is better and −1 when lower is better. Context metrics are shown but not scored.</p>
    </Card>
  )
}

function ConnectedNote() {
  return (
    <Card title="Connected world" bodyClassName="grid gap-2 text-sm">
      <p>In a connected run the three countries start identical but trade with each other and with an outside world, people can move between them, and governments can pass trade, immigration and foreign policy laws.</p>
      <p>Because a law in one country can change conditions in another, results in this mode are no longer three independent experiments. Connected-only metrics are context metrics and never enter a score.</p>
    </Card>
  )
}

function RangeBar({ p }: { p: Parameter }) {
  const span = p.high - p.low
  const pos = span > 0 ? Math.min(100, Math.max(0, ((p.value - p.low) / span) * 100)) : 50
  return (
    <div className="flex items-center gap-2" role="img" aria-label={`Value ${p.value}, range ${p.low} to ${p.high}`}>
      <span className="num w-12 shrink-0 text-right text-2xs text-ink-3">{fmt(p.low)}</span>
      <span className="relative h-1.5 w-24 shrink-0 rounded-full bg-line-strong">
        <span className="absolute top-1/2 h-3 w-1.5 -translate-x-1/2 -translate-y-1/2 rounded-sm bg-accent" style={{ left: `${pos}%` }} />
      </span>
      <span className="num w-12 shrink-0 text-2xs text-ink-3">{fmt(p.high)}</span>
    </div>
  )
}
const fmt = (v: number) => (Number.isFinite(v) ? (Math.abs(v) >= 1000 ? v.toLocaleString('en-US', { maximumFractionDigits: 0 }) : String(Number(v.toPrecision(4)))) : '–')

function Parameters() {
  const connected = useConnected()
  const { data: all, error, loading, retry } = useLoad(() => api.parameters())
  const data = useMemo(() => (connected ? all : all?.filter((g) => g.module !== 'external')), [all, connected])
  const [q, setQ] = useState('')
  const [mod, setMod] = useState('all')
  const groups = useMemo<ParameterGroup[]>(() => {
    const s = q.trim().toLowerCase()
    return (data ?? []).filter((g) => mod === 'all' || g.module === mod).map((g) => ({ module: g.module, parameters: g.parameters.filter((p) => !s || [p.id, p.unit, p.source, p.notes, g.module].some((t) => t.toLowerCase().includes(s))) })).filter((g) => g.parameters.length)
  }, [data, q, mod])
  const total = (data ?? []).reduce((a, g) => a + g.parameters.length, 0)
  return (
    <Card title="Engine parameters" subtitle={data ? `${total} parameters in ${data.length} modules. The bar shows where the value sits inside its low to high range.` : undefined} bodyClassName="grid gap-3">
      {loading && <div className="grid gap-2"><Skeleton className="h-8" /><Skeleton className="h-8" /><Skeleton className="h-8" /></div>}
      {error && <ErrorState title="Could not load parameters" message={error} onRetry={retry} />}
      {data && (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <label className="relative block w-72"><Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" /><input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search parameters" aria-label="Search parameters" className={INPUT_CLASS} /></label>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Module">
              {['all', ...data.map((g) => g.module)].map((m) => (
                <button key={m} aria-pressed={mod === m} onClick={() => setMod(m)} className={`rounded-full border px-2.5 py-0.5 text-xs transition-colors ${mod === m ? 'border-accent bg-accent-soft text-ink' : 'border-line text-ink-3 hover:text-ink'}`}>{m === 'all' ? 'All modules' : sentence(m)}</button>
              ))}
            </div>
          </div>
          {groups.length === 0 ? <EmptyState title="No parameters match" className="py-6" /> : groups.map((g) => (
            <div key={g.module}>
              <h3 className="mb-1 text-sm font-semibold">{sentence(g.module)}</h3>
              <table className="w-full table-fixed text-left text-sm">
                <thead className="text-xs text-ink-3"><tr><th className="w-[22%] pb-1 font-normal">Parameter</th><th className="w-[8%] pb-1 text-right font-normal">Value</th><th className="w-[22%] pb-1 pl-4 font-normal">Low to high</th><th className="w-[12%] pb-1 font-normal">Unit</th><th className="w-[16%] pb-1 font-normal">Source</th><th className="pb-1 font-normal">Notes</th></tr></thead>
                <tbody>
                  {g.parameters.map((p) => (
                    <tr key={p.id} className="border-t border-line align-top">
                      <td className="break-words py-1.5 pr-2 font-mono text-xs">{p.id}</td>
                      <td className="num py-1.5 text-right font-medium">{fmt(p.value)}</td>
                      <td className="py-1.5 pl-4"><RangeBar p={p} /></td>
                      <td className="break-words py-1.5 pr-2 text-xs text-ink-2">{p.unit || '–'}</td>
                      <td className="break-words py-1.5 pr-2 text-xs text-ink-2">{p.source}</td>
                      <td className="break-words py-1.5 text-xs text-ink-2">{p.notes || '–'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </>
      )}
    </Card>
  )
}
