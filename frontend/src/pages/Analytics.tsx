import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Layers, Play, RefreshCw, TrendingUp } from 'lucide-react'
import { Badge, Button, Card, Field, PageTitle, Pager, Select, State, Stat, Table, useAction, type Column } from '../components/ui'
import { api, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { when, words } from '../lib/format'

type BulkItem = { filename: string; doc_type?: string | null; status: string; document_id?: string | null; duplicate?: boolean; error?: string | null }
type BulkJob = {
  id: string; name: string; status: string; total_files: number; processed_files: number
  succeeded_files: number; failed_files: number; duplicate_files: number
  items: BulkItem[]; batch_id: string | null; auto_reconcile: boolean; matching_mode: string
  attempts: number; max_attempts: number; progress_pct: number; error: string | null
  created_at: string; started_at: string | null; completed_at: string | null
}

export function BulkJobsPage() {
  const { can } = useAuth()
  const [name, setName] = useState('')
  const [docType, setDocType] = useState('')
  const [autoReconcile, setAutoReconcile] = useState(true)
  const [matchingMode, setMatchingMode] = useState<'STANDARD' | 'GROUPED'>('STANDARD')
  const [files, setFiles] = useState<File[]>([])
  const [statusFilter, setStatusFilter] = useState('')
  const [page, setPage] = useState(1)
  const idemKey = useRef(crypto.randomUUID())

  const jobs = useQuery({
    queryKey: ['bulk-jobs', statusFilter, page],
    queryFn: () => get<Page<BulkJob>>('/batches/jobs', { status: statusFilter || undefined, page, page_size: 25 }),
    refetchInterval: (q) => (q.state.data?.items.some((j) => ['QUEUED', 'RUNNING'].includes(j.status)) ? 1500 : false),
  })

  const start = useAction(() => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    fd.append('name', name.trim() || 'Bulk import')
    if (docType) fd.append('doc_type', docType)
    fd.append('auto_reconcile', String(autoReconcile))
    fd.append('matching_mode', matchingMode)
    return api.post('/batches/bulk-import', fd, { headers: { 'Idempotency-Key': idemKey.current } })
  }, 'Bulk import job queued', () => {
    idemKey.current = crypto.randomUUID()
    setFiles([])
    setName('')
  })

  const retryJob = useAction((id: string) => api.post(`/batches/jobs/${id}/retry`), 'Job retry queued')
  const cancelJob = useAction((id: string) => api.post(`/batches/jobs/${id}/cancel`), 'Job cancelled')
  const recoverStale = useAction(() => api.post('/batches/jobs/recover-stale'), 'Stale jobs recovery triggered')

  const cols: Column<BulkJob>[] = [
    { header: 'Job', cell: (j) => <><p className="font-medium">{j.name}</p><p className="font-mono text-[11px] text-slate-400">{j.id}</p></> },
    { header: 'Mode', cell: (j) => <Badge value={j.matching_mode} /> },
    { header: 'Status', cell: (j) => <Badge value={j.status} /> },
    { header: 'Progress', cell: (j) => (
      <div className="min-w-28">
        <div className="h-1.5 w-full rounded-full bg-slate-100"><div className="h-1.5 rounded-full bg-emerald-500" style={{ width: `${Math.min(100, j.progress_pct)}%` }} /></div>
        <span className="num text-xs text-slate-500">{j.processed_files}/{j.total_files} ({j.progress_pct}%)</span>
      </div>
    ) },
    { header: 'Results', cell: (j) => <span className="text-xs">{j.succeeded_files} ok · {j.duplicate_files} dup · {j.failed_files} fail</span> },
    { header: 'Batch', cell: (j) => j.batch_id ? <Link className="link text-xs" to={`/reconciliation?batch=${j.batch_id}`}>Open batch</Link> : '—' },
    { header: 'Created', cell: (j) => <span className="text-xs">{when(j.created_at)}</span> },
    {
      header: 'Actions', cell: (j) => (
        <div className="flex flex-wrap gap-1">
          {can('recon:run') && ['FAILED', 'PARTIAL_FAILED', 'CANCELLED'].includes(j.status) && <Button onClick={() => retryJob.mutate(j.id)}>Retry</Button>}
          {can('recon:run') && ['QUEUED', 'RUNNING'].includes(j.status) && <Button variant="danger" onClick={() => cancelJob.mutate(j.id)}>Cancel</Button>}
        </div>
      ),
    },
  ]

  return (
    <>
      <PageTitle title="Bulk Import Jobs" hint="Multi-file ingestion with optional automated reconciliation and grouped partial-fill matching.">
        {can('recon:run') && (
          <Button busy={recoverStale.isPending} onClick={() => recoverStale.mutate()}>
            <RefreshCw className="size-4" aria-hidden />Recover stale
          </Button>
        )}
      </PageTitle>

      {can('documents:write') && (
        <Card title="Queue bulk import" className="mb-4">
          <form className="grid gap-3 md:grid-cols-2" onSubmit={(e) => { e.preventDefault(); if (files.length) start.mutate() }}>
            <Field label="Job name"><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Daily broker pack" /></Field>
            <Field label="Document type (optional)">
              <select className="input" value={docType} onChange={(e) => setDocType(e.target.value)}>
                <option value="">Auto-detect</option>
                <option value="BROKER_CONFIRMATION">Broker confirmation</option>
                <option value="BANK_RECORD">Bank record</option>
              </select>
            </Field>
            <Field label="Matching mode">
              <select className="input" value={matchingMode} onChange={(e) => setMatchingMode(e.target.value as 'STANDARD' | 'GROUPED')}>
                <option value="STANDARD">STANDARD (1:1 trade matching)</option>
                <option value="GROUPED">GROUPED (partial fills / split allocations)</option>
              </select>
            </Field>
            <Field label="Files">
              <input className="input" type="file" multiple required accept=".csv,.xlsx,.xls,.pdf,.png,.jpg,.jpeg,.txt,.docx"
                onChange={(e) => { setFiles(Array.from(e.target.files ?? [])); idemKey.current = crypto.randomUUID() }} />
            </Field>
            <label className="flex items-center gap-2 text-sm text-slate-700 md:col-span-2">
              <input type="checkbox" checked={autoReconcile} onChange={(e) => setAutoReconcile(e.target.checked)} />
              Automatically reconcile imported broker &amp; bank files once extraction completes
            </label>
            <div className="md:col-span-2">
              <Button type="submit" variant="primary" disabled={!files.length} busy={start.isPending}>
                <Play className="size-4" aria-hidden />Queue {files.length || ''} file{files.length === 1 ? '' : 's'}
              </Button>
            </div>
          </form>
        </Card>
      )}

      <Card title="Import jobs (expand row for per-file items)" actions={<Select label="Status" value={statusFilter} onChange={(v) => { setStatusFilter(v); setPage(1) }} options={['QUEUED', 'RUNNING', 'COMPLETED', 'PARTIAL_FAILED', 'FAILED', 'CANCELLED']} />}>
        <State loading={jobs.isLoading} error={jobs.error} empty={!jobs.data?.total && 'No bulk import jobs yet.'} retry={jobs.refetch}>
          <Table columns={cols} rows={jobs.data?.items ?? []} expand={(j) => (
            <div className="space-y-2 text-xs">
              {j.error && <p role="alert" className="rounded bg-red-50 p-2 text-red-800">{j.error}</p>}
              <div className="overflow-x-auto">
                <table className="w-full text-left">
                  <thead><tr className="border-b"><th className="p-2">File</th><th className="p-2">Type</th><th className="p-2">Status</th><th className="p-2">Document</th><th className="p-2">Error</th></tr></thead>
                  <tbody>{j.items.map((item, i) => (
                    <tr key={`${item.filename}:${i}`} className="border-b">
                      <td className="p-2 font-medium">{item.filename}</td>
                      <td className="p-2">{item.doc_type ? words(item.doc_type) : 'auto'}</td>
                      <td className="p-2"><Badge value={item.duplicate ? 'DUPLICATE' : item.status} /></td>
                      <td className="p-2">{item.document_id ? <Link className="link" to={`/documents/${item.document_id}`}>{item.document_id}</Link> : '—'}</td>
                      <td className="p-2 text-red-700">{item.error ?? '—'}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </div>
          )} />
          <Pager page={page} size={25} total={jobs.data?.total ?? 0} onPage={setPage} />
        </State>
      </Card>
    </>
  )
}

type BrokerMetric = {
  broker: string; total_trades: number; matched: number; exceptions: number
  exception_rate_pct: number; open_cases: number; high_priority_open: number
  settlement_blocked_count: number; failed_reverifications: number
  avg_open_age_hours: number; avg_resolution_hours: number | null; median_resolution_hours: number | null
  recurring_categories: { category: string; count: number }[]
  recurring_fields: { field: string; count: number }[]
}
type HistorySummary = {
  window_days: number; total_trades: number; total_exceptions: number
  overall_exception_rate_pct: number; broker_count: number
  brokers: BrokerMetric[]
  top_categories: { category: string; count: number }[]
  top_fields: { field: string; count: number }[]
  supporting_evidence_only_note: string
}
type SimilarResponse = {
  target_result_id: string; target_case_id: string | null
  supporting_evidence_only: boolean; automatic_proof: boolean; notice: string
  items: {
    case_id: string; result_id: string; trade_ref: string; counterparty: string | null
    status: string; mismatched_fields: string[]; resolution_notes: string
    similarity_score: number; match_reasons: string[]; reverification_state: string | null
  }[]
}

export function HistoryPage() {
  const { can } = useAuth()
  const [days, setDays] = useState(90)
  const [caseLookup, setCaseLookup] = useState('')
  const [activeCaseId, setActiveCaseId] = useState('')

  const summary = useQuery({
    queryKey: ['intelligence-summary', days],
    enabled: can('reports:read'),
    queryFn: () => get<HistorySummary>('/intelligence/summary', { days }),
  })
  const similar = useQuery({
    queryKey: ['similar-resolutions', activeCaseId],
    enabled: !!activeCaseId,
    queryFn: () => get<SimilarResponse>(`/intelligence/cases/${encodeURIComponent(activeCaseId)}/similar-resolutions`, { limit: 5 }),
  })

  const brokerCols: Column<BrokerMetric & { id: string }>[] = [
    { header: 'Broker', cell: (b) => <span className="font-medium">{b.broker}</span> },
    { header: 'Trades', right: true, cell: (b) => b.total_trades },
    { header: 'Exceptions', right: true, cell: (b) => b.exceptions },
    { header: 'Exc. rate', right: true, cell: (b) => `${b.exception_rate_pct}%` },
    { header: 'Open / High', right: true, cell: (b) => `${b.open_cases} / ${b.high_priority_open}` },
    { header: 'Blocked', right: true, cell: (b) => b.settlement_blocked_count },
    { header: 'Avg open (h)', right: true, cell: (b) => b.avg_open_age_hours },
    { header: 'Avg res (h)', right: true, cell: (b) => b.avg_resolution_hours ?? '—' },
    { header: 'Recurring fields', cell: (b) => b.recurring_fields.map((f) => `${words(f.field)} (${f.count})`).join(', ') || '—' },
  ]

  return (
    <>
      <PageTitle title="Historical Intelligence" hint="Operational trends from stored records only. Approved historical resolutions are supporting evidence only, never automatic proof.">
        <select aria-label="Window days" className="input !w-auto" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={30}>Last 30 days</option>
          <option value={90}>Last 90 days</option>
          <option value={180}>Last 180 days</option>
          <option value={365}>Last 365 days</option>
        </select>
      </PageTitle>

      <p role="note" className="mb-4 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
        <strong>Supporting evidence only:</strong> All metrics come strictly from actual stored operational records. Similar past resolutions never auto-approve or prove a current trade.
      </p>

      {can('reports:read') && (
        <State loading={summary.isLoading} error={summary.error} retry={summary.refetch}>
          {summary.data && (
            <div className="mb-4 space-y-4">
              <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <Stat label="Trades in window" value={summary.data.total_trades} note={`${summary.data.window_days} day window`} icon={Layers} tone="bg-blue-50 text-blue-700" />
                <Stat label="Exceptions" value={summary.data.total_exceptions} note={`${summary.data.overall_exception_rate_pct}% overall rate`} icon={TrendingUp} tone="bg-red-50 text-red-700" />
                <Stat label="Brokers tracked" value={summary.data.broker_count} icon={Layers} tone="bg-emerald-50 text-emerald-700" />
                <Stat label="Top field" value={summary.data.top_fields[0] ? words(summary.data.top_fields[0].field) : '—'} note={summary.data.top_fields[0] ? `${summary.data.top_fields[0].count} occurrences` : undefined} icon={TrendingUp} tone="bg-amber-50 text-amber-700" />
              </div>

              <Card title="Broker reliability & exception rates">
                <Table columns={brokerCols} rows={summary.data.brokers.map((b) => ({ ...b, id: b.broker }))} />
              </Card>

              <div className="grid gap-4 lg:grid-cols-2">
                <Card title="Top exception categories">
                  {summary.data.top_categories.length === 0 ? <p className="text-sm text-slate-500">No exceptions in this window.</p> : (
                    <ul className="space-y-1 text-sm">{summary.data.top_categories.map((c) => <li key={c.category} className="flex justify-between"><span>{words(c.category)}</span><span className="num font-semibold">{c.count}</span></li>)}</ul>
                  )}
                </Card>
                <Card title="Top mismatched fields">
                  {summary.data.top_fields.length === 0 ? <p className="text-sm text-slate-500">No field mismatches in this window.</p> : (
                    <ul className="space-y-1 text-sm">{summary.data.top_fields.map((f) => <li key={f.field} className="flex justify-between"><span>{words(f.field)}</span><span className="num font-semibold">{f.count}</span></li>)}</ul>
                  )}
                </Card>
              </div>
            </div>
          )}
        </State>
      )}

      <Card title="Find similar approved resolutions (supporting evidence only)">
        <form className="mb-4 flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); setActiveCaseId(caseLookup.trim()) }}>
          <Field label="Exception Case ID"><input className="input !w-80" required value={caseLookup} onChange={(e) => setCaseLookup(e.target.value)} placeholder="Paste exception case UUID" /></Field>
          <Button type="submit" variant="primary">Find similar</Button>
        </form>
        {activeCaseId && (
          <State loading={similar.isLoading} error={similar.error} retry={similar.refetch}>
            {similar.data && (
              <div className="space-y-3">
                <p className="rounded bg-amber-50 p-2 text-xs text-amber-900">{similar.data.notice}</p>
                {similar.data.items.length === 0 ? <p className="text-sm text-slate-500">No matching approved historical resolutions found.</p> : (
                  <ul className="space-y-2">{similar.data.items.map((item) => (
                    <li key={item.case_id} className="rounded-lg border border-slate-200 p-3 text-sm">
                      <div className="flex flex-wrap items-center gap-2">
                        <Link className="font-semibold link" to={`/passports/${item.result_id}`}>{item.trade_ref}</Link>
                        <Badge value={item.status} />
                        <span className="text-xs text-slate-500">Score {item.similarity_score} · {item.counterparty ?? 'Unknown'}</span>
                      </div>
                      <p className="mt-1 text-xs text-slate-600">{item.match_reasons.join('; ')}</p>
                      {item.resolution_notes && <p className="mt-1 text-xs text-slate-700">{item.resolution_notes}</p>}
                    </li>
                  ))}</ul>
                )}
              </div>
            )}
          </State>
        )}
      </Card>
    </>
  )
}
