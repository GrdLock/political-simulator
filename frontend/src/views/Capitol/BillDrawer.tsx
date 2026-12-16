import { useMemo, useState } from 'react'
import { Badge, Drawer, FactionTag } from '../../components'
import { useMeta, useStartYear } from '../../hooks'
import { monthLabel } from '../../lib/time'
import { titleCase } from '../../lib/format'
import { cn } from '../../lib/cn'
import type { Bill, CountryState, Faction, Politician, Vote } from '../../types/contracts'
import { LeverChangeList, LongText, Section, TagList, formatBudget, useLeverMap } from './shared'

export type StageGroupId = 'drafted' | 'committee' | 'floor' | 'other' | 'president' | 'enacted' | 'died'

export const STAGE_GROUPS: { id: StageGroupId; label: string; hint: string; stages: Bill['stage'][] }[] = [
  { id: 'drafted', label: 'Drafted', hint: 'Written or introduced', stages: ['drafted', 'introduced'] },
  { id: 'committee', label: 'Committee', hint: 'Referred, marked up or voted on in committee', stages: ['referred', 'committee_markup', 'committee_vote'] },
  { id: 'floor', label: 'Floor', hint: 'Scheduled, debated or voted on by the first chamber', stages: ['scheduled', 'floor_debate', 'floor_vote'] },
  { id: 'other', label: 'Other chamber and conference', hint: 'Second chamber or conference between the chambers', stages: ['other_chamber', 'conference'] },
  { id: 'president', label: 'President', hint: 'Awaiting signature, vetoed or in an override vote', stages: ['presented', 'vetoed', 'override_vote'] },
  { id: 'enacted', label: 'Enacted', hint: 'Signed into law', stages: ['signed', 'enacted'] },
  { id: 'died', label: 'Died', hint: 'Failed or expired', stages: ['died'] },
]

export const stageGroupOf = (stage: Bill['stage']): StageGroupId => STAGE_GROUPS.find((g) => g.stages.includes(stage))?.id ?? 'drafted'

export const chamberLabel = (c: string | null | undefined) => (c === 'house' ? 'House' : c === 'senate' ? 'Senate' : '')

function MemberDots({ vote, tallyFaction, country, factions }: { vote: Vote; tallyFaction: string; country: CountryState; factions: Map<string, Faction> }) {
  const f = factions.get(tallyFaction)
  const color = f?.color ?? 'var(--ink-3)'
  const members = Object.entries(vote.member_votes)
    .filter(([id]) => country.politicians[id]?.faction === tallyFaction)
    .sort((a, b) => ['yea', 'nay', 'abstain'].indexOf(a[1]) - ['yea', 'nay', 'abstain'].indexOf(b[1]))
  return (
    <div className="mt-1.5 flex flex-wrap gap-1">
      {members.map(([id, v]) => {
        const name = country.politicians[id]?.name ?? id
        const label = `${name}: ${v === 'yea' ? 'yea' : v === 'nay' ? 'nay' : 'abstained'}`
        return (
          <span
            key={id}
            title={label}
            aria-label={label}
            className={cn('inline-block rounded-full', v === 'abstain' ? 'h-1.5 w-1.5 self-center bg-ink-3/60' : 'h-3 w-3', vote.contested_member_ids.includes(id) && 'ring-1 ring-offset-1 ring-offset-[var(--surface-solid)] ring-[var(--ink-2)]')}
            style={v === 'yea' ? { background: color } : v === 'nay' ? { border: `2px solid ${color}` } : undefined}
          />
        )
      })}
    </div>
  )
}

