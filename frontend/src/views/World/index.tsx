import { useMemo, useState } from 'react'
import { Globe2 } from 'lucide-react'
import { Badge, Card, CountryTag, EmptyState, LineChart, PageHeader, SegmentedControl, type LineSeries } from '../../components'
import { useConnected, useMeta, useStartYear } from '../../hooks'
import { useSim } from '../../stores/sim'
import { COUNTRY_IDS, type CountryId } from '../../lib/countries'
import { formatNumber } from '../../lib/format'
import { monthLabel } from '../../lib/time'
import { CONNECTED_DOMAINS, NODE_NAMES, WORLD_SHOCK_TYPES, domainLabel, flowBetween, netMigration, pairKey, shockLabel, type NodeId } from '../../lib/world'
import { formatLeverValue } from '../Capitol/shared'
import { FlowDiagram, type FlowKind } from './FlowDiagram'
import { ExportsImports, WorldGaps, type GapPoint, type WorldBand } from './charts'
import type { BilateralFlow, Law } from '../../types/contracts'

const NODES: readonly NodeId[] = ['R', 'D', 'L', 'W']

export default function WorldView() {
  const connected = useConnected()
  return (
    <>
      <PageHeader title="World" description="Trade, migration and relations between the three countries and the outside world. Only connected runs have this data." />
      {connected ? <Connected /> : (
        <div className="px-5 pt-4">
          <Card>
            <EmptyState
              icon={<Globe2 size={28} strokeWidth={1.5} />}
              title="This run is isolated"
              description="The three countries are closed economies with no contact, so there are no flows between them to show. Start a new run and choose the Connected world to see trade, migration and relations."
            />
          </Card>
        </div>
      )}
    </>
  )
}

const num = (v: number | undefined) => (v !== undefined && Number.isFinite(v) ? v : NaN)

function Connected() {
  const history = useSim((s) => s.externalHistory)
  const external = useSim((s) => s.world?.external ?? null)
  const series = useSim((s) => s.series)
  const world = useSim((s) => s.world)
  const startYear = useStartYear()
  const [kind, setKind] = useState<FlowKind>('trade')

  const months = series.months
  const pick = (id: string): LineSeries[] => COUNTRY_IDS.map((c) => ({ id: c, data: (series.series[c]?.[id] ?? []).map(num) }))
  const byCountry = (id: string) => Object.fromEntries(COUNTRY_IDS.map((c) => [c, (series.series[c]?.[id] ?? []).map(num)])) as Record<CountryId, number[]>

  const bands = useMemo<WorldBand[]>(() => (world?.shock_schedule ?? []).filter((s) => WORLD_SHOCK_TYPES.includes(s.type)).map((s) => ({ from: s.start_month, to: s.start_month + s.duration_months, label: shockLabel(s) })), [world?.shock_schedule])
  const gaps = useMemo<GapPoint[]>(() => history.map((h) => ({ month: h.month, demand: h.world_demand_gap, price: h.world_price_gap })), [history])
  const exportsBy = useMemo(() => byCountry('exports_gdp'), [series]) // eslint-disable-line react-hooks/exhaustive-deps
  const importsBy = useMemo(() => byCountry('imports_gdp'), [series]) // eslint-disable-line react-hooks/exhaustive-deps

  if (!external) {
    return (
      <div className="px-5 pt-4">
        <Card><EmptyState icon={<Globe2 size={28} strokeWidth={1.5} />} title="Waiting for the first update" description="The outside world and the links between countries are reported every quarter. Data will appear after the first quarter." /></Card>
      </div>
    )
  }
  const monthText = monthLabel(external.month, startYear)
  const last = months[months.length - 1] ?? 0

  return (
    <div className="grid gap-4 px-5 pb-6 pt-4">
      <Card
        title="Flows between countries"
        subtitle={<>Annual flows as of {monthText}. {kind === 'trade' ? 'Trade is exports, in billions of baseline dollars per year.' : 'Migration is people moving, in thousands per year.'}</>}
        action={<SegmentedControl size="sm" label="Flow type" value={kind} onChange={setKind} options={[{ value: 'trade', label: 'Trade' }, { value: 'migration', label: 'Migration' }]} />}
      >
        <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,2fr)] items-start gap-5">
          <FlowDiagram flows={external.flows} kind={kind} monthText={monthText} />
          <FlowTable flows={external.flows} kind={kind} />
        </div>
      </Card>

      <div className="grid grid-cols-2 gap-4">
        <Card title="Net migration" subtitle="People arriving minus people leaving, per 1,000 residents a year.">
          <LineChart months={months} series={pick('net_migration_rate')} height={250} baseline={{ value: 0 }} range={[months[0] ?? 0, last]} yMin="dataMin" yMax="dataMax" format={(v) => v.toFixed(2)} label="Net migration rate for countries R, D and L" />
        </Card>
        <Card title="Population" subtitle="Millions of residents.">
          <LineChart months={months} series={pick('population_millions')} height={250} range={[months[0] ?? 0, last]} format={(v) => v.toFixed(1)} label="Population for countries R, D and L" />
        </Card>
        <Card title="Trade balance" subtitle="Exports minus imports as a share of GDP. Above zero means more goods and services leave than arrive.">
          <LineChart months={months} series={pick('trade_balance')} height={250} baseline={{ value: 0 }} range={[months[0] ?? 0, last]} format={(v) => v.toFixed(1)} label="Trade balance as a share of GDP for countries R, D and L" />
        </Card>
        <Card title="Exports and imports" subtitle="Share of GDP. Solid lines are exports, dashed lines are imports.">
          <ExportsImports months={months} exports={exportsBy} imports={importsBy} />
        </Card>
      </div>

      <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-4">
        <Card title="Relations" subtitle={`Pairwise standing as of ${monthText}, from −1 (strained) to +1 (close).`}>
          <RelationsMatrix relations={external.relations} />
        </Card>
        <Card title="Outside world" subtitle="Demand and prices outside the three countries, as percent from trend. Shaded bands are world events.">
          {gaps.length < 2 ? <EmptyState title="Collecting quarterly updates" className="py-8" /> : <WorldGaps points={gaps} bands={bands} />}
        </Card>
      </div>

      <PartyMix />

      <PolicyList />
    </div>
  )
}

