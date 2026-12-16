import { useId, useState } from 'react'
import { Check } from 'lucide-react'
import { cn } from '../lib/cn'
import { Button, Dialog, Select, SegmentedControl, Slider, Toggle } from '../components/primitives'
import { useSim } from '../stores/sim'
import type { RunConfig } from '../types/contracts'
import { runActions } from './actions'
import { SPEEDS } from './speeds'

const PROFILES: { value: RunConfig['llm_profile']; label: string; text: string }[] = [
  { value: 'local', label: 'Local', text: 'Ollama on this PC. No cost, slower.' },
  { value: 'plan', label: 'Claude plan', text: 'Uses your plan’s limits through the signed-in Claude app.' },
  { value: 'api', label: 'API', text: 'Billed per token with an Anthropic API key.' },
  { value: 'mock', label: 'Mock', text: 'No AI. Scripted decisions for testing.' },
]

const WORLDS: { value: RunConfig['world_mode']; label: string; text: string }[] = [
  { value: 'isolated', label: 'Isolated', text: 'Closed economies with no contact. Everyone in a country belongs to its governing party, with views across its factions. The cleanest side-by-side comparison.' },
  { value: 'connected', label: 'Connected', text: 'The three countries trade with each other and an outside world, people can move between them, and governments can pass trade, immigration and foreign policy laws. People can change party and other parties can win office. Results are no longer independent of each other.' },
]

function WorldChoice({ value, onChange }: { value: RunConfig['world_mode']; onChange: (v: RunConfig['world_mode']) => void }) {
  const id = useId()
  return (
    <fieldset>
      <legend className="mb-1 text-xs text-ink-2">World</legend>
      <div role="radiogroup" aria-labelledby={`${id}-l`} className="grid grid-cols-2 gap-2.5">
        <span id={`${id}-l`} className="sr-only">World</span>
        {WORLDS.map((w) => {
          const on = w.value === value
          return (
            <button
              key={w.value} type="button" role="radio" aria-checked={on} onClick={() => onChange(w.value)}
              className={cn('relative flex flex-col items-start gap-1 rounded-xl border p-3 text-left transition-colors', on ? 'border-accent bg-accent-soft' : 'border-line-strong bg-raised/50 hover:bg-sunken')}
            >
              <span className="flex w-full items-center justify-between text-sm font-medium text-ink">{w.label}{on && <Check size={15} className="text-accent-ink" aria-hidden />}</span>
              <span className="text-xs leading-snug text-ink-2">{w.text}</span>
            </button>
          )
        })}
      </div>
    </fieldset>
  )
}

export function NewRunDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const defaults = useSim((s) => s.meta?.default_config)
  const [cfg, setCfg] = useState<RunConfig | null>(null)
  const [busy, setBusy] = useState(false)
  const [wasOpen, setWasOpen] = useState(false)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open && defaults) setCfg({ ...defaults })
  }
  if (!cfg) return null
  const set = <K extends keyof RunConfig>(k: K, v: RunConfig[K]) => setCfg({ ...cfg, [k]: v })
  const profile = PROFILES.find((p) => p.value === cfg.llm_profile)
  return (
    <Dialog
      open={open} onClose={onClose} title="New run" width={640}
      footer={<>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={busy} onClick={async () => { setBusy(true); const ok = await runActions.start(cfg); setBusy(false); if (ok) onClose() }}>Start run</Button>
      </>}
    >
      <div className="grid gap-5">
        <WorldChoice value={cfg.world_mode} onChange={(v) => setCfg({ ...cfg, world_mode: v, open_mode: v === 'connected' ? false : cfg.open_mode })} />
        <div className="grid grid-cols-[1fr_auto] items-end gap-2">
          <label className="block text-xs text-ink-2">Seed
            <input type="number" value={cfg.seed} onChange={(e) => set('seed', Number(e.target.value) || 0)} className="num mt-1 h-8 w-full rounded-lg border border-line-strong bg-raised/70 px-2.5 text-sm text-ink" />
          </label>
          <Button onClick={() => set('seed', Math.floor(Math.random() * 100000))}>Random</Button>
        </div>
        <label className="block text-xs text-ink-2">Label (optional)
          <input value={cfg.label} placeholder="For example, baseline check" onChange={(e) => set('label', e.target.value)} className="mt-1 h-8 w-full rounded-lg border border-line-strong bg-raised/70 px-2.5 text-sm text-ink placeholder:text-ink-3" />
        </label>
        <Slider label="Years to simulate" value={cfg.years} min={1} max={50} onChange={(v) => set('years', v)} display={`${cfg.years} years`} />
        <label className="block text-xs text-ink-2">Pace
          <Select className="mt-1 w-full" value={cfg.minutes_per_year} onChange={(e) => set('minutes_per_year', Number(e.target.value))}>
            {SPEEDS.map((s) => <option key={s.value} value={s.value}>{s.value === 0 ? 'Max speed (no pacing)' : `${s.label} minutes per simulated year`}</option>)}
          </Select>
        </label>
        <div>
          <div className="mb-1 text-xs text-ink-2">AI model profile</div>
          <SegmentedControl label="AI model profile" options={PROFILES.map((p) => ({ value: p.value, label: p.label }))} value={cfg.llm_profile} onChange={(v) => set('llm_profile', v)} />
          <p className="mt-2 text-xs text-ink-2">{profile?.text}</p>
        </div>
        <div className="grid gap-1">
          <Toggle checked={cfg.security_events} onChange={(v) => set('security_events', v)} label="Security events: war, terrorism, cyberattacks and civil unrest" />
          <Toggle checked={cfg.world_mode === 'connected' ? false : cfg.open_mode} disabled={cfg.world_mode === 'connected'} onChange={(v) => set('open_mode', v)} label="Open mode: other parties exist and can win elections" />
          {cfg.world_mode === 'connected' && <p className="text-xs text-ink-3">Not needed in a connected world, where other parties already exist and can win office.</p>}
        </div>
      </div>
    </Dialog>
  )
}
