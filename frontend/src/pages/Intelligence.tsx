import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertTriangle, CheckCircle2, Gauge, Landmark, ShieldAlert } from 'lucide-react'
import { Badge, Button, Card, Confirm, Field, PageTitle, Pager, Select, State, Stat, Table, Tabs, useAction, type Column } from '../components/ui'
import { api, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { money, when, words } from '../lib/format'

type CalendarRow = {
  id: string; market: string; currency: string; version: number; name: string
  settlement_cycle_days: number; weekend_days: number[]; holidays: string[]
  effective_from: string | null; effective_to: string | null; status: string
  notes: string; created_by: string | null; approved_by: string | null; created_at: string
}

type SsiRow = {
  id: string; family_id: string; version: number; counterparty: string; currency: string; market: string
  security_isin: string | null; account_number: string; beneficiary_name: string
  bic_swift: string; depository: string; settlement_cycle_days: number
  effective_from: string; effective_to: string | null; status: string
  notes: string; created_by: string | null; approved_by: string | null; created_at: string
}

type SettlementCheck = { code: string; status: string; label?: string; detail?: string; expected?: unknown; actual?: unknown }
type SettlementAssessment = {
  id?: string; result_id: string; case_id?: string | null; version?: number
  readiness_status: string; actual_settlement_status: string
  ssi_id?: string | null; ssi_version?: number | null
  calendar_id?: string | null; calendar_version?: number | null
  checks: SettlementCheck[]; blocking_reasons: string[]; summary: string
  evaluated_at?: string; no_real_settlement_note?: string
}
type SettlementSummary = {
  batch_id: string | null; total_results: number
  readiness: { READY: number; BLOCKED: number; UNASSESSED: number }
  zero_difference_but_blocked: number; actual_settled_count: number
  blocker_breakdown: { code: string; count: number }[]
  no_real_settlement_note: string
}

const WEEKDAYS: [number, string][] = [[0, 'Mon'], [1, 'Tue'], [2, 'Wed'], [3, 'Thu'], [4, 'Fri'], [5, 'Sat'], [6, 'Sun']]

export function SettlementPage() {
  const { user, can } = useAuth()
  const [tab, setTab] = useState('overview')
  const [marketFilter, setMarketFilter] = useState('')
  const [ccyFilter, setCcyFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [approving, setApproving] = useState<{ kind: 'ssi' | 'calendar'; id: string; label: string } | null>(null)
  const [lookupResultId, setLookupResultId] = useState('')
  const [activeLookupId, setActiveLookupId] = useState('')
  const [actualOverride, setActualOverride] = useState('')

  const [calForm, setCalForm] = useState({ market: 'NSE', currency: 'INR', name: '', settlement_cycle_days: '1', weekend_days: [5, 6], holidays: '', effective_from: '', effective_to: '', notes: '' })
  const [ssiForm, setSsiForm] = useState({ counterparty: '', currency: 'INR', market: 'NSE', security_isin: '', account_number: '', beneficiary_name: '', bic_swift: '', depository: '', settlement_cycle_days: '1', effective_from: new Date().toISOString().slice(0, 10), effective_to: '', notes: '' })

  const summary = useQuery({ queryKey: ['settlement-summary'], enabled: can('reports:read'), queryFn: () => get<SettlementSummary>('/settlement/summary') })
  const ssis = useQuery({ queryKey: ['settlement-ssis', marketFilter, ccyFilter, statusFilter], queryFn: () => get<SsiRow[]>('/settlement/instructions', { market: marketFilter || undefined, currency: ccyFilter || undefined, status: statusFilter || undefined }) })
  const calendars = useQuery({ queryKey: ['settlement-calendars', marketFilter, ccyFilter, statusFilter], queryFn: () => get<CalendarRow[]>('/settlement/calendars', { market: marketFilter || undefined, currency: ccyFilter || undefined, status: statusFilter || undefined }) })
  const assessment = useQuery({ queryKey: ['settlement-result', activeLookupId], enabled: !!activeLookupId, queryFn: () => get<{ latest: SettlementAssessment; history: SettlementAssessment[] }>(`/settlement/results/${encodeURIComponent(activeLookupId)}`) })

  const createCal = useAction(() => api.post('/settlement/calendars', {
    market: calForm.market, currency: calForm.currency, name: calForm.name,
    settlement_cycle_days: Number(calForm.settlement_cycle_days),
    weekend_days: calForm.weekend_days,
    holidays: calForm.holidays.split(/[,\s]+/).map((s) => s.trim()).filter(Boolean),
    effective_from: calForm.effective_from || null,
    effective_to: calForm.effective_to || null,
    notes: calForm.notes,
  }), 'Draft settlement calendar created', () => setCalForm({ ...calForm, name: '', holidays: '', notes: '' }))

  const createSsi = useAction(() => api.post('/settlement/instructions', {
    counterparty: ssiForm.counterparty, currency: ssiForm.currency, market: ssiForm.market,
    security_isin: ssiForm.security_isin || null, account_number: ssiForm.account_number,
    beneficiary_name: ssiForm.beneficiary_name, bic_swift: ssiForm.bic_swift,
    depository: ssiForm.depository, settlement_cycle_days: Number(ssiForm.settlement_cycle_days),
    effective_from: ssiForm.effective_from, effective_to: ssiForm.effective_to || null,
    notes: ssiForm.notes,
  }), 'Draft SSI created', () => setSsiForm({ ...ssiForm, account_number: '', beneficiary_name: '', security_isin: '', notes: '' }))

  const decideApprove = useAction(({ kind, id, comment }: { kind: 'ssi' | 'calendar'; id: string; comment: string }) =>
    api.post(`/settlement/${kind === 'ssi' ? 'instructions' : 'calendars'}/${id}/approve`, { comment }),
    'Approved via maker-checker')
  const archiveItem = useAction(({ kind, id }: { kind: 'ssi' | 'calendar'; id: string }) =>
    api.post(`/settlement/${kind === 'ssi' ? 'instructions' : 'calendars'}/${id}/archive`),
    'Archived')
  const runAssess = useAction(() => api.post(`/settlement/results/${encodeURIComponent(activeLookupId)}/assess`, {
    actual_settlement_status: actualOverride || null,
  }), 'Settlement readiness assessed')

  const ssiCols: Column<SsiRow>[] = [
    { header: 'Counterparty', cell: (r) => <><p className="font-medium">{r.counterparty}</p><p className="text-xs text-slate-500">v{r.version} · {r.market} · {r.currency}{r.security_isin ? ` · ${r.security_isin}` : ''}</p></> },
    { header: 'Account / Beneficiary', cell: (r) => <><p className="font-mono text-xs">{r.account_number}</p><p className="text-xs text-slate-600">{r.beneficiary_name}</p>{r.bic_swift && <p className="text-[11px] text-slate-400">BIC: {r.bic_swift}</p>}</> },
    { header: 'Cycle', cell: (r) => `T+${r.settlement_cycle_days}` },
    { header: 'Effective', cell: (r) => <span className="text-xs">{r.effective_from} → {r.effective_to ?? 'open'}</span> },
    { header: 'Status', cell: (r) => <Badge value={r.status} /> },
    {
      header: 'Actions', cell: (r) => (
        <div className="flex flex-wrap gap-1">
          {r.status === 'DRAFT' && can('approvals:decide') && (r.created_by === user?.id
            ? <span className="text-xs text-slate-500">Your draft</span>
            : <Button variant="primary" onClick={() => setApproving({ kind: 'ssi', id: r.id, label: `${r.counterparty} ${r.currency} v${r.version}` })}>Approve</Button>)}
          {r.status !== 'ARCHIVED' && can('brokers:manage') && <Button onClick={() => archiveItem.mutate({ kind: 'ssi', id: r.id })}>Archive</Button>}
        </div>
      ),
    },
  ]

  const calCols: Column<CalendarRow>[] = [
    { header: 'Market / Currency', cell: (r) => <><p className="font-medium">{r.name}</p><p className="text-xs text-slate-500">{r.market} · {r.currency} · v{r.version}</p></> },
    { header: 'Cycle', cell: (r) => `T+${r.settlement_cycle_days}` },
    { header: 'Weekends', cell: (r) => r.weekend_days.map((d) => WEEKDAYS.find(([i]) => i === d)?.[1] ?? d).join(', ') },
    { header: 'Holidays', cell: (r) => <span className="text-xs">{r.holidays.length ? r.holidays.slice(0, 4).join(', ') + (r.holidays.length > 4 ? ` (+${r.holidays.length - 4})` : '') : 'None'}</span> },
    { header: 'Status', cell: (r) => <Badge value={r.status} /> },
    {
      header: 'Actions', cell: (r) => (
        <div className="flex flex-wrap gap-1">
          {r.status === 'DRAFT' && can('approvals:decide') && (r.created_by === user?.id
            ? <span className="text-xs text-slate-500">Your draft</span>
            : <Button variant="primary" onClick={() => setApproving({ kind: 'calendar', id: r.id, label: `${r.name} v${r.version}` })}>Approve</Button>)}
          {r.status !== 'ARCHIVED' && can('brokers:manage') && <Button onClick={() => archiveItem.mutate({ kind: 'calendar', id: r.id })}>Archive</Button>}
        </div>
      ),
    },
  ]

  return (
    <>
      <PageTitle title="Settlement Validation" hint="Versioned SSIs, market calendars, and settlement readiness. Readiness is strictly separate from actual settlement." />
      <Card className="mb-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs label="Settlement sections" value={tab} onChange={setTab} options={[
            ['overview', 'Overview'], ['ssis', 'SSIs'], ['calendars', 'Calendars'], ['assess', 'Assess result'],
          ]} />
          <div className="flex flex-wrap gap-2">
            <input aria-label="Filter market" placeholder="Market (e.g. NSE)" className="input !w-36" value={marketFilter} onChange={(e) => setMarketFilter(e.target.value.toUpperCase())} />
            <input aria-label="Filter currency" placeholder="CCY" className="input !w-24" maxLength={3} value={ccyFilter} onChange={(e) => setCcyFilter(e.target.value.toUpperCase())} />
            <Select label="Status" value={statusFilter} onChange={setStatusFilter} options={['DRAFT', 'APPROVED', 'ARCHIVED', 'EXPIRED']} />
          </div>
        </div>
      </Card>

      {tab === 'overview' && (
        <div className="space-y-4">
          <p className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm text-navy-900">
            <strong>Important:</strong> Settlement readiness (READY / BLOCKED) is deterministic validation against approved SSIs and market calendars. It never executes or implies any funds or securities transfer.
          </p>
          {can('reports:read') ? (
            <State loading={summary.isLoading} error={summary.error} retry={summary.refetch}>
              {summary.data && <>
                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                  <Stat label="Ready" value={summary.data.readiness.READY} note="Passed all checks" icon={CheckCircle2} tone="bg-emerald-50 text-emerald-700" />
                  <Stat label="Blocked" value={summary.data.readiness.BLOCKED} note={`${summary.data.zero_difference_but_blocked} with zero price/qty diff`} icon={AlertTriangle} tone="bg-red-50 text-red-700" />
                  <Stat label="Unassessed" value={summary.data.readiness.UNASSESSED} note={`Of ${summary.data.total_results} total results`} icon={Landmark} tone="bg-slate-100 text-slate-700" />
                  <Stat label="Recorded settled" value={summary.data.actual_settled_count} note="Actual status (tracked separately)" icon={ShieldAlert} tone="bg-blue-50 text-blue-700" />
                </div>
                <Card title="Blocker breakdown">
                  {summary.data.blocker_breakdown.length === 0
                    ? <p className="text-sm text-slate-500">No settlement blockers recorded.</p>
                    : <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{summary.data.blocker_breakdown.map((b) => (
                      <li key={b.code} className="flex items-center justify-between rounded-lg border border-red-200 bg-red-50/50 px-3 py-2 text-sm">
                        <span className="font-medium text-red-900">{words(b.code)}</span><span className="num font-semibold text-red-800">{b.count}</span>
                      </li>
                    ))}</ul>}
                </Card>
              </>}
            </State>
          ) : <Card title="Summary"><p className="text-sm text-slate-500">You need reports permission to view the aggregate summary. Use the SSIs, Calendars, or Assess tabs.</p></Card>}
        </div>
      )}

      {tab === 'ssis' && (
        <div className="space-y-4">
          <Card title="Standing Settlement Instructions">
            <State loading={ssis.isLoading} error={ssis.error} empty={!ssis.data?.length && 'No SSIs match these filters.'} retry={ssis.refetch}>
              <Table columns={ssiCols} rows={ssis.data ?? []} />
            </State>
          </Card>
          {can('brokers:manage') && (
            <Card title="Create draft SSI (requires maker-checker approval)">
              <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); createSsi.mutate() }}>
                <Field label="Counterparty"><input className="input" required value={ssiForm.counterparty} onChange={(e) => setSsiForm({ ...ssiForm, counterparty: e.target.value })} /></Field>
                <Field label="Currency (ISO)"><input className="input" required maxLength={3} minLength={3} value={ssiForm.currency} onChange={(e) => setSsiForm({ ...ssiForm, currency: e.target.value.toUpperCase() })} /></Field>
                <Field label="Market"><input className="input" required value={ssiForm.market} onChange={(e) => setSsiForm({ ...ssiForm, market: e.target.value.toUpperCase() })} /></Field>
                <Field label="Account number"><input className="input" required value={ssiForm.account_number} onChange={(e) => setSsiForm({ ...ssiForm, account_number: e.target.value })} /></Field>
                <Field label="Beneficiary name"><input className="input" required value={ssiForm.beneficiary_name} onChange={(e) => setSsiForm({ ...ssiForm, beneficiary_name: e.target.value })} /></Field>
                <Field label="ISIN (optional)"><input className="input" maxLength={12} value={ssiForm.security_isin} onChange={(e) => setSsiForm({ ...ssiForm, security_isin: e.target.value.toUpperCase() })} /></Field>
                <Field label="BIC / SWIFT"><input className="input" value={ssiForm.bic_swift} onChange={(e) => setSsiForm({ ...ssiForm, bic_swift: e.target.value.toUpperCase() })} /></Field>
                <Field label="Depository"><input className="input" value={ssiForm.depository} onChange={(e) => setSsiForm({ ...ssiForm, depository: e.target.value })} /></Field>
                <Field label="Cycle (T+N days)"><input className="input" type="number" min={0} max={10} value={ssiForm.settlement_cycle_days} onChange={(e) => setSsiForm({ ...ssiForm, settlement_cycle_days: e.target.value })} /></Field>
                <Field label="Effective from"><input className="input" type="date" required value={ssiForm.effective_from} onChange={(e) => setSsiForm({ ...ssiForm, effective_from: e.target.value })} /></Field>
                <Field label="Effective to (optional)"><input className="input" type="date" value={ssiForm.effective_to} onChange={(e) => setSsiForm({ ...ssiForm, effective_to: e.target.value })} /></Field>
                <Field label="Notes"><input className="input" value={ssiForm.notes} onChange={(e) => setSsiForm({ ...ssiForm, notes: e.target.value })} /></Field>
                <div className="md:col-span-3"><Button type="submit" variant="primary" busy={createSsi.isPending}>Create draft SSI</Button></div>
              </form>
            </Card>
          )}
        </div>
      )}

      {tab === 'calendars' && (
        <div className="space-y-4">
          <Card title="Market settlement calendars">
            <State loading={calendars.isLoading} error={calendars.error} empty={!calendars.data?.length && 'No calendars match these filters.'} retry={calendars.refetch}>
              <Table columns={calCols} rows={calendars.data ?? []} />
            </State>
          </Card>
          {can('brokers:manage') && (
            <Card title="Create draft settlement calendar (requires maker-checker approval)">
              <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); createCal.mutate() }}>
                <Field label="Calendar name"><input className="input" required value={calForm.name} onChange={(e) => setCalForm({ ...calForm, name: e.target.value })} /></Field>
                <Field label="Market"><input className="input" required value={calForm.market} onChange={(e) => setCalForm({ ...calForm, market: e.target.value.toUpperCase() })} /></Field>
                <Field label="Currency (ISO)"><input className="input" required maxLength={3} minLength={3} value={calForm.currency} onChange={(e) => setCalForm({ ...calForm, currency: e.target.value.toUpperCase() })} /></Field>
                <Field label="Cycle (T+N days)"><input className="input" type="number" min={0} max={10} value={calForm.settlement_cycle_days} onChange={(e) => setCalForm({ ...calForm, settlement_cycle_days: e.target.value })} /></Field>
                <Field label="Effective from (optional)"><input className="input" type="date" value={calForm.effective_from} onChange={(e) => setCalForm({ ...calForm, effective_from: e.target.value })} /></Field>
                <Field label="Effective to (optional)"><input className="input" type="date" value={calForm.effective_to} onChange={(e) => setCalForm({ ...calForm, effective_to: e.target.value })} /></Field>
                <div className="md:col-span-3">
                  <span className="mb-1 block text-sm font-medium text-slate-700">Weekend days</span>
                  <div className="flex flex-wrap gap-3 text-sm">{WEEKDAYS.map(([idx, label]) => (
                    <label key={idx} className="flex items-center gap-1.5">
                      <input type="checkbox" checked={calForm.weekend_days.includes(idx)} onChange={(e) => setCalForm({
                        ...calForm,
                        weekend_days: e.target.checked ? [...calForm.weekend_days, idx].sort() : calForm.weekend_days.filter((d) => d !== idx),
                      })} />{label}
                    </label>
                  ))}</div>
                </div>
                <Field label="Holidays (YYYY-MM-DD, comma/space separated)"><input className="input" placeholder="2026-01-26, 2026-08-15" value={calForm.holidays} onChange={(e) => setCalForm({ ...calForm, holidays: e.target.value })} /></Field>
                <Field label="Notes"><input className="input" value={calForm.notes} onChange={(e) => setCalForm({ ...calForm, notes: e.target.value })} /></Field>
                <div className="md:col-span-3"><Button type="submit" variant="primary" busy={createCal.isPending}>Create draft calendar</Button></div>
              </form>
            </Card>
          )}
        </div>
      )}

      {tab === 'assess' && (
        <Card title="Inspect or run settlement readiness for a result">
          <form className="mb-4 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); setActiveLookupId(lookupResultId.trim()) }}>
            <Field label="Reconciliation Result ID"><input className="input !w-80" required value={lookupResultId} onChange={(e) => setLookupResultId(e.target.value)} placeholder="Paste result UUID" /></Field>
            <Button type="submit" variant="primary">Load</Button>
          </form>
          {activeLookupId && (
            <State loading={assessment.isLoading} error={assessment.error} retry={assessment.refetch}>
              {assessment.data && (
                <div className="space-y-4">
                  <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
                    <span className="text-sm font-medium">Readiness:</span><Badge value={assessment.data.latest.readiness_status} />
                    <span className="text-sm font-medium">Actual settlement:</span><Badge value={assessment.data.latest.actual_settlement_status} />
                    <Link className="link text-xs" to={`/passports/${activeLookupId}`}>Open Passport</Link>
                  </div>
                  <p className="text-sm">{assessment.data.latest.summary}</p>
                  {assessment.data.latest.blocking_reasons.length > 0 && (
                    <ul className="list-disc space-y-1 rounded-lg bg-red-50 p-3 pl-7 text-sm text-red-900">
                      {assessment.data.latest.blocking_reasons.map((r, i) => <li key={i}>{r}</li>)}
                    </ul>
                  )}
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead><tr className="border-b bg-slate-50"><th className="p-2">Check</th><th className="p-2">Status</th><th className="p-2">Detail</th></tr></thead>
                      <tbody>{assessment.data.latest.checks.map((c, i) => (
                        <tr key={`${c.code}:${i}`} className="border-b">
                          <td className="p-2 font-medium">{words(c.code)}</td>
                          <td className="p-2"><Badge value={c.status} /></td>
                          <td className="p-2">{c.detail ?? c.label ?? '—'}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </div>
                  {can('recon:run') && (
                    <div className="flex flex-wrap items-end gap-2 border-t border-slate-100 pt-3">
                      <Field label="Actual status override (optional)">
                        <select className="input" value={actualOverride} onChange={(e) => setActualOverride(e.target.value)}>
                          <option value="">Keep current</option>
                          {['NOT_SETTLED', 'SETTLEMENT_PENDING', 'SETTLED', 'FAILED'].map((s) => <option key={s} value={s}>{words(s)}</option>)}
                        </select>
                      </Field>
                      <Button variant="primary" busy={runAssess.isPending} onClick={() => runAssess.mutate()}>Re-run &amp; persist assessment</Button>
                    </div>
                  )}
                  {assessment.data.history.length > 0 && (
                    <p className="text-xs text-slate-500">{assessment.data.history.length} saved assessment version(s).</p>
                  )}
                </div>
              )}
            </State>
          )}
        </Card>
      )}

      {approving && (
        <Confirm
          title={`Approve ${approving.kind === 'ssi' ? 'SSI' : 'settlement calendar'}?`}
          message={`Approve "${approving.label}" under maker-checker rules.`}
          reasonLabel="Approval comment"
          confirmLabel="Approve"
          onConfirm={(comment) => decideApprove.mutate({ kind: approving.kind, id: approving.id, comment })}
          onClose={() => setApproving(null)}
        />
      )}
    </>
  )
}

type RiskFactor = { code: string; label: string; points: number; max_points: number; value: unknown; explanation: string }
type RiskRow = {
  id: string; result_id: string; case_id: string | null; trade_ref: string; counterparty: string | null
  result_status: string; score: number; band: string; exposure: string | null; exposure_currency: string | null
  settlement_blocked: boolean; failed_reverifications: number; deadline_date: string | null; case_age_hours: number
  config_version: number; factors: RiskFactor[]; evaluated_at: string
}
type RiskSummary = {
  batch_id: string | null; total_results: number; unassessed: number
  bands: Record<string, number>; average_score: number
  settlement_blocked_count: number; failed_reverification_cases: number
  top_risks: { result_id: string; case_id: string | null; trade_ref: string; score: number; band: string; settlement_blocked: boolean; exposure: string | null; exposure_currency: string | null }[]
}
type RiskConfigRecord = { id: string; version: number; config: Record<string, unknown>; note: string; created_at: string }

export function RiskPage() {
  const { can } = useAuth()
  const [tab, setTab] = useState('queue')
  const [band, setBand] = useState('')
  const [page, setPage] = useState(1)
  const [configText, setConfigText] = useState<string | null>(null)
  const [note, setNote] = useState('')

  const summary = useQuery({ queryKey: ['risk-summary'], enabled: can('reports:read'), queryFn: () => get<RiskSummary>('/risk/summary') })
  const queue = useQuery({ queryKey: ['risk-cases', band, page], queryFn: () => get<Page<RiskRow>>('/risk/cases', { band: band || undefined, page, page_size: 25 }) })
  const config = useQuery({ queryKey: ['risk-config'], enabled: tab === 'config', queryFn: () => get<RiskConfigRecord>('/risk/config') })

  const saveConfig = useAction(() => {
    const parsed = JSON.parse(configText ?? JSON.stringify(config.data?.config ?? {}))
    return api.put('/risk/config', { config: parsed, note })
  }, 'Risk scoring configuration updated', () => { setConfigText(null); setNote('') })

  const cols: Column<RiskRow>[] = [
    { header: 'Trade ref', cell: (r) => <div className="flex flex-wrap items-center gap-x-2"><span className="font-medium">{r.trade_ref}</span>{r.case_id && <Link className="link text-xs" to={`/exceptions/${r.case_id}`}>Case</Link>}<Link className="link text-xs" to={`/passports/${r.result_id}`}>Passport</Link></div> },
    { header: 'Counterparty', cell: (r) => r.counterparty ?? '—' },
    { header: 'Status', cell: (r) => <Badge value={r.result_status} /> },
    { header: 'Score', right: true, cell: (r) => <span className="num font-semibold">{r.score}</span> },
    { header: 'Band', cell: (r) => <Badge value={r.band} /> },
    { header: 'Exposure', right: true, cell: (r) => r.exposure === null ? 'Not comparable' : money(r.exposure, r.exposure_currency) },
    { header: 'Settlement', cell: (r) => <Badge value={r.settlement_blocked ? 'BLOCKED' : 'READY'} /> },
    { header: 'Age (h)', right: true, cell: (r) => r.case_age_hours },
    { header: 'Deadline', cell: (r) => r.deadline_date ?? '—' },
  ]

  return (
    <>
      <PageTitle title="Risk Intelligence" hint="Deterministic, explainable weighted priority score (0–100); not an ML probability." />
      <Card className="mb-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs label="Risk sections" value={tab} onChange={setTab} options={[
            ['queue', 'Ranked queue'], ['config', 'Scoring config'],
          ]} />
          {tab === 'queue' && <Select label="Band" value={band} onChange={(v) => { setBand(v); setPage(1) }} options={['CRITICAL', 'HIGH', 'MEDIUM', 'LOW']} />}
        </div>
      </Card>

      {can('reports:read') && summary.data && (
        <div className="mb-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Average score" value={summary.data.average_score} note={`${summary.data.unassessed} unassessed`} icon={Gauge} tone="bg-blue-50 text-blue-700" />
          <Stat label="Critical / High" value={`${summary.data.bands.CRITICAL ?? 0} / ${summary.data.bands.HIGH ?? 0}`} note={`Medium: ${summary.data.bands.MEDIUM ?? 0} · Low: ${summary.data.bands.LOW ?? 0}`} icon={ShieldAlert} tone="bg-red-50 text-red-700" />
          <Stat label="Settlement blocked" value={summary.data.settlement_blocked_count} note="Scored even when exposure is 0" icon={AlertTriangle} tone="bg-amber-50 text-amber-700" />
          <Stat label="Failed reverifications" value={summary.data.failed_reverification_cases} note="Cases requiring follow-up" icon={CheckCircle2} tone="bg-slate-100 text-slate-700" />
        </div>
      )}

      {tab === 'queue' && (
        <Card title="Ranked risk queue (expand a row for factor breakdown)">
          <State loading={queue.isLoading} error={queue.error} empty={!queue.data?.total && 'No persisted risk assessments found yet.'} retry={queue.refetch}>
            <Table columns={cols} rows={queue.data?.items ?? []} expand={(r) => (
              <div className="space-y-2">
                <p className="text-xs text-slate-500">Config v{r.config_version} · evaluated {when(r.evaluated_at)}</p>
                <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
                  {r.factors.map((f) => (
                    <div key={f.code} className="rounded-lg border border-slate-200 bg-white p-3 text-xs">
                      <div className="flex items-center justify-between gap-2 font-semibold">
                        <span>{f.label}</span>
                        <span className="num text-navy-900">+{f.points} / {f.max_points}</span>
                      </div>
                      <p className="mt-1 text-slate-600">{f.explanation}</p>
                    </div>
                  ))}
                </div>
              </div>
            )} />
            <Pager page={page} size={25} total={queue.data?.total ?? 0} onPage={setPage} />
          </State>
        </Card>
      )}

      {tab === 'config' && (
        <Card title={`Risk scoring weights${config.data ? ` (v${config.data.version})` : ''}`}>
          <State loading={config.isLoading} error={config.error} retry={config.refetch}>
            {config.data && (
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); saveConfig.mutate() }}>
                <p className="text-xs text-slate-500">Last note: {config.data.note} · updated {when(config.data.created_at)}</p>
                <Field label="Configuration JSON">
                  <textarea className="input font-mono text-xs" rows={18} disabled={!can('rules:manage')}
                    value={configText ?? JSON.stringify(config.data.config, null, 2)}
                    onChange={(e) => setConfigText(e.target.value)} />
                </Field>
                {can('rules:manage') && (
                  <>
                    <Field label="Change note"><input className="input" required minLength={3} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Explain weight adjustment" /></Field>
                    <Button type="submit" variant="primary" busy={saveConfig.isPending} disabled={note.trim().length < 3}>Save new version</Button>
                  </>
                )}
              </form>
            )}
          </State>
        </Card>
      )}
    </>
  )
}
