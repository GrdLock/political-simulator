import { useMemo, useState } from 'react'
import { Search } from 'lucide-react'
import { Card, EChart, EmptyState, FactionTag, Select, baseOption, useChartTokens, type EChartsOption } from '../../components'
import { useConnected, useMeta, useStartYear } from '../../hooks'
import { useSim } from '../../stores/sim'
import { formatNumber, titleCase } from '../../lib/format'
import { monthLabel } from '../../lib/time'
import type { CountryState, Faction, Politician } from '../../types/contracts'
import { Pager } from './shared'

function useFactions(country: CountryState) {
  const meta = useMeta()
  return useMemo(() => {
    const all = new Map(meta.factions.map((f) => [f.id, f]))
    const own = meta.factions.filter((f) => f.party === country.label_party)
    return { all, own }
  }, [meta.factions, country.label_party])
}

export function FactionBalance({ country }: { country: CountryState }) {
  const t = useChartTokens()
  const { own, all } = useFactions(country)
  const counts = useMemo(() => {
    const house: Record<string, number> = {}
    const senate: Record<string, number> = {}
    for (const p of Object.values(country.politicians)) {
      const target = p.role === 'representative' ? house : p.role === 'senator' ? senate : null
      if (target) target[p.faction] = (target[p.faction] ?? 0) + 1
    }
    return { house, senate }
  }, [country.politicians])
  const ids = useMemo(() => {
    // Any party can hold seats in a connected run, so list every faction that has seats, in catalog order, after the home party's.
    const seated = new Set([...Object.keys(counts.house), ...Object.keys(counts.senate)])
    const rest = Array.from(all.values()).filter((f) => seated.has(f.id) && !own.some((o) => o.id === f.id)).map((f) => f.id)
    const unknown = Array.from(seated).filter((id) => !all.has(id))
    return [...own.map((f) => f.id), ...rest, ...unknown]
  }, [own, all, counts])
  const houseTotal = Object.values(counts.house).reduce((a, b) => a + b, 0)
  const senateTotal = Object.values(counts.senate).reduce((a, b) => a + b, 0)

  const option = useMemo<EChartsOption>(() => ({
    grid: { left: 64, right: 16, top: 8, bottom: 8, containLabel: false },
    tooltip: { trigger: 'item', formatter: (p: unknown) => { const x = p as { seriesName: string; name: string; value: number }; return `${x.name}: ${x.seriesName}<br/><b>${x.value} seats</b>` } },
    xAxis: { type: 'value', show: false, max: Math.max(houseTotal, senateTotal, 1) },
    yAxis: { type: 'category', inverse: true, data: ['House', 'Senate'], axisLine: { show: false }, axisTick: { show: false }, axisLabel: { color: t.ink2, fontSize: 12 } },
    series: ids.map((id) => ({
      name: all.get(id)?.name ?? id, type: 'bar', stack: 'seats', barWidth: 28,
      itemStyle: { color: all.get(id)?.color ?? t.ink3, borderColor: t.surface, borderWidth: 2, borderRadius: 3 },
      label: { show: true, color: '#fff', fontSize: 11, formatter: (p: { value: number }) => (p.value >= 3 ? String(p.value) : ''), textBorderColor: 'rgba(0,0,0,.35)', textBorderWidth: 2 },
      data: [counts.house[id] ?? 0, counts.senate[id] ?? 0],
    })),
  }), [ids, counts, all, t, houseTotal, senateTotal])

  if (!houseTotal && !senateTotal) return <EmptyState title="No members seated yet" description="Seat counts appear once the first Congress is formed." className="py-8" />
  return (
    <div>
      <EChart option={{ ...baseOption(t), ...option }} height={120} label={`Seats by faction: House ${houseTotal}, Senate ${senateTotal}`} />
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1">
        {ids.map((id) => {
          const f = all.get(id)
          return (
            <span key={id} className="inline-flex items-center gap-1.5 text-xs text-ink-2">
              {f ? <FactionTag faction={f} /> : id}
              <span className="num">{counts.house[id] ?? 0} House · {counts.senate[id] ?? 0} Senate</span>
            </span>
          )
        })}
      </div>
    </div>
  )
}

