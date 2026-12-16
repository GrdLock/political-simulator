import { useMemo, useState } from 'react'
import { ArrowDown, ArrowUp, Search } from 'lucide-react'
import { Badge, Card, CountryTag, Drawer, EmptyState, PageHeader, SegmentedControl, Select } from '../../components'
import { useMeta, useStartYear, useVisibleMeta } from '../../hooks'
import { useSim } from '../../stores/sim'
import { COUNTRY_IDS, COUNTRY_NAMES, type CountryId } from '../../lib/countries'
import { titleCase } from '../../lib/format'
import { domainLabel } from '../../lib/world'
import { lawDomains } from '../../lib/laws'
import { monthLabel } from '../../lib/time'
import { cn } from '../../lib/cn'
import type { Law } from '../../types/contracts'
import { VoteBlock } from '../Capitol/BillDrawer'
import { LeverChangeList, LongText, Pager, Section, TagList, formatBudget, useLeverMap } from '../Capitol/shared'
import { Attribution } from './Attribution'

const STATUS: Record<Law['status'], { label: string; tone: 'good' | 'bad' | 'warn' | 'neutral' }> = {
  active: { label: 'In force', tone: 'good' },
  struck: { label: 'Struck', tone: 'bad' },
  partially_struck: { label: 'Partly struck', tone: 'warn' },
  repealed: { label: 'Repealed', tone: 'neutral' },
}
const SOURCE: Record<Law['source'], string> = { bill: 'Bill', executive_order: 'Executive order' }

type SortKey = 'title' | 'country' | 'enacted' | 'status' | 'budget'
const PAGE = 15

function Th({ k, sort, onSort, children, className }: { k: SortKey; sort: { key: SortKey; dir: 1 | -1 }; onSort: (k: SortKey) => void; children: string; className?: string }) {
  return (
    <th className={cn('font-normal', className)} aria-sort={sort.key === k ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}>
      <button type="button" onClick={() => onSort(k)} className={cn('inline-flex items-center gap-1 py-2 hover:text-ink', sort.key === k && 'text-ink')}>
        {children}
        {sort.key === k && (sort.dir === 1 ? <ArrowUp size={12} /> : <ArrowDown size={12} />)}
      </button>
    </th>
  )
}

interface Row { law: Law; domains: string[]; domainText: string }