function FlowTable({ flows, kind }: { flows: BilateralFlow[]; kind: FlowKind }) {
  const rows = NODES.flatMap((s) => NODES.filter((t) => t !== s).map((t) => ({ s, t, f: flowBetween(flows, s, t) })))
  return (
    <table className="w-full text-left text-sm">
      <caption className="sr-only">{kind === 'trade' ? 'Exports in billions of baseline dollars per year' : 'Migrants in thousands of people per year'}, by direction</caption>
      <thead className="text-xs text-ink-3">
        <tr><th scope="col" className="pb-1 font-normal">From</th><th scope="col" className="pb-1 font-normal">To</th><th scope="col" className="pb-1 text-right font-normal">Trade ($ bn)</th><th scope="col" className="pb-1 text-right font-normal">People (thousand)</th></tr>
      </thead>
      <tbody>
        {rows.map(({ s, t, f }) => (
          <tr key={`${s}-${t}`} className="border-t border-line">
            <th scope="row" className="py-1 pr-2 font-normal"><NodeTag id={s} /></th>
            <td className="py-1 pr-2"><NodeTag id={t} /></td>
            <td className={`num py-1 text-right ${kind === 'trade' ? 'font-medium text-ink' : 'text-ink-2'}`}>{f ? formatNumber(f.exports, 1) : '–'}</td>
            <td className={`num py-1 text-right ${kind === 'migration' ? 'font-medium text-ink' : 'text-ink-2'}`}>{f ? formatNumber(f.migrants, 1) : '–'}</td>
          </tr>
        ))}
        <tr className="border-t border-line-strong text-xs text-ink-3">
          <td colSpan={2} className="pt-1.5">Net into each country</td>
          <td colSpan={2} className="num pt-1.5 text-right">
            {COUNTRY_IDS.map((c) => <span key={c} className="ml-2 whitespace-nowrap">{c} {signed(kind === 'migration' ? netMigration(flows, c) : tradeNet(flows, c))}</span>)}
          </td>
        </tr>
      </tbody>
    </table>
  )
}

function tradeNet(flows: BilateralFlow[], c: CountryId) {
  let n = 0
  for (const f of flows) {
    if (f.target === c && f.source !== c) n += f.exports
    if (f.source === c && f.target !== c) n -= f.exports
  }
  return n
}
const signed = (v: number) => `${v >= 0 ? '+' : '−'}${formatNumber(Math.abs(v), 1)}`

