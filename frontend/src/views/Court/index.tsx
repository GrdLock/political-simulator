import { useEffect, useMemo, useState } from 'react'
import { BookOpen, Search } from 'lucide-react'
import { api } from '../../api'
import { Badge, Button, Card, Drawer, EmptyState, ErrorState, PageHeader, Skeleton, Tabs } from '../../components'
import { useCountryState, useMeta, useStartYear } from '../../hooks'
import { titleCase } from '../../lib/format'
import { monthLabel } from '../../lib/time'
import type { CountryId } from '../../lib/countries'
import type { CountryState, CourtCase } from '../../types/contracts'
import { CountrySwitch, LongText, Markdown, Pager, Section, TagList, useLeverMap } from '../Capitol/shared'
import { Bench, JusticeDrawer, RULING, split, when } from './Bench'

type Tab = 'docket' | 'rulings' | 'precedents'

const DOCKET = [
  { stage: 'petition', label: 'Petitions', hint: 'Waiting for a decision on whether to hear the case' },
  { stage: 'granted', label: 'Granted', hint: 'Accepted for review, awaiting a ruling' },
  { stage: 'denied', label: 'Denied', hint: 'The court declined to hear the case' },
] as const

const PAGE = 6
const KIND_ORDER = { majority: 0, concurrence: 1, dissent: 2 }

export default function CourtView() {
  const [country, setCountry] = useState<CountryId>('R')
  const [tab, setTab] = useState<Tab>('docket')
  const [caseId, setCaseId] = useState<string | null>(null)
  const [justiceId, setJusticeId] = useState<string | null>(null)
  const [constitution, setConstitution] = useState(false)
  const state = useCountryState(country)

  return (
    <>
      <PageHeader
        title="Supreme Court"
        description="Nine seats, the docket by stage, rulings with their reasoning and the precedents they set."
        actions={
          <>
            <Button onClick={() => setConstitution(true)}><BookOpen size={14} />Constitution</Button>
            <CountrySwitch value={country} onChange={(c) => { setCountry(c); setCaseId(null); setJusticeId(null) }} />
          </>
        }
      />
      <div className="space-y-4 px-5 pt-4">
        {!state ? (
          <Card><EmptyState title="No run in progress" description="Start or load a run to see this country's court." /></Card>
        ) : (
          <>
            <Card country={country} bodyClassName="overflow-x-auto overflow-y-hidden py-3"><Bench country={state} onOpen={setJusticeId} /></Card>
            <Tabs
              id="court-tabs" value={tab} onChange={setTab}
              tabs={[
                { id: 'docket', label: `Docket (${Object.values(state.cases).filter((c) => c.stage !== 'decided').length})` },
                { id: 'rulings', label: `Rulings (${Object.values(state.cases).filter((c) => c.stage === 'decided').length})` },
                { id: 'precedents', label: `Precedents (${state.precedents.length})` },
              ]}
            />
            {tab === 'docket' && <Docket country={state} onOpen={setCaseId} />}
            {tab === 'rulings' && <Rulings country={state} onOpen={setCaseId} />}
            {tab === 'precedents' && <Precedents country={state} onOpen={setCaseId} />}
            <CaseDrawer country={state} id={caseId} onClose={() => setCaseId(null)} />
            <JusticeDrawer country={state} id={justiceId} onClose={() => setJusticeId(null)} />
          </>
        )}
      </div>
      <ConstitutionDrawer open={constitution} onClose={() => setConstitution(false)} />
    </>
  )
}