const ROLE_ORDER: Record<string, number> = { president: 0, vice_president: 1, senator: 2, representative: 3, former: 4 }

export function Leadership({ country }: { country: CountryState }) {
  const { all } = useFactions(country)
  const inst = country.institutions
  const rows = useMemo(() => {
    const out: { role: string; p: Politician | undefined; id: string }[] = []
    if (inst.president_id) out.push({ role: 'President', id: inst.president_id, p: country.politicians[inst.president_id] })
    if (inst.vice_president_id) out.push({ role: 'Vice president', id: inst.vice_president_id, p: country.politicians[inst.vice_president_id] })
    for (const [role, id] of Object.entries(inst.leadership)) out.push({ role: titleCase(role), id, p: country.politicians[id] })
    return out
  }, [inst, country.politicians])
  if (!rows.length) return <EmptyState title="No leadership yet" className="py-8" />
  return (
    <ul className="divide-y divide-line">
      {rows.map((r) => (
        <li key={r.role} className="flex items-center justify-between gap-3 py-2">
          <div className="min-w-0">
            <div className="text-xs text-ink-3">{r.role}</div>
            <div className="truncate text-sm font-medium text-ink">{r.p?.name ?? r.id}</div>
          </div>
          {r.p && all.get(r.p.faction) && <FactionTag faction={all.get(r.p.faction)!} />}
        </li>
      ))}
    </ul>
  )
}