export function VoteBlock({ vote, country, factions, defaultOpen }: { vote: Vote; country: CountryState; factions: Map<string, Faction>; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen)
  const [allReasons, setAllReasons] = useState(false)
  const startYear = useStartYear()
  const total = vote.yeas + vote.nays
  const rationales = Object.entries(vote.rationales)
  const shown = allReasons ? rationales : rationales.slice(0, 4)
  return (
    <div className="rounded-lg border border-line">
      <button type="button" className="flex w-full items-center justify-between gap-3 px-3 py-2 text-left" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="min-w-0">
          <span className="block truncate text-sm font-medium text-ink">{titleCase(vote.stage)} vote, {vote.chamber === 'house' ? 'House' : 'Senate'}</span>
          <span className="text-xs text-ink-3">{monthLabel(vote.month, startYear)} · {vote.subject}</span>
        </span>
        <span className="flex shrink-0 items-center gap-2">
          <span className="num text-sm text-ink">{vote.yeas}–{vote.nays}</span>
          <Badge tone={vote.result === 'passed' ? 'good' : 'bad'}>{vote.result === 'passed' ? 'Passed' : 'Failed'}</Badge>
        </span>
      </button>
      {open && (
        <div className="border-t border-line px-3 pb-3 pt-2">
          <div className="mb-2 flex items-center gap-2 text-xs text-ink-2">
            <div className="flex h-2 flex-1 overflow-hidden rounded-full bg-sunken" role="img" aria-label={`${vote.yeas} yea, ${vote.nays} nay, threshold ${vote.threshold}`}>
              <div className="bg-accent" style={{ width: `${total ? (vote.yeas / total) * 100 : 0}%` }} />
              <div className="ml-0.5 bg-ink-3/50" style={{ width: `${total ? (vote.nays / total) * 100 : 0}%` }} />
            </div>
            <span className="num shrink-0">Needs {vote.threshold}</span>
          </div>
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-ink-3"><th className="pb-1 font-normal">Faction</th><th className="pb-1 text-right font-normal">Yea</th><th className="pb-1 text-right font-normal">Nay</th><th className="pb-1 text-right font-normal">Abstain</th></tr>
            </thead>
            <tbody>
              {vote.tally.map((t) => {
                const f = factions.get(t.faction)
                return (
                  <tr key={t.faction} className="align-top">
                    <td className="pb-2 pr-2">
                      {f ? <FactionTag faction={f} /> : <span className="text-ink-2">{t.faction}</span>}
                      <MemberDots vote={vote} tallyFaction={t.faction} country={country} factions={factions} />
                    </td>
                    <td className="num py-0.5 text-right text-ink">{t.yea}</td>
                    <td className="num py-0.5 text-right text-ink">{t.nay}</td>
                    <td className="num py-0.5 text-right text-ink-2">{t.abstain}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
          <p className="mb-2 mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-ink-3">
            <span className="inline-flex items-center gap-1"><span className="inline-block h-2.5 w-2.5 rounded-full bg-ink-2" />Yea</span>
            <span className="inline-flex items-center gap-1"><span className="inline-block h-2.5 w-2.5 rounded-full border-2 border-ink-2" />Nay</span>
            <span className="inline-flex items-center gap-1"><span className="inline-block h-1.5 w-1.5 rounded-full bg-ink-3/60" />Abstain</span>
            <span className="inline-flex items-center gap-1"><span className="inline-block h-2.5 w-2.5 rounded-full ring-1 ring-ink-2 ring-offset-1 ring-offset-[var(--surface-solid)]" />Contested, decided by the model</span>
          </p>
          {rationales.length > 0 && (
            <div>
              <div className="mb-1 text-xs font-medium text-ink-2">Sampled rationales</div>
              <ul className="space-y-2">
                {shown.map(([id, text]) => {
                  const p: Politician | undefined = country.politicians[id]
                  const v = vote.member_votes[id]
                  return (
                    <li key={id} className="rounded-md bg-sunken px-2.5 py-1.5 text-xs">
                      <div className="mb-0.5 flex flex-wrap items-center gap-2 text-ink">
                        <span className="font-medium">{p?.name ?? id}</span>
                        {p && factions.get(p.faction) && <FactionTag faction={factions.get(p.faction)!} />}
                        {v && <span className="text-ink-3">{v === 'yea' ? 'Voted yea' : v === 'nay' ? 'Voted nay' : 'Abstained'}</span>}
                      </div>
                      <p className="break-words text-ink-2">{text}</p>
                    </li>
                  )
                })}
              </ul>
              {rationales.length > 4 && (
                <button type="button" className="mt-1 text-xs font-medium text-accent-ink hover:underline" onClick={() => setAllReasons((a) => !a)}>
                  {allReasons ? 'Show fewer' : `Show all ${rationales.length} rationales`}
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export function BillDrawer({ country, billId, onClose }: { country: CountryState; billId: string | null; onClose: () => void }) {
  const meta = useMeta()
  const startYear = useStartYear()
  const levers = useLeverMap(meta)
  const factions = useMemo(() => new Map(meta.factions.map((f) => [f.id, f])), [meta.factions])
  const bill = billId ? country.bills[billId] : undefined
  const [lastId, setLastId] = useState<string | null>(null)
  const [keep, setKeep] = useState<Bill | undefined>(undefined)
  // keep the last bill rendered while the drawer animates out
  if (bill && (lastId !== billId || keep !== bill)) { setLastId(billId); setKeep(bill) }
  const b = bill ?? keep
  const name = (id: string) => country.politicians[id]?.name ?? id
  const votes = useMemo(() => (b ? b.vote_ids.map((id) => country.votes[id]).filter(Boolean).sort((x, y) => x.month - y.month) : []), [b, country.votes])

  return (
    <Drawer open={!!bill} onClose={onClose} title={b?.title ?? 'Bill'} width={720}>
      {b && (
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={b.stage === 'died' || b.stage === 'vetoed' ? 'bad' : b.stage === 'enacted' || b.stage === 'signed' ? 'good' : 'accent'}>{titleCase(b.stage)}</Badge>
            {b.is_budget && <Badge>Budget bill</Badge>}
            <Badge>Originated in the {chamberLabel(b.origin_chamber)}</Badge>
            <span className="text-xs text-ink-3">Introduced {monthLabel(b.introduced_month, startYear)}</span>
          </div>
          <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
            <dt className="text-ink-3">Sponsor</dt><dd className="text-ink">{name(b.sponsor_id)}</dd>
            <dt className="text-ink-3">Cosponsors</dt><dd className="text-ink-2">{b.cosponsors.length ? `${b.cosponsors.length}: ${b.cosponsors.slice(0, 6).map(name).join(', ')}${b.cosponsors.length > 6 ? ', and others' : ''}` : 'None'}</dd>
            <dt className="text-ink-3">Committee</dt><dd className="text-ink-2">{b.committee ? (country.institutions.committees[b.committee]?.name ?? titleCase(b.committee)) : 'Not referred'}</dd>
          </dl>
          {b.constitutional_tags.length > 0 && <div className="mt-2"><TagList tags={b.constitutional_tags} /></div>}
          {b.stage === 'died' && b.died_reason && <p className="mt-3 rounded-lg border border-line bg-sunken px-3 py-2 text-sm text-ink-2">Died: {b.died_reason}</p>}

          <Section title="Summary"><p className="text-sm leading-relaxed text-ink-2">{b.summary || 'No summary recorded.'}</p></Section>
          <Section title="Bill text"><LongText text={b.text} lines={7} /></Section>

          <Section title="Compiled policy changes" hint={b.compiled ? formatBudget(b.compiled.budget_impact_estimate) : undefined}>
            {b.compiled ? (
              <>
                <LeverChangeList changes={b.compiled.lever_changes} levers={levers} empty="This bill compiles to no instrument changes." />
                {b.compiled.validation_errors.length > 0 && (
                  <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-warn">{b.compiled.validation_errors.map((e, i) => <li key={i}>{e}</li>)}</ul>
                )}
              </>
            ) : <p className="text-sm text-ink-3">Not compiled yet. Policy changes are compiled once the bill is drafted in full.</p>}
          </Section>

          <Section title="Amendments" hint={b.amendments.length ? `${b.amendments.length}` : undefined}>
            {b.amendments.length === 0 ? <p className="text-sm text-ink-3">No amendments offered.</p> : (
              <ul className="space-y-2">
                {b.amendments.map((a) => (
                  <li key={a.id} className="rounded-lg border border-line px-3 py-2 text-sm">
                    <div className="mb-0.5 flex flex-wrap items-center gap-2 text-xs text-ink-3">
                      <Badge tone={a.adopted ? 'good' : 'neutral'}>{a.adopted ? 'Adopted' : 'Not adopted'}</Badge>
                      <span>{name(a.sponsor_id)}, {chamberLabel(a.chamber)}, {monthLabel(a.month, startYear)}</span>
                    </div>
                    <LongText text={a.text} lines={3} />
                  </li>
                ))}
              </ul>
            )}
          </Section>

          <Section title="History">
            {b.history.length === 0 ? <p className="text-sm text-ink-3">No stage changes yet.</p> : (
              <ol className="relative ml-1.5 border-l border-line-strong pl-4">
                {b.history.map((h, i) => (
                  <li key={i} className="relative pb-2.5 last:pb-0">
                    <span aria-hidden className="absolute -left-[21px] top-1.5 h-2 w-2 rounded-full bg-ink-3" />
                    <div className="text-sm text-ink">{titleCase(h.stage)}{h.chamber ? <span className="text-ink-3"> · {chamberLabel(h.chamber)}</span> : null}</div>
                    <div className="text-xs text-ink-3">{monthLabel(h.month, startYear)}{h.note ? ` · ${h.note}` : ''}</div>
                  </li>
                ))}
              </ol>
            )}
          </Section>

          <Section title="Votes" hint={votes.length ? `${votes.length}` : undefined}>
            {votes.length === 0 ? <p className="text-sm text-ink-3">No votes held yet.</p> : (
              <div className="space-y-2">{votes.map((v, i) => <VoteBlock key={v.id} vote={v} country={country} factions={factions} defaultOpen={i === votes.length - 1} />)}</div>
            )}
          </Section>

          <Section title="Debate excerpts">
            {b.debate.length === 0 ? <p className="text-sm text-ink-3">No debate recorded.</p> : (
              <ul className="space-y-2">
                {b.debate.map((d, i) => (
                  <li key={i} className="rounded-lg border border-line px-3 py-2">
                    <div className="mb-1 flex flex-wrap items-center gap-2 text-xs">
                      <span className="text-sm font-medium text-ink">{d.speaker_name}</span>
                      {factions.get(d.faction) && <FactionTag faction={factions.get(d.faction)!} />}
                      <Badge tone={d.stance === 'for' ? 'good' : d.stance === 'against' ? 'bad' : 'neutral'}>{d.stance === 'for' ? 'For' : d.stance === 'against' ? 'Against' : 'Mixed'}</Badge>
                    </div>
                    <p className="break-words text-sm leading-relaxed text-ink-2">{d.text}</p>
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