/* ---------- Docket ---------- */
function Docket({ country, onOpen }: { country: CountryState; onOpen: (id: string) => void }) {
  const startYear = useStartYear()
  const [shown, setShown] = useState<Record<string, number>>({})
  const by = useMemo(() => {
    const out: Record<string, CourtCase[]> = { petition: [], granted: [], denied: [] }
    for (const c of Object.values(country.cases)) out[c.stage]?.push(c)
    for (const k of Object.keys(out)) out[k].sort((a, b) => b.filed_month - a.filed_month || a.id.localeCompare(b.id))
    return out
  }, [country.cases])
  if (Object.values(by).every((l) => l.length === 0)) {
    return <Card><EmptyState title={Object.keys(country.cases).length ? 'No pending cases' : 'No cases yet'} description={Object.keys(country.cases).length ? 'Every case so far has been decided. See the Rulings tab.' : 'Challenges appear here once someone petitions the court to review a law.'} /></Card>
  }
  return (
    <div className="grid grid-cols-3 gap-4">
      {DOCKET.map((d) => {
        const list = by[d.stage]
        const limit = shown[d.stage] ?? PAGE
        return (
          <section key={d.stage} aria-label={d.label} className="flex h-[430px] flex-col rounded-xl border border-line bg-sunken">
            <header className="px-3 pb-2 pt-2.5">
              <div className="flex items-baseline justify-between"><h3 className="text-sm font-semibold text-ink">{d.label}</h3><span className="num rounded-full bg-raised px-1.5 text-xs text-ink-2">{list.length}</span></div>
              <p className="text-xs text-ink-3">{d.hint}</p>
            </header>
            <ul className="scroll-thin flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto px-2 pb-2">
              {list.slice(0, limit).map((c) => (
                <li key={c.id}>
                  <button type="button" onClick={() => onOpen(c.id)} className="flex h-[92px] w-full flex-col justify-between rounded-lg border border-line bg-raised/60 p-2.5 text-left hover:border-line-strong hover:bg-raised">
                    <span className="line-clamp-2 text-sm font-medium leading-snug text-ink">{c.name}</span>
                    <span className="truncate text-xs text-ink-3">{country.laws[c.law_id]?.title ?? 'Law no longer listed'}</span>
                    <span className="num text-xs text-ink-3">Filed {monthLabel(c.filed_month, startYear)}</span>
                  </button>
                </li>
              ))}
              {list.length === 0 && <li className="px-2 py-6 text-center text-xs text-ink-3">No cases</li>}
              {list.length > limit && (
                <li><button type="button" className="w-full rounded-md border border-dashed border-line-strong py-1.5 text-xs text-ink-2 hover:bg-raised" onClick={() => setShown((s) => ({ ...s, [d.stage]: limit + PAGE }))}>Show {Math.min(PAGE, list.length - limit)} more of {list.length - limit}</button></li>
              )}
            </ul>
          </section>
        )
      })}
    </div>
  )
}

/* ---------- Rulings ---------- */
function Rulings({ country, onOpen }: { country: CountryState; onOpen: (id: string) => void }) {
  const startYear = useStartYear()
  const [page, setPage] = useState(0)
  const list = useMemo(() => Object.values(country.cases).filter((c) => c.stage === 'decided').sort((a, b) => (b.decided_month ?? 0) - (a.decided_month ?? 0) || a.id.localeCompare(b.id)), [country.cases])
  if (!list.length) return <Card><EmptyState title="No rulings yet" description="Decisions appear here once the court rules on a granted case." /></Card>
  const pages = Math.ceil(list.length / PAGE)
  const cur = Math.min(page, pages - 1)
  return (
    <Card bodyClassName="p-0">
      <ul className="divide-y divide-line">
        {list.slice(cur * PAGE, cur * PAGE + PAGE).map((c) => {
          const r = c.ruling ? RULING[c.ruling] : undefined
          return (
            <li key={c.id}>
              <button type="button" onClick={() => onOpen(c.id)} className="grid h-[132px] w-full grid-cols-[1fr_1fr] gap-x-6 px-4 py-3 text-left hover:bg-sunken">
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="truncate text-sm font-semibold text-ink">{c.name}</span>
                    {r && <Badge tone={r.tone}>{r.label}</Badge>}
                    <Badge>{split(c.vote_split)}</Badge>
                  </div>
                  <div className="mt-0.5 text-xs text-ink-3">{country.laws[c.law_id]?.title ?? 'Law no longer listed'} · decided {when(c.decided_month ?? 0, startYear)}</div>
                  <p className="mt-1.5 line-clamp-3 text-xs text-ink-2">{c.question}</p>
                </div>
                <div className="min-w-0 space-y-1.5 text-xs">
                  <p className="line-clamp-2 text-ink-2"><span className="font-medium text-ink">Majority: </span>{c.majority_summary || 'Not recorded.'}</p>
                  <p className="line-clamp-2 text-ink-2"><span className="font-medium text-ink">Dissent: </span>{c.dissent_summary || 'None recorded.'}</p>
                </div>
              </button>
            </li>
          )
        })}
      </ul>
      <div className="border-t border-line px-4"><Pager page={cur} pages={pages} onPage={setPage} total={list.length} label="rulings" /></div>
    </Card>
  )
}