export function Committees({ country }: { country: CountryState }) {
  const list = Object.values(country.institutions.committees)
  if (!list.length) return <EmptyState title="No committees yet" className="py-8" />
  return (
    <div className="grid grid-cols-2 gap-x-6">
      {(['house', 'senate'] as const).map((ch) => (
        <div key={ch}>
          <div className="mb-1 text-xs font-medium text-ink-2">{ch === 'house' ? 'House' : 'Senate'}</div>
          <ul className="divide-y divide-line">
            {list.filter((c) => c.chamber === ch).map((c) => (
              <li key={c.id} className="py-1.5">
                <div className="truncate text-sm text-ink">{c.name}</div>
                <div className="truncate text-xs text-ink-3">Chair: {c.chair_id ? (country.politicians[c.chair_id]?.name ?? c.chair_id) : 'Vacant'} · {c.member_ids.length} members</div>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

function PartyChanges({ country }: { country: CountryState }) {
  const headlines = useSim((s) => s.feed.headlines)
  const startYear = useStartYear()
  const rows = useMemo(() => headlines.filter((h) => h.kind === 'party_switch' && h.country === country.id).slice(-8).reverse(), [headlines, country.id])
  if (!rows.length) return <EmptyState title="No party changes yet" description="Members who leave one party for another are listed here." className="py-6" />
  return (
    <ul className="divide-y divide-line">
      {rows.map((h) => (
        <li key={h.id} className="flex items-baseline gap-3 py-1.5 text-sm"><span className="num w-[68px] shrink-0 text-xs text-ink-3">{monthLabel(h.month, startYear)}</span><span className="min-w-0">{h.text.replace(/^Country [RDL]:\s*/, '')}</span></li>
      ))}
    </ul>
  )
}

export function ChamberTab({ country }: { country: CountryState }) {
  const connected = useConnected()
  return (
    <div className="grid grid-cols-3 gap-4">
      <Card title="Leadership" subtitle="Executive and congressional leaders" className="self-start"><Leadership country={country} /></Card>
      <div className="col-span-2 grid gap-4 self-start">
        <Card title="Faction balance" subtitle="Seats held by each faction in each chamber"><FactionBalance country={country} /></Card>
        {connected && <Card title="Party changes" subtitle="Members who changed party. Seats follow each member’s own party and faction."><PartyChanges country={country} /></Card>}
        <Card title="Committees" subtitle="Chairs and size"><Committees country={country} /></Card>
      </div>
    </div>
  )
}

const PAGE = 15

export function MembersTab({ country }: { country: CountryState }) {
  const startYear = useStartYear()
  const { all } = useFactions(country)
  const [q, setQ] = useState('')
  const [role, setRole] = useState('current')
  const [page, setPage] = useState(0)
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase()
    return Object.values(country.politicians)
      .filter((p) => (role === 'current' ? p.role !== 'former' : role === 'all' ? true : p.role === role))
      .filter((p) => !needle || `${p.name} ${all.get(p.faction)?.name ?? p.faction} ${p.district_profile.name}`.toLowerCase().includes(needle))
      .sort((a, b) => (ROLE_ORDER[a.role] ?? 9) - (ROLE_ORDER[b.role] ?? 9) || a.name.localeCompare(b.name))
  }, [country.politicians, q, role, all])
  const pages = Math.max(1, Math.ceil(rows.length / PAGE))
  const cur = Math.min(page, pages - 1)
  const slice = rows.slice(cur * PAGE, cur * PAGE + PAGE)
  return (
    <Card bodyClassName="p-0">
      <div className="flex items-center gap-3 border-b border-line p-3">
        <label className="relative block w-72">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
          <input value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} placeholder="Search name, faction or district" aria-label="Search members" className="h-8 w-full rounded-lg border border-line-strong bg-raised/70 pl-8 pr-2 text-sm text-ink placeholder:text-ink-3" />
        </label>
        <Select value={role} onChange={(e) => { setRole(e.target.value); setPage(0) }} aria-label="Filter by role">
          <option value="current">Current members</option>
          <option value="representative">Representatives</option>
          <option value="senator">Senators</option>
          <option value="former">Former members</option>
          <option value="all">Everyone</option>
        </Select>
      </div>
      <div className="px-3">
        {rows.length === 0 ? <EmptyState title="No members match" description="Try a different search or role." className="h-[450px]" /> : <table className="w-full table-fixed text-sm">
          <thead>
            <tr className="border-b border-line text-left text-xs text-ink-3">
              <th className="w-[26%] py-2 font-normal">Name</th><th className="w-[14%] font-normal">Role</th><th className="w-[16%] font-normal">Faction</th><th className="w-[20%] font-normal">District</th>
              <th className="num w-[8%] text-right font-normal">Terms</th><th className="num w-[8%] text-right font-normal">Loyalty</th><th className="w-[8%] pr-1 text-right font-normal">Term ends</th>
            </tr>
          </thead>
          <tbody>
            {slice.map((p) => (
              <tr key={p.id} className="h-10 border-b border-line last:border-0">
                <td className="truncate pr-2 font-medium text-ink" title={p.bio}>{p.name}</td>
                <td className="truncate text-ink-2">{titleCase(p.role)}</td>
                <td>{all.get(p.faction) ? <FactionTag faction={all.get(p.faction) as Faction} /> : p.faction}</td>
                <td className="truncate pr-2 text-ink-2">{p.district_profile.name}</td>
                <td className="num text-right text-ink-2">{p.terms_served}</td>
                <td className="num text-right text-ink-2">{formatNumber(p.loyalty * 100, 0)}%</td>
                <td className="num pr-1 text-right text-ink-2">{p.term_ends_month != null ? monthLabel(p.term_ends_month, startYear) : '–'}</td>
              </tr>
            ))}
            {Array.from({ length: PAGE - slice.length }).map((_, i) => <tr key={`pad${i}`} className="h-10" aria-hidden><td colSpan={7} /></tr>)}
          </tbody>
        </table>}
      </div>
      <div className="border-t border-line px-3"><Pager page={cur} pages={pages} onPage={setPage} total={rows.length} label="members" /></div>
    </Card>
  )
}
