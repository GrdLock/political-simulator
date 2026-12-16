import { Cpu } from 'lucide-react'
import { Badge, Popover } from '../components/primitives'
import { useSim } from '../stores/sim'
import { formatTokens, formatUsd } from '../lib/format'
import { cn } from '../lib/cn'

const PROFILE_LABEL: Record<string, string> = { local: 'Local (Ollama)', plan: 'Claude plan', api: 'API', mock: 'Mock (no AI)' }
const STATUS_TEXT: Record<string, string> = { ok: 'Ready', unreachable: 'Not reachable', missing: 'Missing', not_signed_in: 'Not signed in', limit_reached: 'Limit reached', missing_key: 'No API key', error: 'Error', model_missing: 'Model missing', unused: 'Not used', unknown: 'Unknown' }

export function LlmMeter() {
  const llm = useSim((s) => s.status?.llm ?? s.health)
  if (!llm) return <Badge title="No run is active">LLM meter idle</Badge>
  const calls = llm.usage.reduce((a, u) => a + u.calls, 0)
  const tokens = llm.usage.reduce((a, u) => a + u.input_tokens + u.output_tokens, 0)
  const usd = llm.usd_equivalent_total
  return (
    <Popover
      width={420}
      trigger={({ toggle, open }) => (
        <button onClick={toggle} aria-expanded={open} className={cn('flex h-7 items-center gap-2 rounded-lg border border-line px-2.5 text-xs text-ink-2 transition-colors hover:bg-sunken hover:text-ink', open && 'bg-sunken text-ink')}>
          <Cpu size={14} />
          <span className="num"><b className="font-medium text-ink">{calls.toLocaleString('en-US')}</b> calls</span>
          <span className="num">{formatTokens(tokens)} tokens</span>
          {usd > 0 && <span className="num font-medium text-ink">{formatUsd(usd)}</span>}
        </button>
      )}
    >
      <div className="mb-2 flex items-center justify-between">
        <h3 className="text-sm font-semibold">AI usage</h3>
        <Badge tone="accent">{PROFILE_LABEL[llm.profile] ?? llm.profile}</Badge>
      </div>
      {llm.usage.length === 0 ? (
        <p className="py-3 text-sm text-ink-2">{llm.profile === 'mock' ? 'Mock profile: no AI calls are made.' : 'No calls yet.'}</p>
      ) : (
        <table className="num w-full text-xs">
          <thead className="text-left text-ink-3">
            <tr><th className="py-1 font-normal">Model</th><th className="text-right font-normal">Calls</th><th className="text-right font-normal">In</th><th className="text-right font-normal">Out</th>{usd > 0 && <th className="text-right font-normal">USD equiv.</th>}</tr>
          </thead>
          <tbody>
            {llm.usage.map((u) => (
              <tr key={u.model} className="border-t border-line">
                <td className="py-1.5"><div className="text-ink">{u.model}</div><div className="text-2xs text-ink-3">{u.provider}{u.failures ? `, ${u.failures} failed` : ''}</div></td>
                <td className="text-right">{u.calls.toLocaleString('en-US')}</td><td className="text-right">{formatTokens(u.input_tokens)}</td><td className="text-right">{formatTokens(u.output_tokens)}</td>
                {usd > 0 && <td className="text-right">{u.usd_equivalent > 0 ? formatUsd(u.usd_equivalent) : '–'}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <dl className="mt-3 grid grid-cols-2 gap-x-4 gap-y-1 border-t border-line pt-2 text-xs">
        <dt className="text-ink-3">In flight / queued</dt><dd className="num text-right">{llm.in_flight} / {llm.queued}</dd>
        <dt className="text-ink-3">Ollama</dt><dd className="text-right">{STATUS_TEXT[llm.ollama]}</dd>
        <dt className="text-ink-3">Claude app</dt><dd className="text-right">{STATUS_TEXT[llm.claude_cli]}</dd>
        <dt className="text-ink-3">API</dt><dd className="text-right">{STATUS_TEXT[llm.anthropic_api]}</dd>
        {llm.hard_cap > 0 && (<><dt className="text-ink-3">Warn at / cap</dt><dd className="num text-right">{formatUsd(llm.warn_at)} / {formatUsd(llm.hard_cap)}</dd></>)}
      </dl>
      {llm.warnings.length > 0 && <ul className="mt-2 list-disc pl-4 text-xs text-warn">{llm.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
    </Popover>
  )
}