/* ---------- Precedents ---------- */
function Precedents({ country, onOpen }: { country: CountryState; onOpen: (id: string) => void }) {
  const startYear = useStartYear()
  const [q, setQ] = useState('')
  const [page, setPage] = useState(0)
  const list = useMemo(() => {
    const n = q.trim().toLowerCase()
    return country.precedents.filter((p) => !n || `${p.case_name} ${p.holding} ${p.tags.join(' ')}`.toLowerCase().includes(n)).sort((a, b) => b.month - a.month)
  }, [country.precedents, q])
  if (!country.precedents.length) return <Card><EmptyState title="No precedents yet" description="Each decided case adds a precedent that later rulings can cite." /></Card>
  const pages = Math.max(1, Math.ceil(list.length / 8))
  const cur = Math.min(page, pages - 1)
  return (
    <Card bodyClassName="p-0">
      <div className="border-b border-line p-3">
        <label className="relative block w-72">
          <Search size={14} className="absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
          <input value={q} onChange={(e) => { setQ(e.target.value); setPage(0) }} placeholder="Search case, holding or tag" aria-label="Search precedents" className="h-8 w-full rounded-lg border border-line-strong bg-raised/70 pl-8 pr-2 text-sm text-ink placeholder:text-ink-3" />
        </label>
      </div>
      {list.length === 0 ? <EmptyState title="No precedents match" className="h-[560px]" /> : (
        <ul className="divide-y divide-line">
          {list.slice(cur * 8, cur * 8 + 8).map((p) => (
            <li key={p.id}>
              <button type="button" onClick={() => onOpen(p.case_id)} className="block h-[70px] w-full px-4 py-2 text-left hover:bg-sunken">
                <div className="flex items-center justify-between gap-3"><span className="truncate text-sm font-medium text-ink">{p.case_name}</span><span className="num shrink-0 text-xs text-ink-3">{monthLabel(p.month, startYear)}</span></div>
                <p className="line-clamp-1 text-xs text-ink-2">{p.holding}</p>
                <div className="mt-1 flex gap-1 overflow-hidden">{p.tags.slice(0, 4).map((t) => <Badge key={t} className="!py-0">{titleCase(t)}</Badge>)}</div>
              </button>
            </li>
          ))}
        </ul>
      )}
      <div className="border-t border-line px-4"><Pager page={cur} pages={pages} onPage={setPage} total={list.length} label="precedents" /></div>
    </Card>
  )
}

