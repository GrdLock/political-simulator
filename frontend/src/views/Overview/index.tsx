import { useMemo } from 'react'
import { motion } from 'framer-motion'
import { ArrowDown, ArrowUp, Minus } from 'lucide-react'
import { Badge, Card, CountryGlyph, CountryTag, EmptyState, LineChart, PageHeader, Radar, Sparkline, WeightsPopover, type Band } from '../../components'
import { useCountries, useCurrentMonth, useMeta, useScores, useStartYear } from '../../hooks'
import { useSim } from '../../stores/sim'
import { COUNTRY_IDS, COUNTRY_NAMES, PARTY_NAMES, countryInk, countryMark, type CountryId } from '../../lib/countries'
import { CATEGORY_SHORT, SCORE_CATEGORIES, lastFinite, rankCountries } from '../../lib/score'
import { formatDelta, formatMetric, formatScore } from '../../lib/format'
import { DEBT_PER_PERSON, DEBT_TOTAL } from '../../lib/debt'
import { calendarOf, monthLabel } from '../../lib/time'
import { rankLaws } from '../../lib/laws'
import { cn } from '../../lib/cn'

const RANK_LABEL = ['', 'First', 'Second', 'Third']

export default function OverviewView() {
  const meta = useMeta()
  const scores = useScores()
  const countries = useCountries()
  const month = useCurrentMonth()
  const startYear = useStartYear()
  const shocks = useSim((s) => s.world?.shock_schedule)
  const headlines = useSim((s) => s.feed.headlines)
  const months = useSim((s) => s.series.months)
  const series = useSim((s) => s.series.series)
  const debtDefs = [DEBT_TOTAL, DEBT_PER_PERSON, 'debt_to_gdp'].map((id) => meta.metrics.find((m) => m.id === id)).filter((m) => !!m)

  const view = useMemo(() => {
    if (!scores) return null
    const now = {} as Record<CountryId, number>
    const delta = {} as Record<CountryId, number>
    for (const c of COUNTRY_IDS) {
      const o = scores[c].overall
      now[c] = lastFinite(o)
      const idx = o.length - 1
      const prev = o[Math.max(0, idx - 12)]
      delta[c] = Number.isFinite(now[c]) && Number.isFinite(prev) ? now[c] - prev : NaN
    }
    return { now, delta, rank: rankCountries(now) }
  }, [scores])

  const bands = useMemo<Band[]>(() => (shocks ?? []).map((s) => ({ from: s.start_month, to: s.start_month + s.duration_months, label: s.name })).filter((b) => b.from <= month), [shocks, month])

  const cal = calendarOf(month, startYear)
  const yearStart = month <= 0 ? 0 : (cal.yearIndex - 1) * 12 + 1

  if (!scores || !view || months.length < 2) {
    return (
      <>
        <PageHeader title="Overview" />
        <div className="px-5 pt-4"><Card><EmptyState title="No data yet" description="Start a run to see scores for the three countries." /></Card></div>
      </>
    )
  }

  const catValues = Object.fromEntries(COUNTRY_IDS.map((c) => [c, Object.fromEntries(SCORE_CATEGORIES.map((k) => [k, lastFinite(scores[c].categories[k])]))])) as Record<CountryId, Record<string, number>>
  const indicators = SCORE_CATEGORIES.map((k) => ({ key: k, label: CATEGORY_SHORT[k] }))
  const allCat = Object.values(catValues).flatMap((v) => Object.values(v)).filter(Number.isFinite)
  const rmin = Math.max(0, Math.floor((Math.min(...allCat, 90) - 10) / 10) * 10)
  const rmax = Math.min(200, Math.ceil((Math.max(...allCat, 110) + 10) / 10) * 10)

  return (
    <>
      <PageHeader title="Overview" description={`Overall score is on a 0 to 200 scale where 100 is the shared starting point. Showing ${monthLabel(month, startYear)}.`} actions={<WeightsPopover />} />
      <div className="grid gap-4 px-5 pt-4">
        <div className="grid grid-cols-3 gap-4">
          {COUNTRY_IDS.map((c, i) => {
            const rank = view.rank[c]
            const d = view.delta[c]
            const yearLaws = Object.values(countries[c]?.laws ?? {}).filter((l) => l.enacted_month >= yearStart && l.enacted_month <= month)
            const withChanges = (ls: typeof yearLaws) => ls.filter((l) => l.lever_changes.length > 0)
            const pool = withChanges(yearLaws).length ? withChanges(yearLaws) : withChanges(Object.values(countries[c]?.laws ?? {}))
            const top = rankLaws(pool).slice(0, 3)
            return (
              <motion.div key={c} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.05, duration: 0.3 }}>
                <Card country={c} className="h-full" bodyClassName="grid grid-cols-[minmax(0,1fr)] gap-3">
                  <div className="flex items-start justify-between">
                    <div>
                      <CountryTag country={c} full className="text-base" />
                      <div className="text-xs text-ink-2">{PARTY_NAMES[c]}</div>
                    </div>
                    <Badge tone={c} title="Rank by overall score. Equal scores share a rank.">{rank ? `${RANK_LABEL[rank] ?? rank}` : 'No rank'}</Badge>
                  </div>
                  <div className="flex items-end justify-between gap-3">
                    <div>
                      <div className="num text-3xl font-medium leading-none tracking-tight" style={{ color: countryInk(c) }}>{formatScore(view.now[c])}</div>
                      <div className={cn('num mt-1.5 inline-flex items-center gap-1 text-xs font-medium', d > 0.05 ? 'text-good' : d < -0.05 ? 'text-bad' : 'text-ink-2')}>
                        {d > 0.05 ? <ArrowUp size={12} /> : d < -0.05 ? <ArrowDown size={12} /> : <Minus size={12} />}
                        {formatDelta(d)} <span className="font-normal text-ink-3">vs 12 months ago</span>
                      </div>
                    </div>
                    <Sparkline data={scores[c].overall} color={countryMark(c)} baseline={100} width={150} height={44} label={`${COUNTRY_NAMES[c]} overall score history`} />
                  </div>
                  <dl className="grid grid-cols-3 gap-2 border-t border-line pt-2" title="Adjusted for inflation. For information only, not part of any score.">
                    {debtDefs.map((m) => (
                      <div key={m.id} className="min-w-0">
                        <dt className="text-xs text-ink-3">{m.id === DEBT_PER_PERSON ? 'Debt per person' : m.name}</dt>
                        <dd className="num text-sm">{formatMetric(lastFinite(series[c]?.[m.id]), m)}</dd>
                      </div>
                    ))}
                  </dl>
                  <div>
                    <div className="mb-1 text-xs text-ink-2">{yearLaws.length ? `Top laws, ${cal.year}` : 'Latest laws'}</div>
                    {top.length === 0 ? (
                      <p className="text-sm text-ink-3">No laws enacted yet.</p>
                    ) : (
                      <ul className="grid grid-cols-[minmax(0,1fr)] gap-1">
                        {top.map((l) => (
                          <li key={l.id} className="flex items-baseline justify-between gap-2 text-sm">
                            <span className="truncate" title={l.title}>{l.title}</span>
                            <span className="num shrink-0 text-xs text-ink-3">{monthLabel(l.enacted_month, startYear)}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </Card>
              </motion.div>
            )
          })}
        </div>

        <Card title="Overall score" subtitle="Shaded bands are shocks that hit all three countries at the same time (hover for names). Dashed line: starting point (100)." bodyClassName="pt-1">
          <LineChart months={months} series={COUNTRY_IDS.map((id) => ({ id, data: scores[id].overall }))} height={340} baseline={{ value: 100, label: 'Start' }} bands={bands} format={(v) => v.toFixed(0)} label="Overall score over time for countries R, D and L" />
        </Card>

        <div className="grid grid-cols-3 gap-4">
          {COUNTRY_IDS.map((c) => (
            <Card key={c} title={<span className="inline-flex items-center gap-2"><CountryGlyph country={c} />Category scores, {COUNTRY_NAMES[c]}</span>} bodyClassName="pt-0">
              <Radar indicators={indicators} values={{ [c]: catValues[c] }} only={[c]} min={rmin} max={rmax} height={260} label={`Category radar for ${COUNTRY_NAMES[c]}`} />
            </Card>
          ))}
        </div>

        <Card title="Headlines" subtitle="Most recent first">
          {headlines.length === 0 ? (
            <EmptyState title="No headlines yet" description="Laws, court rulings, elections and shocks appear here as they happen." className="py-6" />
          ) : (
            <ul className="grid grid-cols-2 gap-x-8">
              {headlines.slice(-12).reverse().map((h) => (
                <li key={h.id} className="flex items-baseline gap-3 border-t border-line py-2 text-sm first:border-t-0 [&:nth-child(2)]:border-t-0">
                  <span className="num w-[68px] shrink-0 text-xs text-ink-3">{monthLabel(h.month, startYear)}</span>
                  {h.country ? <CountryGlyph country={h.country} size={9} /> : <span className="h-[9px] w-[9px] shrink-0 rounded-sm border border-ink-3" aria-label="All countries" />}
                  <span className="min-w-0">{h.text}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <p className="text-xs text-ink-3">Metadata: {meta.metrics.filter((m) => m.scored).length} scored metrics in {SCORE_CATEGORIES.length} categories.</p>
      </div>
    </>
  )
}
