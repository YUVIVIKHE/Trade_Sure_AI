import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Check, CloudUpload, FileSpreadsheet, FileText, X } from 'lucide-react'
import { Badge, Button, Card, Field, Modal, PageTitle, Pager, SearchInput, Select, State, Table, Tabs, useAction, useNotify, type Column } from '../components/ui'
import { api, download, errorMessage, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { money, when, words } from '../lib/format'

export type Doc = { id: string; filename: string; extension: string; size: number; doc_type: string | null; status: string; error: string | null; method: string | null; page_count: number | null; warnings: string[]; uploaded_at: string; uploaded_by_name?: string }
type Issue = { field: string; code: string; message: string; severity: string }
export type Trade = { id: string; row_no: number; page: number; trade_ref: string | null; trade_date: string | null; settlement_date: string | null; side: string | null; stock: string | null; isin: string | null; quantity: string | null; price: string | null; currency: string | null; trade_value: string | null; counterparty: string | null; raw: Record<string, string | null>; issues: Issue[]; validation_status: string; duplicate_indicator: boolean; excluded: boolean; source_file?: string; document_id: string }

export const TYPES: [string, string][] = [['BROKER_CONFIRMATION', 'Broker confirmation (inbound)'], ['BANK_RECORD', 'Bank trade record (outbound)'], ['SUPPORTING', 'Supporting document']]
export const FIELDS = ['trade_ref', 'trade_date', 'settlement_date', 'side', 'stock', 'isin', 'quantity', 'price', 'currency', 'trade_value', 'counterparty'] as const
const busy = (s: string) => s === 'QUEUED' || s === 'PROCESSING'
const ACCEPT = '.pdf,.xlsx,.xls,.csv,.docx'

function FileName({ name, size, to }: { name: string; size?: number; to: string }) {
  const sheet = /\.(xlsx?|csv)$/i.test(name)
  const Icon = sheet ? FileSpreadsheet : FileText
  return (
    <span className="flex items-center gap-3">
      <span aria-hidden className={`grid size-9 shrink-0 place-items-center rounded-lg ${sheet ? 'bg-emerald-50 text-emerald-700' : 'bg-red-50 text-red-700'}`}><Icon className="size-4" /></span>
      <span><Link className="link block" to={to}>{name}</Link>{size !== undefined && <span className="block text-xs text-slate-400">{Math.max(1, Math.ceil(size / 1024))} KB</span>}</span>
    </span>
  )
}

type Pending = { key: string; name: string; percent: number; error?: string; id?: string }

export function Upload() {
  const [type, setType] = useState('')
  const [items, setItems] = useState<Pending[]>([])
  const [over, setOver] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const queries = useQueryClient()
  const notify = useNotify()
  const update = (key: string, patch: Partial<Pending>) => setItems((all) => all.map((i) => (i.key === key ? { ...i, ...patch } : i)))

  const send = (files: FileList | null) => {
    for (const file of Array.from(files ?? [])) {
      const key = `${file.name}-${Date.now()}-${Math.random()}`
      setItems((all) => [{ key, name: file.name, percent: 0 }, ...all])
      const extension = file.name.split('.').pop()?.toLowerCase() ?? ''
      if (!ACCEPT.split(',').includes('.' + extension)) { update(key, { error: 'Unsupported file type' }); continue }
      if (file.size > 15 * 1024 * 1024) { update(key, { error: 'Larger than 15 MB' }); continue }
      const body = new FormData()
      body.append('file', file)
      if (type) body.append('doc_type', type)
      api.post<Doc>('/documents/upload', body, { onUploadProgress: (e) => update(key, { percent: Math.round((100 * e.loaded) / (e.total ?? file.size)) }) })
        .then((r) => { update(key, { percent: 100, id: r.data.id }); notify(`${file.name} uploaded`) })
        .catch((e) => update(key, { error: errorMessage(e) }))
        .finally(() => queries.invalidateQueries())
    }
    if (input.current) input.current.value = ''
  }

  return (
    <>
      <PageTitle title="Document Upload" hint="Add broker confirmations and bank records" />
      <Card>
        <fieldset>
          <legend className="mb-2 text-sm font-semibold text-navy-900">Document type</legend>
          <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
            {([['', 'Detect automatically'], ...TYPES] as [string, string][]).map(([v, l]) => (
              <label key={v} className={`flex cursor-pointer items-center gap-3 rounded-xl border p-3 text-sm transition ${type === v ? 'border-navy-700 bg-blue-50 font-medium text-navy-900' : 'border-slate-200 hover:border-slate-300'}`}>
                <input type="radio" name="doc-type" className="accent-navy-900" checked={type === v} onChange={() => setType(v)} />{l}
              </label>
            ))}
          </div>
        </fieldset>
        <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
          onDrop={(e) => { e.preventDefault(); setOver(false); send(e.dataTransfer.files) }}
          className={`mt-4 rounded-2xl border-2 border-dashed px-6 py-12 text-center transition ${over ? 'border-emerald-500 bg-emerald-50' : 'border-slate-300 bg-slate-50'}`}>
          <span aria-hidden className="mx-auto mb-4 grid size-16 place-items-center rounded-full bg-white text-navy-700 shadow-sm"><CloudUpload className="size-8" /></span>
          <p className="text-base font-semibold text-navy-900">Drag and drop your files here</p>
          <p className="mb-4 mt-1 text-sm text-slate-500">or choose them from your computer</p>
          <Button variant="primary" onClick={() => input.current?.click()}>Browse files</Button>
          <input ref={input} type="file" multiple accept={ACCEPT} className="sr-only" aria-label="Choose files" onChange={(e) => send(e.target.files)} />
          <p className="mt-5 flex flex-wrap justify-center gap-2 text-xs text-slate-500">
            {['PDF', 'Scanned PDF', 'XLSX', 'XLS', 'CSV', 'DOCX', 'Max 15 MB'].map((x) => <span key={x} className="rounded-full border border-slate-200 bg-white px-2.5 py-1">{x}</span>)}
          </p>
        </div>
        {items.length > 0 && (
          <ul className="mt-4 space-y-2 text-sm">
            {items.map((i) => (
              <li key={i.key} className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 p-3">
                <span aria-hidden className={`grid size-8 place-items-center rounded-full ${i.error ? 'bg-red-100 text-red-700' : i.percent === 100 ? 'bg-emerald-100 text-emerald-700' : 'bg-blue-100 text-blue-700'}`}>
                  {i.error ? <X className="size-4" /> : i.percent === 100 ? <Check className="size-4" /> : <CloudUpload className="size-4" />}
                </span>
                <span className="min-w-48 flex-1 font-medium">{i.id ? <Link className="link" to={`/documents/${i.id}`}>{i.name}</Link> : i.name}</span>
                {i.error ? <span role="alert" className="text-red-700">{i.error}</span>
                  : <><progress className="h-2 w-40 accent-emerald-600" max={100} value={i.percent} aria-label={`Upload progress for ${i.name}`} /><span className="num w-10 text-right text-slate-500">{i.percent}%</span></>}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <div className="mt-4"><DocumentList title="Upload history" /></div>
    </>
  )
}

function DocumentList({ title }: { title: string }) {
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [type, setType] = useState('')
  const [search, setSearch] = useState('')
  const q = useQuery({
    queryKey: ['documents', page, status, type, search],
    queryFn: () => get<Page<Doc>>('/documents', { page, page_size: 15, status: status || undefined, doc_type: type || undefined, search }),
    refetchInterval: (query) => (query.state.data?.items.some((d) => busy(d.status)) ? 1500 : false),
  })
  const columns: Column<Doc>[] = [
    { header: 'File', cell: (d) => <FileName name={d.filename} size={d.size} to={`/documents/${d.id}`} /> },
    { header: 'Type', cell: (d) => words(d.doc_type) },
    { header: 'Status', cell: (d) => <><Badge value={d.status} />{d.error && <span className="ml-2 text-xs text-red-700">{d.error}</span>}</> },
    { header: 'Uploaded', cell: (d) => when(d.uploaded_at) },
    { header: 'By', cell: (d) => d.uploaded_by_name ?? '—' },
  ]
  return (
    <Card title={title} actions={<>
      <SearchInput label="Search file name" placeholder="Search file name" value={search} onChange={(v) => { setSearch(v); setPage(1) }} />
      <Select label="Type" value={type} onChange={(v) => { setType(v); setPage(1) }} options={TYPES} />
      <Select label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1) }} options={['QUEUED', 'PROCESSING', 'NEEDS_CLASSIFICATION', 'EXTRACTED', 'FAILED']} />
    </>}>
      <State loading={q.isLoading} error={q.error} retry={q.refetch} empty={q.data?.total === 0 && 'No documents yet.'}>
        <Table columns={columns} rows={q.data?.items ?? []} />
        <Pager page={page} size={15} total={q.data?.total ?? 0} onPage={setPage} />
      </State>
    </Card>
  )
}

export function Documents() {
  return <><PageTitle title="Documents" hint="Original files and their processing status" /><DocumentList title="All documents" /></>
}

function Preview({ doc }: { doc: Doc }) {
  const [url, setUrl] = useState<string>()
  const [error, setError] = useState<string>()
  useEffect(() => {
    let made: string | undefined
    let active = true
    setUrl(undefined)
    setError(undefined)
    api.get(`/documents/${doc.id}/download`, { params: { inline: true }, responseType: 'blob' })
      .then((r) => { if (active) { made = URL.createObjectURL(r.data as Blob); setUrl(made) } })
      .catch((e) => { if (active) setError(errorMessage(e)) })
    return () => { active = false; if (made) URL.revokeObjectURL(made) }
  }, [doc.id])
  if (error) return <p role="alert">{error}</p>
  return url ? <iframe title={`Preview of ${doc.filename}`} src={url} className="h-[32rem] w-full rounded border" /> : <p className="text-sm text-slate-500">Loading preview…</p>
}

export function DocumentDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const notify = useNotify()
  const [editing, setEditing] = useState<Trade | null>(null)
  const [preview, setPreview] = useState(false)
  const [type, setType] = useState('BROKER_CONFIRMATION')
  const q = useQuery({
    queryKey: ['document', id],
    queryFn: () => get<Doc & { trades: Trade[]; stages: { id: string; attempt: number; stage: string; status: string; message: string | null; at: string }[] }>(`/documents/${id}`),
    refetchInterval: (query) => (query.state.data && busy(query.state.data.status) ? 1500 : false),
  })
  const retry = useAction(() => api.post(`/documents/${id}/retry`), 'Processing restarted')
  const requeue = useAction(() => api.post(`/documents/${id}/process`), 'Queued again')
  const classify = useAction(() => api.patch(`/documents/${id}/type`, { doc_type: type }), 'Document type saved')
  const doc = q.data

  const flag = (t: Trade, field: string) => t.issues.find((i) => i.field === field)
  const columns: Column<Trade>[] = [
    ...FIELDS.map((f): Column<Trade> => ({
      header: words(f),
      cell: (t) => {
        const issue = flag(t, f)
        const value = f === 'price' || f === 'trade_value' || f === 'quantity' ? money(t[f]) : t[f] ?? '—'
        return issue
          ? <span title={issue.message} className={`rounded px-1 ${issue.severity === 'error' ? 'bg-red-100 text-red-900' : 'bg-amber-100 text-amber-900'}`}>{value === '—' ? t.raw[f] ?? 'missing' : value} ⚠<span className="sr-only">{issue.message}</span></span>
          : value
      },
    })),
    { header: 'Check', cell: (t) => <><Badge value={t.validation_status} />{t.duplicate_indicator && <span className="ml-1 text-xs text-amber-700">duplicate ref</span>}{t.excluded && <span className="ml-1 text-xs text-red-700">excluded</span>}</> },
    { header: '', cell: (t) => (can('trades:correct') ? <Button onClick={() => setEditing(t)}>Review</Button> : null) },
  ]
  const attention = doc?.trades.filter((t) => t.validation_status !== 'VALID').length ?? 0

  return (
    <State loading={q.isLoading} error={q.error} retry={q.refetch}>
      {doc && (
        <>
          <PageTitle title={doc.filename} hint={`${words(doc.doc_type)} · ${doc.method ?? 'not yet read'} · uploaded ${when(doc.uploaded_at)}`}>
            <Badge value={doc.status} />
            <Button onClick={() => download(`/documents/${doc.id}/download`).catch((e) => notify(errorMessage(e), true))}>Download original</Button>
            {doc.extension === 'pdf' && <Button onClick={() => setPreview(!preview)}>{preview ? 'Hide preview' : 'Preview'}</Button>}
            {doc.status === 'FAILED' && can('documents:write') && <Button variant="primary" busy={retry.isPending} onClick={() => retry.mutate()}>Retry processing</Button>}
            {doc.status === 'QUEUED' && can('documents:write') && <Button busy={requeue.isPending} onClick={() => requeue.mutate()}>Queue again</Button>}
          </PageTitle>
          {doc.error && <p role="alert" className="mb-3 rounded-md bg-red-50 p-3 text-sm text-red-800">{doc.error}</p>}
          {doc.warnings.map((w) => <p key={w} className="mb-2 rounded-md bg-amber-50 p-3 text-sm text-amber-900">{w}</p>)}
          {doc.status === 'NEEDS_CLASSIFICATION' && can('documents:write') && (
            <Card title="Choose the document type" className="mb-4">
              <div className="flex flex-wrap gap-2">
                <select aria-label="Document type" className="input w-auto" value={type} onChange={(e) => setType(e.target.value)}>
                  {TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
                <Button variant="primary" busy={classify.isPending} onClick={() => classify.mutate()}>Save type</Button>
              </div>
            </Card>
          )}
          {preview && <Card className="mb-4"><Preview doc={doc} /></Card>}
          <Card title={`Extracted records (${doc.trades.length})${attention ? ` · ${attention} need review` : ''}`} className="mb-4">
            <State empty={doc.trades.length === 0 && (busy(doc.status) ? 'Processing…' : 'No trade records.')}>
              <Table columns={columns} rows={doc.trades} />
            </State>
          </Card>
          <Card title="Processing stages">
            <ol className="ml-2 space-y-4 border-l-2 border-slate-200 text-sm">
              {doc.stages.map((s) => (
                <li key={s.id} className="relative flex flex-wrap gap-3 pl-5">
                  <span aria-hidden className={`absolute -left-[7px] top-1.5 size-3 rounded-full ring-4 ring-white ${s.status === 'FAILED' ? 'bg-red-500' : 'bg-emerald-500'}`} />
                  <span className="w-28 font-medium">{words(s.stage)}</span>
                  <span className={s.status === 'FAILED' ? 'text-red-700' : 'text-emerald-700'}>{words(s.status)}</span>
                  <span className="text-slate-500">attempt {s.attempt} · {when(s.at)}</span>
                  <span>{s.message}</span>
                </li>
              ))}
              {doc.stages.length === 0 && <li className="text-slate-500">Waiting in the queue.</li>}
            </ol>
          </Card>
          {editing && <ReviewDialog trade={editing} onClose={() => setEditing(null)} />}
        </>
      )}
    </State>
  )
}

export function ReviewDialog({ trade, onClose }: { trade: Trade; onClose: () => void }) {
  const initial = Object.fromEntries(FIELDS.map((f) => [f, trade[f] ?? '']))
  const [values, setValues] = useState<Record<string, string>>(initial)
  const [reason, setReason] = useState('')
  const history = useQuery({ queryKey: ['trade', trade.id], queryFn: () => get<{ locked: boolean; corrections: { id: string; field: string; old_value: string | null; new_value: string | null; reason: string; user_name: string; created_at: string }[] }>(`/trades/${trade.id}`) })
  const save = useAction(() => api.post(`/trades/${trade.id}/review`, { changes: Object.fromEntries(Object.entries(values).filter(([k, v]) => v !== initial[k])), reason }), 'Record saved', onClose)
  return (
    <Modal title={`Review ${trade.trade_ref ?? 'record'}`} onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); save.mutate() }} className="space-y-3">
        <p className="text-sm text-slate-600">Compare each value with the original document. The extracted original is always kept.</p>
        {trade.issues.length > 0 && <ul className="rounded bg-amber-50 p-3 text-xs text-amber-900">{trade.issues.map((i, n) => <li key={n}>{i.message}</li>)}</ul>}
        {history.data?.locked && <p role="alert" className="rounded bg-blue-50 p-3 text-sm">This record has been reconciled. Change it through an amendment request on its exception.</p>}
        <div className="grid grid-cols-2 gap-3">
          {FIELDS.map((f) => (
            <Field key={f} label={words(f)}>
              <input className="input" value={values[f]} onChange={(e) => setValues({ ...values, [f]: e.target.value })} />
              <span className="text-xs text-slate-500">Read as: {trade.raw[f] ?? 'nothing'}</span>
            </Field>
          ))}
        </div>
        <Field label="Reason"><input className="input" required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        {history.data?.corrections.length ? (
          <ul className="text-xs text-slate-600">{history.data.corrections.map((c) => <li key={c.id}>{when(c.created_at)} · {c.user_name} changed {words(c.field)} from {c.old_value ?? 'empty'} to {c.new_value ?? 'empty'} ({c.reason})</li>)}</ul>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" busy={save.isPending} disabled={history.data?.locked}>Save as verified</Button>
        </div>
      </form>
    </Modal>
  )
}

export function Trades() {
  const [params] = useSearchParams()
  const [direction, setDirection] = useState(params.get('direction') ?? 'inbound')
  const [page, setPage] = useState(1)
  const [search, setSearch] = useState('')
  const [validation, setValidation] = useState('')
  const q = useQuery({ queryKey: ['trades', direction, page, search, validation], queryFn: () => get<Page<Trade>>(`/trades/${direction}`, { page, page_size: 25, search, validation: validation || undefined }) })
  const columns: Column<Trade>[] = [
    { header: 'Ref', cell: (t) => <span className="font-medium">{t.trade_ref ?? '—'}</span> },
    { header: 'Trade date', cell: (t) => t.trade_date ?? '—' }, { header: 'Settlement', cell: (t) => t.settlement_date ?? '—' },
    { header: 'Side', cell: (t) => (t.side ? <span className={`rounded-md px-2 py-0.5 text-xs font-bold ${t.side === 'BUY' ? 'bg-emerald-50 text-emerald-700' : 'bg-orange-50 text-orange-700'}`}>{t.side}</span> : '—') },
    { header: 'Stock', cell: (t) => <span className="whitespace-nowrap">{t.stock ?? '—'}</span> }, { header: 'ISIN', cell: (t) => <span className="font-mono text-xs">{t.isin ?? '—'}</span> },
    { header: 'Quantity', right: true, cell: (t) => money(t.quantity) }, { header: 'Price', right: true, cell: (t) => money(t.price) },
    { header: 'Value', right: true, cell: (t) => money(t.trade_value, t.currency) }, { header: 'Counterparty', cell: (t) => t.counterparty ?? '—' },
    { header: 'Source', cell: (t) => <Link className="link" to={`/documents/${t.document_id}`}>{t.source_file}</Link> },
    { header: 'Check', cell: (t) => <Badge value={t.validation_status} /> },
  ]
  return (
    <>
      <PageTitle title="Trade Records" hint="Standardised records from all documents" />
      <div className="mb-4"><Tabs label="Direction" value={direction} onChange={(d) => { setDirection(d); setPage(1) }} options={[['inbound', 'Broker (inbound)'], ['outbound', 'Bank (outbound)']]} /></div>
      <Card title={`${q.data?.total ?? 0} records`} actions={<>
        <SearchInput label="Search trades" placeholder="Ref, stock or ISIN" value={search} onChange={(v) => { setSearch(v); setPage(1) }} />
        <Select label="Check" value={validation} onChange={(v) => { setValidation(v); setPage(1) }} options={['VALID', 'NEEDS_REVIEW', 'INVALID']} />
      </>}>
        <State loading={q.isLoading} error={q.error} retry={q.refetch} empty={q.data?.total === 0 && 'No records.'}>
          <Table columns={columns} rows={q.data?.items ?? []} />
          <Pager page={page} size={25} total={q.data?.total ?? 0} onPage={setPage} />
        </State>
      </Card>
    </>
  )
}
