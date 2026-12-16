import { useMemo, useState } from 'react'
import { LayoutGroup, motion } from 'framer-motion'
import { Badge } from '../../components'
import { useStartYear } from '../../hooks'
import { monthLabel } from '../../lib/time'
import { titleCase } from '../../lib/format'
import { cn } from '../../lib/cn'
import type { Bill, CountryState } from '../../types/contracts'
import { STAGE_GROUPS, stageGroupOf, type StageGroupId } from './BillDrawer'

const PAGE = 20
const lastMonth = (b: Bill) => b.history.length ? b.history[b.history.length - 1].month : b.introduced_month

function BillCard({ bill, sponsor, onOpen }: { bill: Bill; sponsor: string; onOpen: () => void }) {
  const startYear = useStartYear()
  const tone = bill.stage === 'vetoed' || bill.stage === 'died' ? 'bad' : bill.stage === 'enacted' || bill.stage === 'signed' ? 'good' : 'neutral'
  return (
    <motion.li layout="position" layoutId={bill.id} transition={{ type: 'spring', stiffness: 420, damping: 38 }} className="list-none">
      <button
        type="button"
        onClick={onOpen}
        className="flex min-h-[104px] shrink-0 w-full flex-col justify-between rounded-lg border border-line bg-raised/60 p-2.5 text-left transition-colors hover:border-line-strong hover:bg-raised"
      >
        <span className="line-clamp-2 text-sm font-medium leading-snug text-ink">{bill.title}</span>
        <span className="flex items-center justify-between gap-2 text-xs text-ink-3">
          <span className="truncate">{sponsor}{bill.is_budget ? ' · Budget' : ''}</span>
          <span className="num shrink-0">{monthLabel(lastMonth(bill), startYear)}</span>
        </span>
        <span className="flex items-center gap-1.5">
          <Badge tone={tone} className="!px-1.5">{titleCase(bill.stage)}</Badge>
        </span>
      </button>
    </motion.li>
  )
}

export function Kanban({ country, onOpen }: { country: CountryState; onOpen: (id: string) => void }) {
  const [shown, setShown] = useState<Partial<Record<StageGroupId, number>>>({})
  const columns = useMemo(() => {
    const by: Record<StageGroupId, Bill[]> = { drafted: [], committee: [], floor: [], other: [], president: [], enacted: [], died: [] }
    for (const b of Object.values(country.bills)) by[stageGroupOf(b.stage)].push(b)
    for (const k of Object.keys(by) as StageGroupId[]) by[k].sort((a, b) => lastMonth(b) - lastMonth(a) || a.id.localeCompare(b.id))
    return by
  }, [country.bills])
  const name = (id: string) => country.politicians[id]?.name ?? id

  return (
    <LayoutGroup id="kanban">
      <div className="scroll-thin overflow-x-auto pb-2">
        <div className="grid min-w-[1180px] grid-cols-7 gap-3">
          {STAGE_GROUPS.map((g) => {
            const all = columns[g.id]
            const limit = shown[g.id] ?? PAGE
            const visible = all.slice(0, limit)
            return (
              <section key={g.id} aria-label={g.label} className="flex h-[calc(100vh-390px)] min-h-[380px] flex-col rounded-xl border border-line bg-sunken">
                <header className="px-3 pb-2 pt-2.5" title={g.hint}>
                  <div className="flex items-baseline justify-between gap-2">
                    <h3 className="text-sm font-semibold leading-tight text-ink">{g.label}</h3>
                    <span className="num rounded-full bg-raised px-1.5 text-xs text-ink-2">{all.length}</span>
                  </div>
                </header>
                <ul className="scroll-thin flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-2 pb-2">
                  {visible.map((b) => <BillCard key={b.id} bill={b} sponsor={name(b.sponsor_id)} onOpen={() => onOpen(b.id)} />)}
                  {all.length === 0 && <li className={cn('list-none px-2 py-6 text-center text-xs text-ink-3')}>No bills</li>}
                  {all.length > limit && (
                    <li className="list-none">
                      <button type="button" className="w-full rounded-md border border-dashed border-line-strong py-1.5 text-xs text-ink-2 hover:bg-raised" onClick={() => setShown((s) => ({ ...s, [g.id]: limit + PAGE }))}>
                        Show {Math.min(PAGE, all.length - limit)} more of {all.length - limit}
                      </button>
                    </li>
                  )}
                </ul>
              </section>
            )
          })}
        </div>
      </div>
    </LayoutGroup>
  )
}