function NodeTag({ id }: { id: NodeId }) {
  return id === 'W' ? <span className="text-ink-2">{NODE_NAMES.W}</span> : <CountryTag country={id} />
}

/** Diverging cells: one hue for strained, another for close, with the number always printed. */
function RelationsMatrix({ relations }: { relations: Record<string, number> }) {
  return (
    <table className="w-full table-fixed border-separate border-spacing-1 text-center text-sm">
      <caption className="sr-only">Relations between each pair, from -1 strained to +1 close</caption>
      <thead>
        <tr><td className="w-[22%]" />{NODES.map((n) => <th key={n} scope="col" className="pb-0.5 text-xs font-normal text-ink-2">{n === 'W' ? 'Outside' : n}</th>)}</tr>
      </thead>
      <tbody>
        {NODES.map((a) => (
          <tr key={a}>
            <th scope="row" className="pr-1 text-right text-xs font-normal text-ink-2">{a === 'W' ? 'Outside' : a}</th>
            {NODES.map((b) => {
              if (a === b) return <td key={b} className="h-9 rounded-md bg-sunken text-ink-3" aria-label="Not applicable">–</td>
              const v = relations[pairKey(a, b)]
              const ok = typeof v === 'number' && Number.isFinite(v)
              const mag = ok ? Math.min(1, Math.abs(v)) : 0
              const tint = ok ? `color-mix(in srgb, ${v >= 0 ? 'var(--accent)' : 'var(--rel-neg, #9887ef)'} ${Math.round(12 + mag * 55)}%, transparent)` : undefined
              return <td key={b} className="num h-9 rounded-md font-medium text-ink" style={{ background: tint }} title={ok ? `${NODE_NAMES[a]} and ${NODE_NAMES[b]}: ${v.toFixed(2)}` : undefined}>{ok ? `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(2)}` : '–'}</td>
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

type PartyId = 'R' | 'D' | 'L' | 'I'
const PARTY_ORDER: readonly PartyId[] = ['R', 'D', 'L', 'I']
const PARTY_FULL: Record<PartyId, string> = { R: 'Party R', D: 'Party D', L: 'Party L', I: 'Independent' }
const partyFill = (p: PartyId) => (p === 'I' ? 'var(--ink-3)' : `var(--c-${p})`)

function mixOf(counts: Record<PartyId, number>) {
  const total = PARTY_ORDER.reduce((a, p) => a + counts[p], 0)
  return { total, share: Object.fromEntries(PARTY_ORDER.map((p) => [p, total > 0 ? counts[p] / total : 0])) as Record<PartyId, number> }
}

function MixBar({ label, counts }: { label: string; counts: Record<PartyId, number> }) {
  const { total, share } = mixOf(counts)
  const text = PARTY_ORDER.filter((p) => share[p] > 0).map((p) => `${PARTY_FULL[p]} ${Math.round(share[p] * 100)}%`).join(', ')
  return (
    <div className="grid grid-cols-[88px_minmax(0,1fr)] items-center gap-3">
      <div className="text-xs text-ink-2">{label}</div>
      {total === 0 ? <div className="text-xs text-ink-3">No data yet</div> : (
        <div role="img" aria-label={`${label}: ${text}`} className="flex h-6 gap-0.5 overflow-hidden rounded-md">
          {PARTY_ORDER.filter((p) => share[p] > 0).map((p) => (
            <div key={p} title={`${PARTY_FULL[p]}: ${(share[p] * 100).toFixed(0)}%`} className="num flex items-center justify-center text-2xs font-medium text-white" style={{ width: `${share[p] * 100}%`, background: partyFill(p), textShadow: '0 0 3px rgba(0,0,0,.45)' }}>
              {share[p] >= 0.12 ? `${p === 'I' ? 'Ind' : p} ${Math.round(share[p] * 100)}%` : ''}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/** Who belongs to which party now. Colors follow each person's own party, not the country they live in. */
function PartyMix() {
  const countries = useSim((s) => s.world?.countries)
  const rows = useMemo(() => COUNTRY_IDS.map((c) => {
    const citizens: Record<PartyId, number> = { R: 0, D: 0, L: 0, I: 0 }
    const congress: Record<PartyId, number> = { R: 0, D: 0, L: 0, I: 0 }
    const cs = countries?.[c]
    for (const x of Object.values(cs?.citizens ?? {})) citizens[x.party_id] += x.weight
    for (const p of Object.values(cs?.politicians ?? {})) if (p.role === 'representative' || p.role === 'senator') congress[p.party] += 1
    return { c, citizens, congress }
  }), [countries])
  return (
    <Card title="Party mix" subtitle="People and members can change party in a connected world. Citizens are the persona sample weighted by household weight; Congress counts House and Senate seats by each member’s own party.">
      <div className="grid gap-4">
        {rows.map(({ c, citizens, congress }) => (
          <div key={c} className="grid grid-cols-[110px_minmax(0,1fr)_minmax(0,1fr)] items-center gap-4">
            <CountryTag country={c} full />
            <MixBar label="Citizens" counts={citizens} />
            <MixBar label="Congress" counts={congress} />
          </div>
        ))}
      </div>
      <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-2">
        {PARTY_ORDER.map((p) => <span key={p} className="inline-flex items-center gap-1.5"><span aria-hidden className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: partyFill(p) }} />{PARTY_FULL[p]}</span>)}
      </div>
    </Card>
  )
}

function PolicyList() {
  const meta = useMeta()
  const countries = useSim((s) => s.world?.countries)
  const startYear = useStartYear()
  const rows = useMemo(() => {
    const levers = new Map(meta.levers.map((l) => [l.id, l]))
    const out: { law: Law; changes: Law['lever_changes'] }[] = []
    for (const c of COUNTRY_IDS) {
      for (const law of Object.values(countries?.[c]?.laws ?? {})) {
        if (law.status !== 'active' && law.status !== 'partially_struck') continue
        const changes = law.lever_changes.filter((x) => { const d = levers.get(x.lever_id)?.domain; return !!d && CONNECTED_DOMAINS.includes(d) && x.struck_month == null })
        if (changes.length) out.push({ law, changes })
      }
    }
    return out.sort((a, b) => b.law.enacted_month - a.law.enacted_month)
  }, [countries, meta.levers])
  const levers = useMemo(() => new Map(meta.levers.map((l) => [l.id, l])), [meta.levers])
  return (
    <Card title="Active trade, immigration and foreign policy laws" subtitle={`${rows.length} in force across the three countries.`} bodyClassName="p-0">
      {rows.length === 0 ? <EmptyState title="No laws in these areas yet" description="They will be listed here once a bill in one of these areas is enacted." className="py-8" /> : (
        <div className="scroll-thin max-h-80 overflow-y-auto">
          <table className="w-full table-fixed text-left text-sm">
            <thead className="sticky top-0 bg-solid text-xs text-ink-3">
              <tr><th className="w-[9%] px-4 py-2 font-normal">Country</th><th className="w-[30%] py-2 font-normal">Law</th><th className="w-[13%] py-2 font-normal">Area</th><th className="py-2 font-normal">Changes</th><th className="w-[11%] px-4 py-2 text-right font-normal">Enacted</th></tr>
            </thead>
            <tbody>
              {rows.map(({ law, changes }) => (
                <tr key={law.id} className="border-t border-line align-top">
                  <td className="px-4 py-2"><CountryTag country={law.country} /></td>
                  <td className="py-2 pr-3 text-ink"><div className="truncate" title={law.title}>{law.title}</div>{law.status === 'partially_struck' && <Badge tone="warn">Partly struck</Badge>}</td>
                  <td className="py-2 pr-3 text-ink-2">{Array.from(new Set(changes.map((c) => domainLabel(levers.get(c.lever_id)!.domain)))).join(', ')}</td>
                  <td className="py-2 pr-3 text-xs text-ink-2">
                    {changes.map((c) => { const l = levers.get(c.lever_id); return <div key={c.lever_id} className="num truncate" title={l?.name}>{l?.name ?? c.lever_id}: {formatLeverValue(c.from_value, l)} to <b className="font-medium text-ink">{formatLeverValue(c.to_value, l)}</b></div> })}
                  </td>
                  <td className="num px-4 py-2 text-right text-ink-2">{monthLabel(law.enacted_month, startYear)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
