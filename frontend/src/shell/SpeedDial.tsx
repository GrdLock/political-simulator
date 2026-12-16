import { SegmentedControl } from '../components/primitives'
import { useSim } from '../stores/sim'
import { runActions } from './actions'
import { SPEEDS } from './speeds'


/** Minutes of real time per simulated year. */
export function SpeedDial() {
  const mpy = useSim((s) => s.status?.minutes_per_year ?? s.meta?.default_config.minutes_per_year ?? 7.5)
  const options = SPEEDS.some((s) => s.value === mpy) ? SPEEDS : [{ value: mpy, label: String(mpy) }, ...SPEEDS]
  return (
    <div className="flex items-center gap-2">
      <span className="hidden text-xs text-ink-2 min-[1440px]:inline">Min per year</span>
      <SegmentedControl size="sm" label="Minutes per simulated year" options={options.map((o) => ({ ...o, title: o.value === 0 ? 'As fast as possible' : `${o.label} minutes per simulated year` }))} value={mpy} onChange={(v) => runActions.speed(v)} />
    </div>
  )
}
