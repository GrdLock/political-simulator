import { create } from 'zustand'
import { api } from '../api'
import { useToasts } from '../stores/toasts'

/** The export in progress, if any. One at a time, as on the server. */
export const useExport = create<{ runId: string | null; percent: number }>(() => ({ runId: null, percent: 0 }))

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms))

/** Builds the run's HTML file on the server, then downloads it. */
export async function exportRun(runId: string): Promise<void> {
  if (useExport.getState().runId) return
  const { push } = useToasts.getState()
  useExport.setState({ runId, percent: 0 })
  push('Building the file. A long run can take a few minutes; you can keep using the app.', 'info')
  try {
    let st = await api.startExport(runId)
    while (st.state === 'building') {
      useExport.setState({ percent: Math.round(st.progress * 100) })
      await wait(700)
      st = await api.exportStatus(runId)
    }
    if (st.state !== 'ready') throw new Error(st.detail || 'The export did not finish')
    const a = document.createElement('a')
    a.href = `/api/runs/${encodeURIComponent(runId)}/export/file`
    a.download = st.filename
    a.click()
    push(`Exported ${st.filename}`, 'good')
  } catch (e) {
    push(e instanceof Error ? e.message : 'The export failed', 'bad')
  } finally {
    useExport.setState({ runId: null, percent: 0 })
  }
}
