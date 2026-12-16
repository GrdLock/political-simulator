import { AlertTriangle, PauseCircle, ServerCrash, WifiOff } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '../components/primitives'
import { useSim } from '../stores/sim'
import { runActions } from './actions'
import { cn } from '../lib/cn'

function Banner({ tone, icon, title, children, actions }: { tone: 'warn' | 'bad'; icon: ReactNode; title: string; children?: ReactNode; actions?: ReactNode }) {
  return (
    <div role="alert" className={cn('mx-5 mt-3 flex items-center gap-3 rounded-xl border px-4 py-2.5 text-sm', tone === 'warn' ? 'border-warn/40 bg-warn/10' : 'border-bad/40 bg-bad/10')}>
      <span className={tone === 'warn' ? 'text-warn' : 'text-bad'}>{icon}</span>
      <div className="min-w-0 flex-1"><div className="font-medium text-ink">{title}</div>{children && <div className="text-ink-2">{children}</div>}</div>
      <div className="flex shrink-0 gap-2">{actions}</div>
    </div>
  )
}

/** Holding / error / Ollama / connection banners. All copy is neutral and says what to do next. */
export function Banners() {
  const status = useSim((s) => s.status)
  const connection = useSim((s) => s.connection)
  const metaError = useSim((s) => s.metaError)
  const feedError = useSim((s) => s.feed.error)
  const llm = useSim((s) => s.status?.llm)
  const state = status?.state
  const usesOllama = llm && llm.profile !== 'mock' && llm.ollama !== 'unused'
  return (
    <>
      {connection === 'offline' && <Banner tone="bad" icon={<WifiOff size={18} />} title="Cannot reach the PolSim server">{metaError ?? 'Check that the backend is running. The app keeps retrying.'}</Banner>}
      {state === 'holding' && (
        <Banner
          tone="warn" icon={<PauseCircle size={18} />} title="The run is on hold" 
          actions={<>
            {status?.llm?.profile !== 'local' && <Button onClick={() => runActions.switchToLocalAndResume()}>Switch to Local and resume</Button>}
            <Button variant="primary" onClick={() => runActions.resume()}>Resume</Button>
          </>}
        >
          {status?.hold_reason || 'The run is waiting for you.'}
        </Banner>
      )}
      {state === 'error' && <Banner tone="bad" icon={<ServerCrash size={18} />} title="The run stopped with an error">{feedError ?? status?.hold_reason ?? 'Check the server log.'}</Banner>}
      {usesOllama && llm.ollama === 'unreachable' && state !== 'holding' && (
        <Banner tone="warn" icon={<AlertTriangle size={18} />} title="Ollama is not reachable on this PC" actions={state === 'running' ? <Button onClick={() => runActions.pause()}>Pause run</Button> : undefined}>
          Local model calls are failing and falling back to simple rules. Start Ollama, or pause and switch the model profile.
        </Banner>
      )}
      {usesOllama && llm.ollama === 'model_missing' && <Banner tone="warn" icon={<AlertTriangle size={18} />} title="The local model is not installed">Pull the configured model in Ollama, then resume.</Banner>}
    </>
  )
}
