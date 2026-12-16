import { cn } from '../lib/cn'

/** Twenty year ticks with a cursor: the instrument-style readout of run progress. Month progress fills the current year. */
export function YearRuler({ month, total, monthProgress, startYear }: { month: number; total: number; monthProgress: number; startYear: number }) {
  const years = Math.max(1, Math.round(total / 12))
  const done = (Math.min(Math.max(month, 0), total) + (month < total ? monthProgress : 0)) / 12
  return (
    <div className="w-full min-w-[220px]" role="progressbar" aria-valuemin={0} aria-valuemax={years} aria-valuenow={Number(done.toFixed(2))} aria-label="Run progress in years">
      <div className="relative h-5">
        <div className="absolute inset-x-0 top-[9px] h-[3px] rounded-full bg-line-strong/60" />
        <div className="absolute left-0 top-[9px] h-[3px] rounded-full bg-accent transition-[width] duration-300" style={{ width: `${(done / years) * 100}%` }} />
        {Array.from({ length: years + 1 }, (_, i) => (
          <span key={i} aria-hidden className={cn('absolute top-[3px] w-px', i % 5 === 0 ? 'h-3.5 bg-ink-3' : 'h-2 bg-line-strong', i <= done && i % 5 !== 0 && 'bg-accent/70')} style={{ left: `${(i / years) * 100}%` }} />
        ))}
        <span aria-hidden className="absolute top-[5px] h-[11px] w-[11px] -translate-x-1/2 rounded-full border-2 border-[var(--surface-solid)] bg-accent shadow" style={{ left: `${(done / years) * 100}%` }} />
      </div>
      <div className="num flex justify-between text-2xs text-ink-3">
        <span>{startYear}</span>
        <span>{startYear + Math.round(years / 2)}</span>
        <span>{startYear + years}</span>
      </div>
    </div>
  )
}
