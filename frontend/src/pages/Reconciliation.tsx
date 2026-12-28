import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CheckCircle2, ClipboardList, Download, FileSpreadsheet, IndianRupee, Layers, Play, ShieldAlert, TriangleAlert } from 'lucide-react'
import { Badge, Button, Card, PageTitle, Pager, SearchInput, Select, State, Stat, Table, useAction, useNotify, type Column } from '../components/ui'
import { api, download, errorMessage, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { money, when, words } from '../lib/format'
import { FIELDS, type Doc } from './Documents'

export type Snapshot = Record<string, string | null> & { raw?: never }
export type Result = { id: string; trade_ref: string; stock: string | null; status: string; differences: { field: string; bank_value: string | null; broker_value: string | null }[]; bank_snapshot: Snapshot | null; broker_snapshot: Snapshot | null; exposure: string | null; exposure_currency: string | null; priority: string | null; risk_score: number; triggered_rules: string[]; explanation: string; suggested_action: string; financial_flags: string[]; counterparty: string | null; case_id?: string | null; case_status?: string | null }
export type Summary = { total_inbound: number; total_outbound: number; total_results: number; counts: Record<string, number>; priorities: Record<string, number>; exposure: Record<string, string>; not_comparable: number; processing_success_rate: string }
export type Batch = { id: string; name: string; status: string; error: string | null; created_at: string; rule_version: number; matching_mode?: string; summary: Summary | null; created_by_name?: string }

export const exposure = (r: { exposure: string | null; exposure_currency: string | null }) =>
  r.exposure === null ? 'Not comparable' : money(r.exposure, r.exposure_currency)

export function Comparison({ result }: { result: Pick<Result, 'bank_snapshot' | 'broker_snapshot' | 'differences' | 'financial_flags'> }) {
  const differs = new Set(result.differences.map((d) => d.field))
  return (
    <div className="overflow-x-auto">
      <table className="w-full max-w-3xl text-sm" aria-label="Side by side comparison">
        <thead><tr className="border-b bg-slate-100 text-left text-xs uppercase text-slate-500"><th scope="col" className="px-3 py-2">Field</th><th scope="col" className="px-3 py-1">Bank record</th><th scope="col" className="px-3 py-1">Broker confirmation</th></tr></thead>
        <tbody>
          {[...FIELDS, 'source_file'].map((f) => (
            <tr key={f} className={`border-b border-slate-100 ${differs.has(f) ? 'bg-red-50 font-medium text-red-900' : ''}`}>
              <th scope="row" className="px-3 py-1 text-left font-normal text-slate-500">{words(f)}{differs.has(f) && <span className="sr-only"> (different)</span>}</th>
              <td className="num px-3 py-1">{result.bank_snapshot?.[f] ?? '—'}</td>
              <td className="num px-3 py-1">{result.broker_snapshot?.[f] ?? '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {result.financial_flags.map((f) => <p key={f} className="mt-2 text-sm text-amber-800">{f}</p>)}
    </div>
  )
}

export function ExportButtons({ params }: { params: object }) {
  const { can } = useAuth()
  const notify = useNotify()
  if (!can('reports:export')) return null
  return <>{['xlsx', 'csv', 'pdf'].map((format) => (
    <Button key={format} onClick={() => download('/reports/export', { ...params, format }).catch((e) => notify(errorMessage(e), true))}><Download aria-hidden className="size-4" />Export {format === 'xlsx' ? 'Excel' : format.toUpperCase()}</Button>
  ))}</>
}

export function SummaryCards({ summary }: { summary: Summary }) {
  const c = summary.counts
  const exceptions = summary.total_results - c.MATCHED
  const amounts = Object.entries(summary.exposure)
  const items: [string, number, string][] = [
    ['Matched', c.MATCHED, 'bg-emerald-500'], ['Mismatched', c.MISMATCH, 'bg-red-500'], ['Duplicates', c.DUPLICATE, 'bg-violet-500'],
    ['Missing in bank', c.MISSING_IN_BANK, 'bg-orange-500'], ['Missing from broker', c.MISSING_FROM_BROKER, 'bg-amber-500'],
    ['Pending review', c.PENDING_REVIEW, 'bg-sky-500'], ['Processing errors', c.PROCESSING_ERROR, 'bg-slate-500'],
    ['High priority', summary.priorities.HIGH, 'bg-red-600'], ['Medium priority', summary.priorities.MEDIUM, 'bg-amber-600'], ['Low priority', summary.priorities.LOW, 'bg-sky-600'],
  ]
  return (
    <div className="space-y-3">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Records" value={summary.total_results} note={`${summary.total_inbound} inbound · ${summary.total_outbound} outbound`} icon={Layers} tone="bg-blue-50 text-blue-700" />
        <Stat label="Processing success" value={`${summary.processing_success_rate}%`} note="Records that could be read" icon={CheckCircle2} tone="bg-emerald-50 text-emerald-700" />
        <Stat label="Exceptions" value={exceptions} note="Results needing attention" icon={ShieldAlert} tone="bg-red-50 text-red-700" />
        <Stat label="Financial exposure" icon={IndianRupee} tone="bg-amber-50 text-amber-700"
          value={amounts.length ? amounts.map(([cur, v]) => <span key={cur} className="block whitespace-nowrap">{money(v, cur)}</span>) : '0'}
          note={summary.not_comparable > 0 ? `${summary.not_comparable} result(s) in differing currencies not included` : undefined} />
      </div>
      <dl className="flex flex-wrap gap-2">
        {items.map(([label, value, dot]) => (
          <div key={label} className="flex items-center gap-2 rounded-full border border-slate-200 bg-white py-1.5 pl-3 pr-4 text-sm shadow-xs">
            <span aria-hidden className={`size-2 rounded-full ${dot}`} />
            <dt className="text-slate-500">{label}</dt><dd className="num font-semibold text-navy-900">{value}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

export function ResultsTable({ batchId, exceptionsOnly = false }: { batchId: string; exceptionsOnly?: boolean }) {
  const blank = { status: '', priority: '', search: '', broker: '', date_from: '', date_to: '' }
  const [filters, setFilters] = useState(blank)
  const [sort, setSort] = useState('position')
  const [order, setOrder] = useState('asc')
  const [page, setPage] = useState(1)
  const set = (patch: Partial<typeof blank>) => { setFilters({ ...filters, ...patch }); setPage(1) }
  const params = { ...Object.fromEntries(Object.entries(filters).filter(([, v]) => v)), sort, order, exceptions_only: exceptionsOnly || undefined }
  const q = useQuery({ queryKey: ['results', batchId, params, page], queryFn: () => get<Page<Result>>(`/reconciliation/batches/${batchId}/results`, { ...params, page, page_size: 25 }) })
  const brokers = useQuery({ queryKey: ['brokers'], queryFn: () => get<{ name: string }[]>('/brokers'), retry: false })

  const side = (key: 'quantity' | 'price' | 'trade_value', header: string, which: 'bank_snapshot' | 'broker_snapshot'): Column<Result> =>
    ({ header, right: true, cell: (r) => money(r[which]?.[key]) })
  const columns: Column<Result>[] = [
    { header: 'Trade ref', sort: 'trade_ref', cell: (r) => <span className="inline-flex flex-wrap items-center gap-x-2"><span className="font-medium">{r.trade_ref}</span>{r.case_id && <Link className="link text-xs" to={`/exceptions/${r.case_id}`}>Exception</Link>}<Link className="link text-xs" to={`/passports/${r.id}`}>Passport</Link></span> },
    { header: 'Stock', sort: 'stock', cell: (r) => r.stock },
    { header: 'Status', sort: 'status', cell: (r) => <Badge value={r.status} /> },
    { header: 'Mismatched fields', cell: (r) => r.differences.map((d) => words(d.field)).join(', ') || '—' },
    side('quantity', 'Bank qty', 'bank_snapshot'), side('quantity', 'Broker qty', 'broker_snapshot'),
    side('price', 'Bank price', 'bank_snapshot'), side('price', 'Broker price', 'broker_snapshot'),
    side('trade_value', 'Bank value', 'bank_snapshot'), side('trade_value', 'Broker value', 'broker_snapshot'),
    { header: 'Exposure', sort: 'exposure', right: true, cell: exposure },
    { header: 'Priority', sort: 'priority', cell: (r) => <Badge value={r.priority} /> },
    { header: 'Explanation', cell: (r) => <span className="block min-w-56">{r.explanation}</span> },
    { header: 'Suggested action', cell: (r) => <span className="block min-w-56">{r.suggested_action}</span> },
  ]
  return (
    <Card title="Detailed results" actions={<ExportButtons params={{ batch_id: batchId, ...params }} />}>
      <div className="mb-4 flex flex-wrap items-center gap-2 rounded-xl bg-slate-50 p-3">
        <SearchInput label="Search results" placeholder="Search ref or stock" value={filters.search} onChange={(search) => set({ search })} />
        <Select label="Status" value={filters.status} onChange={(status) => set({ status })} options={['MATCHED', 'MISMATCH', 'DUPLICATE', 'MISSING_IN_BANK', 'MISSING_FROM_BROKER', 'PENDING_REVIEW', 'PROCESSING_ERROR']} />
        <Select label="Priority" value={filters.priority} onChange={(priority) => set({ priority })} options={['HIGH', 'MEDIUM', 'LOW']} />
        <Select label="Broker" value={filters.broker} onChange={(broker) => set({ broker })} options={(brokers.data ?? []).map((b): [string, string] => [b.name, b.name])} />
        <label className="flex items-center gap-1 text-sm">From <input type="date" className="input w-auto" value={filters.date_from} onChange={(e) => set({ date_from: e.target.value })} /></label>
        <label className="flex items-center gap-1 text-sm">To <input type="date" className="input w-auto" value={filters.date_to} onChange={(e) => set({ date_to: e.target.value })} /></label>
        <Button variant="ghost" onClick={() => set(blank)}>Clear</Button>
      </div>
      <State loading={q.isLoading} error={q.error} retry={q.refetch} empty={q.data?.total === 0 && 'No results match.'}>
        <Table columns={columns} rows={q.data?.items ?? []} sort={sort} order={order} expand={(r) => <Comparison result={r} />}
          onSort={(key) => { setOrder(sort === key && order === 'asc' ? 'desc' : 'asc'); setSort(key); setPage(1) }} />
        <Pager page={page} size={25} total={q.data?.total ?? 0} onPage={setPage} />
      </State>
    </Card>
  )
}

function DocumentPicker({ label, type, selected, onChange }: { label: string; type: string; selected: string[]; onChange: (ids: string[]) => void }) {
  const q = useQuery({ queryKey: ['documents', 'pick', type], queryFn: () => get<Page<Doc>>('/documents', { doc_type: type, status: 'EXTRACTED', page_size: 100 }) })
  return (
    <fieldset className="min-w-0 rounded-xl border border-slate-200 bg-slate-50 p-3">
      <legend className="px-1 text-sm font-semibold text-navy-900">{label}</legend>
      <p className="mb-2 text-xs text-slate-500">{selected.length} selected</p>
      <State loading={q.isLoading} error={q.error} empty={q.data?.total === 0 && 'Upload and process a document first.'}>
        <div className="max-h-52 space-y-2 overflow-y-auto text-sm">
          {q.data?.items.map((d) => (
            <label key={d.id} className={`flex cursor-pointer items-center gap-3 rounded-lg border p-3 transition ${selected.includes(d.id) ? 'border-emerald-500 bg-emerald-50' : 'border-slate-200 bg-white hover:border-slate-300'}`}>
              <input type="checkbox" className="size-4 accent-emerald-600" checked={selected.includes(d.id)} onChange={(e) => onChange(e.target.checked ? [...selected, d.id] : selected.filter((i) => i !== d.id))} />
              <FileSpreadsheet aria-hidden className="size-4 shrink-0 text-slate-400" />
              <span className="min-w-0"><span className="block truncate font-medium">{d.filename}</span> <span className="block text-xs text-slate-400">{when(d.uploaded_at)}</span></span>
            </label>
          ))}
        </div>
      </State>
    </fieldset>
  )
}

function useBatches() {
  return useQuery({
    queryKey: ['batches'], queryFn: () => get<Page<Batch>>('/reconciliation/batches', { page_size: 100 }),
    refetchInterval: (q) => (q.state.data?.items.some((b) => ['QUEUED', 'RUNNING'].includes(b.status)) ? 1000 : false),
  })
}

export function Reconciliation() {
  const { can } = useAuth()
  const [params, setParams] = useSearchParams()
  const [name, setName] = useState('')
  const [matchingMode, setMatchingMode] = useState<'STANDARD' | 'GROUPED'>('STANDARD')
  const [inbound, setInbound] = useState<string[]>([])
  const [outbound, setOutbound] = useState<string[]>([])
  // same key until a run succeeds, so a double click cannot create two batches
  const key = useRef(crypto.randomUUID())
  const batches = useBatches()
  const selected = batches.data?.items.find((b) => b.id === params.get('batch')) ?? batches.data?.items[0]
  const run = useAction(() => api.post<Batch>('/reconciliation/batches', { name, inbound_document_ids: inbound, outbound_document_ids: outbound, matching_mode: matchingMode }, { headers: { 'Idempotency-Key': key.current } }),
    'Reconciliation started', (response) => { key.current = crypto.randomUUID(); setParams({ batch: (response as { data: Batch }).data.id }) })
  const retry = useAction((id: string) => api.post(`/reconciliation/batches/${id}/retry`), 'Retry started')

  return (
    <>
      <PageTitle title="Reconciliation" hint="Broker confirmations against internal bank records" />
      {can('recon:run') && (
        <Card title="New reconciliation" className="mb-4">
          <div className="grid gap-3 md:grid-cols-2">
            <DocumentPicker label="Inbound: broker confirmations" type="BROKER_CONFIRMATION" selected={inbound} onChange={(v) => { setInbound(v); key.current = crypto.randomUUID() }} />
            <DocumentPicker label="Outbound: bank records" type="BANK_RECORD" selected={outbound} onChange={(v) => { setOutbound(v); key.current = crypto.randomUUID() }} />
          </div>
          <div className="mt-4 flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
            <select aria-label="Matching mode" className="input !w-auto" value={matchingMode} onChange={(e) => { setMatchingMode(e.target.value as 'STANDARD' | 'GROUPED'); key.current = crypto.randomUUID() }}>
              <option value="STANDARD">Standard (1:1)</option>
              <option value="GROUPED">Grouped (partial fills)</option>
            </select>
            <input aria-label="Run name" placeholder="Run name (optional)" className="input !w-64" value={name} onChange={(e) => setName(e.target.value)} />
            <Button variant="primary" busy={run.isPending} disabled={!inbound.length || !outbound.length} onClick={() => run.mutate()}><Play aria-hidden className="size-4" />Run reconciliation</Button>
          </div>
        </Card>
      )}
      <State loading={batches.isLoading} error={batches.error} retry={batches.refetch} empty={batches.data?.total === 0 && 'No reconciliation has been run yet.'}>
        {selected && (
          <>
            <div className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm">
              <label className="text-sm font-medium" htmlFor="batch">Showing run</label>
              <select id="batch" className="input w-auto min-w-0 max-w-full" value={selected.id} onChange={(e) => setParams({ batch: e.target.value })}>
                {batches.data!.items.map((b) => <option key={b.id} value={b.id}>{b.name} · {when(b.created_at)}</option>)}
              </select>
              <Badge value={selected.status} />{selected.matching_mode && <Badge value={selected.matching_mode} />}<span className="text-sm text-slate-500">rules v{selected.rule_version}</span>
              {selected.status !== 'COMPLETED' && selected.status !== 'RUNNING' && can('recon:run') && <Button onClick={() => retry.mutate(selected.id)}>Retry</Button>}
            </div>
            {selected.error && <p role="alert" className="mb-3 text-sm text-red-700">{selected.error}</p>}
            {selected.summary && <div className="space-y-4"><SummaryCards summary={selected.summary} /><ResultsTable key={selected.id} batchId={selected.id} /></div>}
          </>
        )}
      </State>
    </>
  )
}

function ReportCard({ icon: Icon, tone, title, text, params }: { icon: typeof Layers; tone: string; title: string; text: string; params: object }) {
  return (
    <section className="flex flex-col rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
      <span aria-hidden className={`mb-4 grid size-12 place-items-center rounded-xl ${tone}`}><Icon className="size-6" /></span>
      <h2 className="text-lg font-semibold text-navy-900">{title}</h2>
      <p className="mb-5 mt-1 flex-1 text-sm text-slate-500">{text}</p>
      <div className="flex flex-wrap gap-2"><ExportButtons params={params} /></div>
    </section>
  )
}

export function Reports() {
  const batches = useBatches()
  const [chosen, setChosen] = useState('')
  const done = batches.data?.items.filter((b) => b.status === 'COMPLETED') ?? []
  const batch = done.find((b) => b.id === chosen) ?? done[0]
  return (
    <>
      <PageTitle title="Reports" hint="Generated from stored results, so any run can be reproduced">
        {done.length > 0 && <select aria-label="Run" className="input !w-auto min-w-0 max-w-full" value={batch?.id} onChange={(e) => setChosen(e.target.value)}>{done.map((b) => <option key={b.id} value={b.id}>{b.name} · {when(b.created_at)}</option>)}</select>}
      </PageTitle>
      <State loading={batches.isLoading} error={batches.error} empty={!batch && 'No completed runs to report on.'}>
        {batch?.summary && (
          <div className="space-y-4">
            <SummaryCards summary={batch.summary} />
            <div className="grid gap-4 lg:grid-cols-2">
              <ReportCard icon={ClipboardList} tone="bg-blue-50 text-blue-700" title="Reconciliation report"
                text={`All ${batch.summary.total_results} result rows. The Excel file includes the approved ten-column layout and the detailed layout.`} params={{ batch_id: batch.id }} />
              <ReportCard icon={TriangleAlert} tone="bg-red-50 text-red-700" title="Exception report"
                text="Only the results that need attention." params={{ batch_id: batch.id, exceptions_only: true }} />
            </div>
          </div>
        )}
      </State>
    </>
  )
}
