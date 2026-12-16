import { useMemo, useState } from 'react'
import { AlertTriangle } from 'lucide-react'
import { Badge, Card, EmptyState, PageHeader, Stat, Tabs } from '../../components'
import { useCountryState, useMeta } from '../../hooks'
import { COUNTRY_NAMES, PARTY_NAMES, type CountryId } from '../../lib/countries'
import { BillDrawer } from './BillDrawer'
import { ChamberTab, MembersTab } from './Chamber'
import { Kanban } from './Kanban'
import { CountrySwitch } from './shared'

type Tab = 'bills' | 'chamber' | 'members'

export default function CapitolView() {
  const meta = useMeta()
  const [country, setCountry] = useState<CountryId>('R')
  const [tab, setTab] = useState<Tab>('bills')
  const [billId, setBillId] = useState<string | null>(null)
  const state = useCountryState(country)
  const info = meta.countries.find((c) => c.id === country)

  const counts = useMemo(() => {
    const bills = state ? Object.values(state.bills) : []
    const done = bills.filter((b) => b.stage === 'enacted' || b.stage === 'signed').length
    const died = bills.filter((b) => b.stage === 'died').length
    return { total: bills.length, done, died, active: bills.length - done - died }
  }, [state])

  const president = state?.institutions.president_id ? state.politicians[state.institutions.president_id]?.name : undefined

  return (
    <>
      <PageHeader
        title="Capitol"
        description="Bills by stage, votes by faction, leadership and seat balance for each country."
        actions={<CountrySwitch value={country} onChange={(c) => { setCountry(c); setBillId(null) }} />}
      />
      <div className="space-y-4 px-5 pt-4">
        {!state ? (
          <Card><EmptyState title="No run in progress" description="Start or load a run to see this country's legislature." /></Card>
        ) : (
          <>
            {state.institutions.shutdown_active && (
              <div role="alert" className="flex items-center gap-3 rounded-xl border border-warn/40 bg-warn/10 px-4 py-2.5 text-sm text-ink">
                <AlertTriangle size={16} className="shrink-0 text-warn" />
                <span><strong className="font-semibold">Government shutdown.</strong> The budget was not enacted in time, so non-essential services are paused until a budget passes.</span>
              </div>
            )}
            <Card country={country} bodyClassName="py-3">
              <div className="grid grid-cols-5 gap-4">
                <Stat label="Country" value={<span className="text-base">{COUNTRY_NAMES[country]}</span>} hint={info?.party_name ?? PARTY_NAMES[country]} />
                <Stat label="President" value={<span className="block truncate text-base">{president ?? 'Not seated'}</span>} hint={`Congress ${state.institutions.congress_number}`} />
                <Stat label="Bills in progress" value={counts.active} />
                <Stat label="Enacted" value={counts.done} />
                <Stat label="Died" value={counts.died} hint={state.institutions.budget_year_passed ? `Budget passed for year ${state.institutions.budget_year_passed}` : <Badge>No budget passed yet</Badge>} />
              </div>
            </Card>
            <Tabs
              id="capitol-tabs"
              value={tab}
              onChange={setTab}
              tabs={[{ id: 'bills', label: 'Bills' }, { id: 'chamber', label: 'Leadership and balance' }, { id: 'members', label: 'Members' }]}
            />
            {tab === 'bills' && (counts.total === 0 ? (
              <Card><EmptyState title="No bills yet" description="Bills appear here as members draft and introduce them. They move across the columns as they advance." /></Card>
            ) : <Kanban country={state} onOpen={setBillId} />)}
            {tab === 'chamber' && <ChamberTab country={state} />}
            {tab === 'members' && <MembersTab country={state} />}
            <BillDrawer country={state} billId={billId} onClose={() => setBillId(null)} />
          </>
        )}
      </div>
    </>
  )
}
