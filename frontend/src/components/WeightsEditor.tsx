import { SlidersHorizontal } from 'lucide-react'
import { Button, Popover, SegmentedControl, Slider } from './primitives'
import { useSim } from '../stores/sim'
import { usePrefs } from '../stores/prefs'
import { useWeights } from '../hooks'
import { CATEGORY_LABELS, SCORE_CATEGORIES, normalizeWeights } from '../lib/score'

/** Preset switcher. Scores everywhere recompute from stored metric series, so switching is instant. */
export function PresetPicker({ size = 'sm' }: { size?: 'sm' | 'md' }) {
  const presets = useSim((s) => s.meta?.presets ?? [])
  const presetId = usePrefs((s) => s.presetId)
  const setPreset = usePrefs((s) => s.setPreset)
  const opts = presets.map((p) => ({ value: p.id, label: p.name.replace('-weighted', ''), title: p.description }))
  if (presetId === 'custom') opts.push({ value: 'custom', label: 'Custom', title: 'Edited weights' })
  return <SegmentedControl size={size} label="Score weights preset" options={opts} value={presetId} onChange={(id) => { const p = presets.find((x) => x.id === id); if (p) setPreset(p) }} />
}

/** One slider per scored category. Editing switches the preset to "custom". Percentages are shown normalized. */
export function WeightsEditor() {
  const weights = useWeights()
  const setWeight = usePrefs((s) => s.setWeight)
  const reset = usePrefs((s) => s.resetWeights)
  const norm = normalizeWeights(weights)
  return (
    <div className="grid gap-3">
      <PresetPicker />
      {SCORE_CATEGORIES.map((c) => (
        <Slider key={c} label={CATEGORY_LABELS[c]} value={Math.round((weights[c] ?? 0) * 100)} min={0} max={60} display={`${Math.round((norm[c] ?? 0) * 100)}%`} onChange={(v) => setWeight(c, v / 100, weights)} />
      ))}
      <Button size="sm" variant="ghost" onClick={reset} className="justify-self-start">Reset to Balanced</Button>
    </div>
  )
}

/** Compact weights popover for page headers. */
export function WeightsPopover() {
  const presetId = usePrefs((s) => s.presetId)
  const presets = useSim((s) => s.meta?.presets ?? [])
  const name = presets.find((p) => p.id === presetId)?.name ?? 'Custom'
  return (
    <Popover width={380} trigger={({ toggle }) => <Button size="sm" onClick={toggle}><SlidersHorizontal size={14} />Weights: {name}</Button>}>
      <h3 className="mb-3 text-sm font-semibold">Score weights</h3>
      <WeightsEditor />
    </Popover>
  )
}