/* ---------- Case drawer ---------- */
function CaseDrawer({ country, id, onClose }: { country: CountryState; id: string | null; onClose: () => void }) {
  const meta = useMeta()
  const startYear = useStartYear()
  const levers = useLeverMap(meta)
  const live = id ? country.cases[id] : undefined
  const [keep, setKeep] = useState<CourtCase | undefined>(undefined)
  if (live && live !== keep) setKeep(live)
  const c = live ?? keep
  const r = c?.ruling ? RULING[c.ruling] : undefined
  const opinions = useMemo(() => (c ? c.opinions.slice().sort((a, b) => KIND_ORDER[a.kind] - KIND_ORDER[b.kind]) : []), [c])
  const cited = useMemo(() => (c ? c.cited_precedents.map((pid) => country.precedents.find((p) => p.id === pid || p.case_id === pid)).filter(Boolean) : []), [c, country.precedents])

  return (
    <Drawer open={!!live} onClose={onClose} title={c?.name ?? 'Case'} width={720}>
      {c && (
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={c.stage === 'decided' ? 'accent' : 'neutral'}>{titleCase(c.stage)}</Badge>
            {r && <Badge tone={r.tone}>{r.label}</Badge>}
            {c.vote_split && <Badge>Vote {split(c.vote_split)}</Badge>}
            <span className="text-xs text-ink-3">Filed {monthLabel(c.filed_month, startYear)}{c.decided_month != null ? `, decided ${monthLabel(c.decided_month, startYear)}` : ''}</span>
          </div>
          <p className="mt-3 text-sm text-ink-2">Challenge to <span className="font-medium text-ink">{country.laws[c.law_id]?.title ?? c.law_id}</span></p>
          {c.constitutional_tags.length > 0 && <div className="mt-2"><TagList tags={c.constitutional_tags} /></div>}
          <Section title="Question presented"><p className="text-sm leading-relaxed text-ink-2">{c.question}</p></Section>

          {c.stage === 'decided' ? (
            <>
              <Section title="Majority"><LongText text={c.majority_summary} lines={6} /></Section>
              <Section title="Dissent"><LongText text={c.dissent_summary || 'No dissent recorded.'} lines={6} /></Section>
              <Section title="Struck provisions" hint={c.struck_levers.length ? String(c.struck_levers.length) : undefined}>
                {c.struck_levers.length === 0 ? <p className="text-sm text-ink-3">No provisions were struck.</p> : (
                  <ul className="divide-y divide-line rounded-lg border border-line">
                    {c.struck_levers.map((l) => <li key={l} className="px-3 py-2 text-sm text-ink">{levers.get(l)?.name ?? titleCase(l)}</li>)}
                  </ul>
                )}
              </Section>
              <Section title="Opinions" hint={opinions.length ? String(opinions.length) : undefined}>
                {opinions.length === 0 ? <p className="text-sm text-ink-3">Full opinions are not recorded for this case.</p> : (
                  <ul className="space-y-2">
                    {opinions.map((o) => (
                      <li key={o.id} className="rounded-lg border border-line px-3 py-2">
                        <div className="mb-1 flex flex-wrap items-center gap-2">
                          <span className="text-sm font-medium text-ink">{country.justices[o.justice_id]?.name ?? o.justice_id}</span>
                          <Badge tone={o.kind === 'dissent' ? 'bad' : o.kind === 'majority' ? 'accent' : 'neutral'}>{titleCase(o.kind)}</Badge>
                          <span className="text-xs text-ink-3">Voted: {RULING[o.vote]?.label ?? o.vote}</span>
                        </div>
                        <LongText text={o.text} lines={5} />
                      </li>
                    ))}
                  </ul>
                )}
              </Section>
              <Section title="Precedents cited">
                {cited.length === 0 ? <p className="text-sm text-ink-3">No earlier cases were cited.</p> : (
                  <ul className="space-y-1.5">
                    {cited.map((p) => p && <li key={p.id} className="text-sm text-ink-2"><span className="font-medium text-ink">{p.case_name}</span>: {p.holding}</li>)}
                  </ul>
                )}
              </Section>
            </>
          ) : (
            <p className="mt-6 rounded-lg border border-line bg-sunken px-3 py-2.5 text-sm text-ink-2">
              {c.stage === 'petition' ? 'The court has not yet decided whether to hear this case.' : c.stage === 'granted' ? 'The court is hearing this case. Opinions appear once it rules.' : 'The court declined to hear this case, so the law stands as written.'}
              {c.cert_votes.length > 0 && ` ${c.cert_votes.length} ${c.cert_votes.length === 1 ? 'justice' : 'justices'} voted to hear it.`}
            </p>
          )}
        </div>
      )}
    </Drawer>
  )
}

/* ---------- Constitution ---------- */
function ConstitutionDrawer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const [state, setState] = useState<{ status: 'idle' | 'loading' | 'error' | 'ok'; text: string; error?: string }>({ status: 'idle', text: '' })
  const [attempt, setAttempt] = useState(0)
  useEffect(() => {
    if (!open || (state.status === 'ok' && attempt === 0)) return
    let live = true
    setState({ status: 'loading', text: '' })
    api.doc('constitution').then(
      (d) => live && setState({ status: 'ok', text: d.markdown }),
      (e: unknown) => live && setState({ status: 'error', text: '', error: e instanceof Error ? e.message : 'The request failed.' }),
    )
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, attempt])
  return (
    <Drawer open={open} onClose={onClose} title="Constitution" width={640}>
      {state.status === 'loading' && <div aria-busy="true" className="space-y-3"><Skeleton className="h-6 w-2/3" /><Skeleton className="h-4" /><Skeleton className="h-4" /><Skeleton className="h-4 w-5/6" /></div>}
      {state.status === 'error' && <ErrorState title="Could not load the constitution" message={state.error} onRetry={() => setAttempt((a) => a + 1)} />}
      {state.status === 'ok' && <Markdown text={state.text} />}
    </Drawer>
  )
}