export default function LawsView() {
  const meta = useMeta()
  const vmeta = useVisibleMeta()
  const startYear = useStartYear()
  const countries = useSim((s) => s.world?.countries)
  const [q, setQ] = useState('')
  const [country, setCountry] = useState<'all' | CountryId>('all')
  const [domain, setDomain] = useState('all')
  const [status, setStatus] = useState('all')
  const [source, setSource] = useState('all')
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: 'enacted', dir: -1 })
  const [page, setPage] = useState(0)
  const [open, setOpen] = useState<{ country: CountryId; id: string } | null>(null)

  const rows = useMemo<Row[]>(() => {
    const out: Row[] = []
    for (const c of COUNTRY_IDS) {
      for (const law of Object.values(countries?.[c]?.laws ?? {})) {
        const domains = lawDomains(law, meta)
        out.push({ law, domains, domainText: domains.map(domainLabel).join(', ') })
      }
    }
    return out
  }, [countries, meta])

  const filtered = useMemo(() => {
    const needle = q.trim().toLowerCase()
    const k = sort.key
    const val = (r: Row): string | number => k === 'title' ? r.law.title.toLowerCase() : k === 'country' ? r.law.country : k === 'enacted' ? r.law.enacted_month : k === 'status' ? r.law.status : r.law.budget_impact_estimate
    return rows
      .filter((r) => (country === 'all' || r.law.country === country) && (domain === 'all' || r.domains.includes(domain as never)) && (status === 'all' || r.law.status === status) && (source === 'all' || r.law.source === source))
      .filter((r) => !needle || `${r.law.title} ${r.law.summary} ${r.domainText}`.toLowerCase().includes(needle))
      .sort((a, b) => { const x = val(a), y = val(b); return (x < y ? -1 : x > y ? 1 : 0) * sort.dir || a.law.id.localeCompare(b.law.id) })
  }, [rows, q, country, domain, status, source, sort])

  const pages = Math.max(1, Math.ceil(filtered.length / PAGE))
  const cur = Math.min(page, pages - 1)
  const slice = filtered.slice(cur * PAGE, cur * PAGE + PAGE)
  const reset = <T,>(set: (v: T) => void) => (v: T) => { set(v); setPage(0) }
  const domainOptions = useMemo(() => Array.from(new Set(vmeta.levers.map((l) => l.domain))), [vmeta.levers])
  const toggleSort = (key: SortKey) => setSort((s) => (s.key === key ? { key, dir: (s.dir * -1) as 1 | -1 } : { key, dir: key === 'title' || key === 'country' ? 1 : -1 }))

  const selected = open ? countries?.[open.country]?.laws[open.id] : undefined

  return (
    <>
      <PageHeader title="Laws" description="Every law enacted by a bill or executive order, in force or struck down, with the policy changes it compiled to and its estimated effect." />
      <div className="px-5 pt-4">
        <Card bodyClassName="p-0">
          <div className="flex flex-wrap items-center gap-3 border-b border-line p-3">
            <label className="relative block w-72">
              <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
              <input value={q} onChange={(e) => reset(setQ)(e.target.value)} placeholder="Search title, summary or domain" aria-label="Search laws" className="h-8 w-full rounded-lg border border-line-strong bg-raised/70 pl-8 pr-2 text-sm text-ink placeholder:text-ink-3" />
            </label>
            <SegmentedControl
              label="Country" value={country} onChange={reset(setCountry)}
              options={[{ value: 'all' as const, label: 'All' }, ...COUNTRY_IDS.map((c) => ({ value: c, label: <CountryTag country={c} className="text-sm" /> }))]}
            />
            <Select value={domain} onChange={(e) => reset(setDomain)(e.target.value)} aria-label="Filter by domain">
              <option value="all">All domains</option>
              {domainOptions.map((d) => <option key={d} value={d}>{domainLabel(d)}</option>)}
            </Select>
            <Select value={status} onChange={(e) => reset(setStatus)(e.target.value)} aria-label="Filter by status">
              <option value="all">Any status</option>
              {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </Select>
            <Select value={source} onChange={(e) => reset(setSource)(e.target.value)} aria-label="Filter by source">
              <option value="all">Any source</option>
              {Object.entries(SOURCE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </Select>
          </div>
          <div className="px-3">
            {filtered.length === 0 ? (
              <EmptyState
                className="h-[640px]"
                title={rows.length === 0 ? 'No laws yet' : 'No laws match these filters'}
                description={rows.length === 0 ? 'Laws appear here once a bill is signed or an executive order is issued.' : 'Clear the search or relax a filter.'}
              />
            ) : (
              <table className="w-full table-fixed text-sm">
                <thead>
                  <tr className="border-b border-line text-left text-xs text-ink-3">
                    <Th sort={sort} onSort={toggleSort} k="title" className="w-[34%]">Law</Th>
                    <Th sort={sort} onSort={toggleSort} k="country" className="w-[11%]">Country</Th>
                    <th className="w-[16%] font-normal">Domain</th>
                    <Th sort={sort} onSort={toggleSort} k="status" className="w-[12%]">Status</Th>
                    <th className="w-[11%] font-normal">Source</th>
                    <Th sort={sort} onSort={toggleSort} k="enacted" className="w-[8%]">Enacted</Th>
                    <Th sort={sort} onSort={toggleSort} k="budget" className="w-[8%] text-right">Budget</Th>
                  </tr>
                </thead>
                <tbody>
                  {slice.map(({ law, domains }) => (
                    <tr key={`${law.country}-${law.id}`} className="h-[52px] cursor-pointer border-b border-line last:border-0 hover:bg-sunken" onClick={() => setOpen({ country: law.country, id: law.id })}>
                      <td className="pr-3">
                        <button type="button" className="block w-full text-left" onClick={(e) => { e.stopPropagation(); setOpen({ country: law.country, id: law.id }) }}>
                          <span className="block truncate font-medium text-ink">{law.title}</span>
                          <span className="block truncate text-xs text-ink-3">{law.summary}</span>
                        </button>
                      </td>
                      <td><CountryTag country={law.country} full={false} /></td>
                      <td className="truncate pr-2 text-ink-2" title={domains.map(domainLabel).join(', ')}>{domains.length ? `${domainLabel(domains[0])}${domains.length > 1 ? ` +${domains.length - 1}` : ''}` : 'Budget only'}</td>
                      <td><Badge tone={STATUS[law.status].tone}>{STATUS[law.status].label}</Badge></td>
                      <td className="truncate text-ink-2">{SOURCE[law.source]}</td>
                      <td className="num whitespace-nowrap text-ink-2">{monthLabel(law.enacted_month, startYear)}</td>
                      <td className="num pr-1 text-right text-ink-2" title="Percent of GDP per year">{Math.abs(law.budget_impact_estimate) < 0.005 ? '–' : `${law.budget_impact_estimate > 0 ? '+' : '−'}${Math.abs(law.budget_impact_estimate).toFixed(2)}%`}</td>
                    </tr>
                  ))}
                  {Array.from({ length: PAGE - slice.length }).map((_, i) => <tr key={`p${i}`} className="h-[52px]" aria-hidden><td colSpan={7} /></tr>)}
                </tbody>
              </table>
            )}
          </div>
          <div className="border-t border-line px-3"><Pager page={cur} pages={pages} onPage={setPage} total={filtered.length} label="laws" /></div>
        </Card>
      </div>
      <LawDrawer law={selected} onClose={() => setOpen(null)} />
    </>
  )
}

function LawDrawer({ law, onClose }: { law: Law | undefined; onClose: () => void }) {
  const meta = useMeta()
  const startYear = useStartYear()
  const levers = useLeverMap(meta)
  const countries = useSim((s) => s.world?.countries)
  const factions = useMemo(() => new Map(meta.factions.map((f) => [f.id, f])), [meta.factions])
  const [keep, setKeep] = useState<Law | undefined>(undefined)
  if (law && law !== keep) setKeep(law)
  const l = law ?? keep
  const cs = l ? countries?.[l.country] : undefined
  const bill = l?.bill_id && cs ? cs.bills[l.bill_id] : undefined
  const votes = useMemo(() => (bill && cs ? bill.vote_ids.map((id) => cs.votes[id]).filter(Boolean).sort((a, b) => a.month - b.month) : []), [bill, cs])
  const order = l && cs ? Object.values(cs.executive_orders).find((e) => e.law_id === l.id) : undefined

  return (
    <Drawer open={!!law} onClose={onClose} title={l?.title ?? 'Law'} width={720}>
      {l && cs && (
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <CountryTag country={l.country} full />
            <Badge tone={STATUS[l.status].tone}>{STATUS[l.status].label}</Badge>
            <Badge>{SOURCE[l.source]}</Badge>
          </div>
          <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-ink-3">Enacted</dt><dd className="text-ink">{monthLabel(l.enacted_month, startYear)}</dd>
            <dt className="text-ink-3">Takes effect</dt><dd className="text-ink">{monthLabel(l.effective_month, startYear)}{l.effective_month > l.enacted_month ? '' : ' (immediately)'}</dd>
            {l.ended_month != null && <><dt className="text-ink-3">Ended</dt><dd className="text-ink">{monthLabel(l.ended_month, startYear)}</dd></>}
            <dt className="text-ink-3">Budget effect</dt><dd className="text-ink">{formatBudget(l.budget_impact_estimate)}</dd>
          </dl>
          {l.constitutional_tags.length > 0 && <div className="mt-2"><TagList tags={l.constitutional_tags} /></div>}

          <Section title="Summary"><p className="text-sm leading-relaxed text-ink-2">{l.summary || 'No summary recorded.'}</p></Section>

          <Section title="Effect attribution" hint="Estimated by re-running the model">
            <Attribution key={l.id} law={l} />
          </Section>

          <Section title="Policy changes" hint="Old to new">
            <LeverChangeList changes={l.lever_changes} levers={levers} empty="This law changes no policy instruments directly." />
            {l.lever_changes.some((c) => c.phase_in_years > 0) && <p className="mt-1.5 text-xs text-ink-3">Phased changes move gradually from the old value to the new one, starting when the law takes effect.</p>}
          </Section>

          <Section title="Text"><LongText text={l.text} lines={8} /></Section>

          <Section title="Vote history">
            {votes.length > 0 ? (
              <div className="space-y-2">{votes.map((v, i) => <VoteBlock key={v.id} vote={v} country={cs} factions={factions} defaultOpen={i === votes.length - 1} />)}</div>
            ) : order ? (
              <p className="text-sm text-ink-3">Issued as an executive order by {cs.politicians[order.president_id]?.name ?? 'the president'} in {monthLabel(order.month, startYear)}. Executive orders do not go to a legislative vote.</p>
            ) : <p className="text-sm text-ink-3">No votes recorded for this law.</p>}
          </Section>

          <Section title="Court history">
            {l.court_history.length === 0 ? <p className="text-sm text-ink-3">No court challenges.</p> : (
              <ul className="space-y-2">
                {l.court_history.map((h, i) => (
                  <li key={`${h.case_id}-${i}`} className="rounded-lg border border-line px-3 py-2">
                    <div className="mb-0.5 flex items-center justify-between gap-2 text-xs text-ink-3">
                      <span>{cs.cases[h.case_id]?.name ?? h.case_id}</span><span>{monthLabel(h.month, startYear)}</span>
                    </div>
                    <div className="text-sm font-medium text-ink">{titleCase(h.ruling)}</div>
                    <p className="text-sm text-ink-2">{h.summary}</p>
                  </li>
                ))}
              </ul>
            )}
          </Section>
          <p className="mt-6 text-2xs text-ink-3">{COUNTRY_NAMES[l.country]} · {l.id}</p>
        </div>
      )}
    </Drawer>
  )
}
