import { useMemo } from 'react'
import { Drawer, Badge } from '../../components'
import { useStartYear } from '../../hooks'
import { monthLabel } from '../../lib/time'
import type { CountryState, Justice } from '../../types/contracts'
import { LongText, Section } from '../Capitol/shared'

export const when = (m: number, startYear: number) => (m <= 0 ? 'Before the run' : monthLabel(m, startYear))
export const split = (v: [unknown, unknown] | null | undefined) => (v ? `${Number(v[0])}–${Number(v[1])}` : '–')
export const RULING: Record<string, { label: string; tone: 'good' | 'bad' | 'warn' }> = {
  uphold: { label: 'Upheld', tone: 'good' },
  strike: { label: 'Struck down', tone: 'bad' },
  partial: { label: 'Partly struck', tone: 'warn' },
}

const SEATS = 9
const W = 124
const H = 76

/** Nine seats on a semicircle, seat 1 at the left end. Empty seats stay visible as dashed outlines. */
export function Bench({ country, onOpen }: { country: CountryState; onOpen: (id: string) => void }) {
  const seated = useMemo(() => {
    const bySeat = new Map<number, Justice>()
    for (const j of Object.values(country.justices)) {
      if (!j.active) continue
      const prev = bySeat.get(j.seat)
      if (!prev || j.confirmed_month >= prev.confirmed_month) bySeat.set(j.seat, j)
    }
    return bySeat
  }, [country.justices])
  const filled = seated.size

  return (
    <div className="relative mx-auto h-[350px] w-full min-w-[860px] max-w-[1200px]" role="group" aria-label={`Supreme Court bench, ${filled} of ${SEATS} seats filled`}>
      {Array.from({ length: SEATS }, (_, k) => {
        const seat = k + 1
        const j = seated.get(seat)
        const th = ((10 + 20 * k) * Math.PI) / 180
        const left = `calc(50% - ${Math.cos(th) * 42}%)`
        const top = 345 - Math.sin(th) * 300
        const style = { left, top, width: W, height: H, transform: 'translate(-50%, -50%)' }
        if (!j) {
          return (
            <div key={seat} style={style} className="absolute flex flex-col items-center justify-center rounded-xl border border-dashed border-line-strong text-center">
              <span className="text-2xs text-ink-3">Seat {seat}</span>
              <span className="text-xs text-ink-2">Empty seat</span>
            </div>
          )
        }
        return (
          <button
            key={seat} type="button" style={style} onClick={() => onOpen(j.id)}
            title={`${j.name}. Appointed by ${j.appointed_by_name}. ${j.judicial_philosophy}. Confirmed ${split(j.confirmation_vote)}.`}
            className="glass absolute flex flex-col justify-center px-2 py-1 text-left text-2xs leading-4 transition-colors hover:border-line-strong"
          >
            <span className="truncate text-xs font-semibold text-ink">{j.name}</span>
            <span className="truncate text-ink-2">By {j.appointed_by_name}</span>
            <span className="truncate text-ink-3">{j.judicial_philosophy}</span>
            <span className="num truncate text-ink-2">Seat {seat} · {split(j.confirmation_vote)}</span>
          </button>
        )
      })}
      <div className="absolute left-1/2 top-[250px] -translate-x-1/2 text-center">
        <div className="num text-2xl font-medium text-ink">{filled}<span className="text-ink-3"> of {SEATS}</span></div>
        <div className="text-xs text-ink-3">seats filled{filled < SEATS ? `, ${SEATS - filled} empty` : ''}</div>
        <div className="mt-1 text-2xs text-ink-3">Confirmation votes are shown as yeas–nays</div>
      </div>
    </div>
  )
}

export function JusticeDrawer({ country, id, onClose }: { country: CountryState; id: string | null; onClose: () => void }) {
  const startYear = useStartYear()
  const j = id ? country.justices[id] : undefined
  const opinions = useMemo(() => (j ? Object.values(country.cases).flatMap((c) => c.opinions.filter((o) => o.justice_id === j.id).map((o) => ({ o, c }))) : []), [country.cases, j])
  return (
    <Drawer open={!!j} onClose={onClose} title={j?.name ?? 'Justice'} width={520}>
      {j && (
        <div>
          <div className="flex flex-wrap gap-2"><Badge>Seat {j.seat}</Badge><Badge>Age {j.age}</Badge></div>
          <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-ink-3">Appointed by</dt><dd className="text-ink">{j.appointed_by_name}</dd>
            <dt className="text-ink-3">Confirmed</dt><dd className="text-ink">{when(j.confirmed_month, startYear)}, {split(j.confirmation_vote)}</dd>
            <dt className="text-ink-3">Philosophy</dt><dd className="text-ink">{j.judicial_philosophy}</dd>
          </dl>
          <Section title="Background"><LongText text={j.bio} lines={5} /></Section>
          <Section title="Opinions written" hint={opinions.length ? String(opinions.length) : undefined}>
            {opinions.length === 0 ? <p className="text-sm text-ink-3">No opinions on record yet.</p> : (
              <ul className="divide-y divide-line rounded-lg border border-line">
                {opinions.map(({ o, c }) => (
                  <li key={o.id} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                    <span className="min-w-0 truncate text-ink">{c.name}</span>
                    <span className="shrink-0 text-xs text-ink-2">{o.kind === 'majority' ? 'Majority' : o.kind === 'dissent' ? 'Dissent' : 'Concurrence'} · {RULING[o.vote]?.label ?? o.vote}</span>
                  </li>
                ))}
              </ul>
            )}
          </Section>
        </div>
      )}
    </Drawer>
  )
}
