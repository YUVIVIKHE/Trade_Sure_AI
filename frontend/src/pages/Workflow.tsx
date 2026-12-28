import { useQuery } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { BookOpen, Download, FileSearch, FileText, Mail, Paperclip, ShieldAlert, ShieldCheck, ShieldQuestion, Sparkles, Trash2 } from 'lucide-react'
import { Badge, Button, Card, Confirm, Field, PageTitle, Pager, SearchInput, Select, State, Stat, Table, Tabs, useAction, useNotify, type Column } from '../components/ui'
import { api, download, errorMessage, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { when, words } from '../lib/format'
import { EmailEditor, type Email } from './ExceptionDetail'
import { exposure } from './Reconciliation'

export const CASE_STATUSES = ['OPEN', 'ASSIGNED', 'IN_PROGRESS', 'PENDING_BROKER', 'PENDING_APPROVAL', 'RESOLVED', 'CLOSED']
export type CaseRow = { id: string; batch_id: string; trade_ref: string; stock: string; status: string; result_status: string; priority: string; risk_score: number; exposure: string | null; exposure_currency: string | null; assignee_id: string | null; assignee_name: string | null; mismatched_fields: string[]; explanation: string }
export type Person = { id: string; full_name: string; role: string }
export const usePeople = () => useQuery({ queryKey: ['assignable'], queryFn: () => get<Person[]>('/users/assignable') })

function CaseList({ extra }: { extra?: string }) {
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [priority, setPriority] = useState('')
  const [search, setSearch] = useState('')
  const [mine, setMine] = useState(false)
  const q = useQuery({ queryKey: ['exceptions', page, status, priority, search, mine], queryFn: () => get<Page<CaseRow>>('/exceptions', { page, page_size: 25, status: status || undefined, priority: priority || undefined, search, mine: mine || undefined }) })
  const columns: Column<CaseRow>[] = [
    { header: 'Trade ref', cell: (c) => <Link className="font-medium link" to={`/exceptions/${c.id}`}>{c.trade_ref}</Link> },
    { header: 'Stock', cell: (c) => c.stock },
    { header: 'Exception', cell: (c) => <Badge value={c.result_status} /> },
    { header: 'Fields', cell: (c) => c.mismatched_fields.map((f) => words(f)).join(', ') || '—' },
    { header: 'Priority', cell: (c) => <Badge value={c.priority} /> },
    { header: 'Score', cell: (c) => (
      <span className="flex items-center gap-2"><span aria-hidden className="h-1.5 w-14 rounded-full bg-slate-100"><span className={`block h-1.5 rounded-full ${c.priority === 'HIGH' ? 'bg-red-500' : c.priority === 'MEDIUM' ? 'bg-amber-500' : 'bg-sky-500'}`} style={{ width: `${Math.min(100, c.risk_score)}%` }} /></span><span className="num">{c.risk_score}</span></span>
    ) },
    { header: 'Exposure', right: true, cell: exposure },
    { header: 'Workflow', cell: (c) => <Badge value={c.status} /> },
    { header: 'Assignee', cell: (c) => c.assignee_name ?? 'Unassigned' },
  ]
  return (
    <Card title={extra} actions={<>
      <SearchInput label="Search trade reference" placeholder="Trade ref" value={search} onChange={(v) => { setSearch(v); setPage(1) }} />
      <Select label="Workflow" value={status} onChange={(v) => { setStatus(v); setPage(1) }} options={CASE_STATUSES} />
      <Select label="Priority" value={priority} onChange={(v) => { setPriority(v); setPage(1) }} options={['HIGH', 'MEDIUM', 'LOW']} />
      <label className="flex items-center gap-1 text-sm"><input type="checkbox" checked={mine} onChange={(e) => { setMine(e.target.checked); setPage(1) }} /> Assigned to me</label>
    </>}>
      <State loading={q.isLoading} error={q.error} retry={q.refetch} empty={q.data?.total === 0 && 'No exceptions match.'}>
        <Table columns={columns} rows={q.data?.items ?? []} />
        <Pager page={page} size={25} total={q.data?.total ?? 0} onPage={setPage} />
      </State>
    </Card>
  )
}

function PriorityStat({ priority, label, icon, tone }: { priority: string; label: string; icon: typeof ShieldAlert; tone: string }) {
  const q = useQuery({ queryKey: ['exceptions', 'count', priority], queryFn: () => get<Page<CaseRow>>('/exceptions', { priority, page_size: 1 }) })
  return <Stat label={label} value={q.data?.total ?? '—'} note="All runs, any workflow state" icon={icon} tone={tone} />
}

export function Exceptions() {
  return (
    <>
      <PageTitle title="Exceptions" hint="Highest risk first, across all runs" />
      <div className="mb-4 grid gap-4 sm:grid-cols-3">
        <PriorityStat priority="HIGH" label="High priority" icon={ShieldAlert} tone="bg-red-50 text-red-700" />
        <PriorityStat priority="MEDIUM" label="Medium priority" icon={ShieldQuestion} tone="bg-amber-50 text-amber-700" />
        <PriorityStat priority="LOW" label="Low priority" icon={ShieldCheck} tone="bg-sky-50 text-sky-700" />
      </div>
      <CaseList />
    </>
  )
}

type Knowledge = { id: string; title: string; category: string; filename: string; created_at: string }
type AiProviderStatus = { provider: string; agent_mode: string; live_agents_enabled: boolean; key_configured: boolean; model: string | null; embedding_status?: { available: boolean; provider?: string; model_id?: string; mode?: string } }
export function AiHome() {
  const { can } = useAuth()
  const docs = useQuery({ queryKey: ['knowledge'], queryFn: () => get<Knowledge[]>('/knowledge') })
  const status = useQuery({ queryKey: ['ai-provider-status'], queryFn: () => get<AiProviderStatus>('/ai/provider-status') })
  const [title, setTitle] = useState('')
  const [category, setCategory] = useState('SOP')
  const [file, setFile] = useState<File | null>(null)
  const [removing, setRemoving] = useState<Knowledge | null>(null)
  const add = useAction(() => { const body = new FormData(); body.append('title', title); body.append('category', category); body.append('file', file!); return api.post('/knowledge', body) }, 'Policy document added', () => setTitle(''))
  const remove = useAction((id: string) => api.delete(`/knowledge/${id}`), 'Policy document removed')
  return (
    <>
      <PageTitle title="AI Investigation" hint="Open an exception to request an explanation. AI never changes records or decisions." />
      <section className="mb-4 rounded-2xl bg-gradient-to-r from-navy-950 to-navy-700 p-6 text-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 className="flex items-center gap-2 text-lg font-semibold"><Sparkles aria-hidden className="size-5 text-emerald-400" />AI-assisted investigation</h2>
          <span className="rounded-full bg-emerald-400/20 px-3 py-1 text-xs font-semibold text-emerald-200">
            {status.data?.live_agents_enabled
              ? `LIVE · ${status.data.provider.toUpperCase()}${status.data.model ? ` (${status.data.model})` : ''}`
              : 'LOCAL_RULES · no LLM inference'}
          </span>
        </div>
        {status.data?.embedding_status && (
          <p className="mt-2 text-xs text-slate-300">
            Embeddings: {status.data.embedding_status.available ? `${status.data.embedding_status.provider ?? 'ready'} (${status.data.embedding_status.model_id ?? 'active'})` : `Keyword fallback (${status.data.embedding_status.model_id ?? 'local'})`}
          </p>
        )}
        <ol className="mt-4 grid gap-3 text-sm md:grid-cols-3">
          {[[FileSearch, 'Open an exception', 'Pick one from the list below'], [Sparkles, 'Generate an explanation', 'Based only on the stored evidence and your policies'], [ShieldCheck, 'Verify and decide', 'AI never changes records or decisions']].map(([Icon, title, text]) => {
            const I = Icon as typeof Sparkles
            return <li key={title as string} className="flex gap-3 rounded-xl bg-white/10 p-4 ring-1 ring-inset ring-white/15"><I aria-hidden className="size-5 shrink-0 text-emerald-400" /><span><span className="block font-medium">{title as string}</span><span className="text-slate-300">{text as string}</span></span></li>
          })}
        </ol>
      </section>
      <Card title="Policy knowledge base" className="mb-4">
        <p className="mb-3 text-sm text-slate-500">Current approved knowledge is retrieved locally and attached as cited evidence to advisory investigations.</p>
        <Link className="mb-3 inline-block text-sm font-medium link" to="/knowledge">Open Knowledge Center</Link>
        <State loading={docs.isLoading} error={docs.error} empty={docs.data?.length === 0 && 'No policy documents.'}>
          <ul className="mb-4 grid gap-3 text-sm md:grid-cols-2 xl:grid-cols-3">{docs.data?.map((d) => (
            <li key={d.id} className="flex items-center gap-3 rounded-xl border border-slate-200 p-3">
              <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-lg bg-blue-50 text-blue-700"><BookOpen className="size-4" /></span>
              <span className="min-w-0 flex-1"><span className="block truncate font-medium">{d.title}</span><span className="block truncate text-xs text-slate-400">{words(d.category)} · {d.filename}</span></span>
              {can('knowledge:manage') && <button type="button" aria-label={`Remove ${d.title}`} className="rounded-lg p-2 text-slate-400 hover:bg-red-50 hover:text-red-700" onClick={() => setRemoving(d)}><Trash2 className="size-4" aria-hidden /></button>}
            </li>
          ))}</ul>
        </State>
        {can('knowledge:manage') && (
          <form className="grid items-end gap-3 rounded-xl bg-slate-50 p-4 md:grid-cols-[1fr_1fr_1.4fr_auto]" onSubmit={(e) => { e.preventDefault(); add.mutate() }}>
            <Field label="Title"><input className="input" required value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
            <Field label="Category"><select className="input" value={category} onChange={(e) => setCategory(e.target.value)}>{['SOP', 'BROKER_RULES', 'RECONCILIATION_POLICY', 'EXCEPTION_HANDLING', 'SETTLEMENT', 'GUIDELINE'].map((c) => <option key={c} value={c}>{words(c)}</option>)}</select></Field>
            <Field label="File (TXT, MD, PDF, DOCX)"><input type="file" className="input" required accept=".txt,.md,.pdf,.docx" onChange={(e) => setFile(e.target.files?.[0] ?? null)} /></Field>
            <Button type="submit" variant="primary" busy={add.isPending}>Add</Button>
          </form>
        )}
      </Card>
      <CaseList extra="Exceptions to investigate" />
      {removing && <Confirm danger title="Remove policy document" message={`Remove "${removing.title}" from the knowledge base?`} confirmLabel="Remove" onConfirm={() => remove.mutate(removing.id)} onClose={() => setRemoving(null)} />}
    </>
  )
}

type KnowledgeDoc = {
  id: string; family_id: string; document_code: string; version: number; title: string;
  category: string; filename: string; description: string; issuer: string; source_reference: string;
  effective_from: string | null; effective_to: string | null; status: string; review_status: string;
  approval_status: string; indexing_mode: string; chunk_count: number; embedding_count: number;
  uploaded_at: string | null; approved_at: string | null
}
type KnowledgeHit = {
  document_id: string; document_code: string; title: string; category: string; issuer: string;
  document_version: number; document_status: string; chunk_id: string; source_location: string;
  heading: string; excerpt: string; effective_from: string | null; effective_to: string | null;
  retrieval_methods: string[]; retrieval_mode: string; relevance_score: number
}
type KnowledgeSearch = { mode: string; semantic_available: boolean; items: KnowledgeHit[];
  insufficient_evidence: boolean; message: string | null; conflicts: { group: string; sources: { document_id: string; title: string; document_version: number; effective_from: string | null; chunk_id: string }[] }[] }

export function KnowledgeCenter() {
  const [searchParams] = useSearchParams()
  const { can } = useAuth()
  const [query, setQuery] = useState('')
  const [title, setTitle] = useState('')
  const [category, setCategory] = useState(searchParams.has('document') ? '' : 'INTERNAL_OPERATIONAL_POLICY')
  const [issuer, setIssuer] = useState('Fictional demonstration source')
  const [sourceReference, setSourceReference] = useState('')
  const [description, setDescription] = useState('')
  const [effectiveFrom, setEffectiveFrom] = useState('')
  const [effectiveTo, setEffectiveTo] = useState('')
  const [submitForReview, setSubmitForReview] = useState(true)
  const [file, setFile] = useState<File | null>(null)
  const [familyId, setFamilyId] = useState('')
  const [selected, setSelected] = useState(searchParams.get('document') ?? '')
  const manageable = can('knowledge:manage')
  const approvable = can('knowledge:approve')
  const docs = useQuery({ queryKey: ['knowledge-center', category], queryFn: () => get<KnowledgeDoc[]>('/knowledge', { category: category || undefined }) })
  const embedding = useQuery({ queryKey: ['knowledge-embedding-status'], queryFn: () => get<{ available: boolean; provider: string; model_id: string; dimension?: number; reason?: string }>('/knowledge/embedding-status') })
  const search = useQuery({ queryKey: ['knowledge-search', query], enabled: query.trim().length > 1,
    queryFn: () => get<KnowledgeSearch>('/knowledge/search', { q: query, limit: 8 }) })
  const detail = useQuery({ queryKey: ['knowledge-detail', selected], enabled: Boolean(selected),
    queryFn: () => get<KnowledgeDoc & { chunks: { id: string; position: number; source_location: string; heading: string; text: string }[] }>(`/knowledge/${selected}`) })
  const history = useQuery({ queryKey: ['knowledge-versions', selected], enabled: Boolean(selected),
    queryFn: () => get<KnowledgeDoc[]>(`/knowledge/${selected}/versions`) })
  const upload = useAction(() => {
    if (!file) return Promise.reject(new Error('Choose a knowledge file first'))
    const body = new FormData()
    body.append('title', title); body.append('category', category); body.append('issuer', issuer)
    body.append('source_reference', sourceReference); body.append('description', description)
    if (effectiveFrom) body.append('effective_from', effectiveFrom)
    if (effectiveTo) body.append('effective_to', effectiveTo)
    if (familyId) body.append('family_id', familyId)
    body.append('submit_for_review', String(submitForReview))
    body.append('file', file)
    return api.post('/knowledge', body)
  }, 'Knowledge version uploaded for review', () => { setFile(null); setTitle(''); setFamilyId('') })
  const approve = useAction<string>((id) => api.post(`/knowledge/${id}/approve`), 'Knowledge version approved')
  const submit = useAction<string>((id) => api.post(`/knowledge/${id}/submit-for-review`), 'Draft submitted for review')
  const archive = useAction<string>((id) => api.post(`/knowledge/${id}/archive`), 'Knowledge version archived')
  const reprocess = useAction<string>((id) => api.post(`/knowledge/${id}/reprocess`), 'Knowledge source reprocessed')
  const reindex = useAction<string>((id) => api.post(`/knowledge/${id}/reindex`), 'Knowledge index refreshed')
  const categories = ['', 'REGULATORY_REFERENCE', 'SETTLEMENT_GUIDANCE', 'INTERNAL_OPERATIONAL_POLICY',
    'RECONCILIATION_RULES', 'STANDARD_OPERATING_PROCEDURE', 'EXCEPTION_RESOLUTION',
    'APPROVED_HISTORICAL_CASE', 'SOP', 'BROKER_RULES', 'RECONCILIATION_POLICY',
    'EXCEPTION_HANDLING', 'SETTLEMENT', 'GUIDELINE']
  return <>
    <PageTitle title="Knowledge Center" hint="Versioned policy evidence for investigations. Only current, approved, effective sources enter active retrieval." />
    <div className="mb-4 grid gap-3 sm:grid-cols-2">
      <Card title="Retrieval provider">
        <div className="flex flex-wrap items-center gap-2"><Badge value={embedding.data?.available ? 'LOCAL_EMBEDDINGS_READY' : 'KEYWORD_FALLBACK'} />
          <span className="break-all text-xs text-slate-600">{embedding.data?.model_id ?? 'Checking local model…'}</span></div>
        <p className="mt-2 text-xs text-slate-500">{embedding.data?.available ? `Local sentence embeddings active (${embedding.data.dimension} dimensions).` : embedding.data?.reason ?? 'Semantic retrieval availability has not been verified.'}</p>
      </Card>
      <Card title="Governance">
        <p className="text-sm text-slate-600">Uploads remain in review until an authorized reviewer approves them. A new approved version supersedes the previous active version. Uploaded content is treated as untrusted source data.</p>
      </Card>
    </div>
    <Card title="Search approved knowledge" className="mb-4">
      <Field label="Search policy and operational guidance"><input className="input w-full" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="e.g. execution price discrepancy, independent approval" /></Field>
      {search.data && <div className="mt-4">
        <div className="mb-3 flex flex-wrap items-center gap-2"><span className="text-sm font-semibold">Retrieval mode</span><Badge value={search.data.mode} />
          {!search.data.semantic_available && <span className="text-xs text-amber-800">Semantic provider unavailable; these are keyword fallback results.</span>}</div>
        {search.data.message && <p role="status" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">{search.data.message}</p>}
        {search.data.conflicts.map((conflict) => <p key={conflict.group} role="alert" className="mt-2 rounded-lg bg-red-50 p-3 text-sm text-red-800">Conflicting approved sources in {conflict.group}: {conflict.sources.map((source) => `${source.title} v${source.document_version}`).join(' · ')}</p>)}
        <ol className="mt-3 grid gap-3">{search.data.items.map((hit) => <li key={hit.chunk_id} className="rounded-xl border border-slate-200 p-4">
          <div className="flex flex-wrap items-center gap-2"><button type="button" className="font-semibold link" onClick={() => { setSelected(hit.document_id); setCategory('') }}>{hit.title}</button><Badge value={`V${hit.document_version}`} /><Badge value={hit.category} /><span className="text-xs text-slate-500">{hit.source_location} · rank signal {hit.relevance_score}</span></div>
          {hit.heading && <p className="mt-2 text-xs font-semibold text-slate-600">{hit.heading}</p>}<p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">{hit.excerpt}</p>
          <p className="mt-2 break-all text-[11px] text-slate-400">Document {hit.document_id} · chunk {hit.chunk_id} · {hit.retrieval_methods.join(' + ')} · effective {hit.effective_from ?? 'not specified'}–{hit.effective_to ?? 'open'}</p>
        </li>)}</ol>
      </div>}
    </Card>
    <Card title="Knowledge library" className="mb-4" actions={<label className="text-xs text-slate-600">Category <select className="input ml-1 !w-auto" value={category} onChange={(event) => setCategory(event.target.value)}><option value="">All categories</option>{categories.slice(1).map((item) => <option key={item} value={item}>{words(item)}</option>)}</select></label>}>
      <State loading={docs.isLoading} error={docs.error} empty={docs.data?.length === 0 && 'No knowledge documents match this filter.'}>
        <ul className="grid gap-3 lg:grid-cols-2">{docs.data?.map((doc) => <li key={doc.id} className="min-w-0 rounded-xl border border-slate-200 p-4">
          <div className="flex flex-wrap items-start justify-between gap-2"><div className="min-w-0"><button type="button" className="break-words text-left font-semibold text-navy-900 underline decoration-slate-300 underline-offset-2" onClick={() => setSelected(selected === doc.id ? '' : doc.id)}>{doc.title}</button><p className="mt-1 break-all text-xs text-slate-500">{doc.filename} · v{doc.version} · {doc.issuer}</p></div><Badge value={doc.status} /></div>
          <div className="mt-2 flex flex-wrap gap-2 text-xs"><Badge value={doc.review_status} /><Badge value={doc.approval_status} /><Badge value={doc.indexing_mode} /><span>{doc.chunk_count} chunks · {doc.embedding_count} embeddings</span></div>
          {doc.source_reference && <p className="mt-2 break-all text-xs text-slate-500">Source: {doc.source_reference}</p>}
          <div className="mt-3 flex flex-wrap gap-2">
            {approvable && doc.status === 'READY_FOR_REVIEW' && <Button variant="primary" busy={approve.isPending} onClick={() => approve.mutate(doc.id)}>Approve version</Button>}
            {manageable && doc.status === 'DRAFT' && <Button variant="primary" busy={submit.isPending} onClick={() => submit.mutate(doc.id)}>Submit for review</Button>}
            {manageable && doc.status !== 'APPROVED' && doc.status !== 'ARCHIVED' && <Button busy={reprocess.isPending} onClick={() => reprocess.mutate(doc.id)}>Reprocess</Button>}
            {manageable && doc.status !== 'ARCHIVED' && <Button busy={reindex.isPending} onClick={() => reindex.mutate(doc.id)}>Reindex</Button>}
            {manageable && doc.status !== 'ARCHIVED' && <Button variant="danger" busy={archive.isPending} onClick={() => archive.mutate(doc.id)}>Archive</Button>}
            {manageable && <Button onClick={() => { setFamilyId(doc.id); setTitle(doc.title); setCategory(doc.category) }}>Upload next version</Button>}
          </div>
          {selected === doc.id && <div className="mt-3 border-t border-slate-100 pt-3">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Version history</h3><ul className="mt-2 flex flex-wrap gap-2">{history.data?.map((item) => <li key={item.id}><Badge value={`v${item.version} ${item.status}`} /></li>)}</ul>
            {detail.data?.chunks.map((chunk) => <article key={chunk.id} className="mt-3 rounded-lg bg-slate-50 p-3"><p className="text-xs font-medium text-slate-600">{chunk.heading || 'Source excerpt'} · {chunk.source_location}</p><p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">{chunk.text}</p><p className="mt-1 break-all text-[10px] text-slate-400">Chunk {chunk.id}</p></article>)}
          </div>}
        </li>)}</ul>
      </State>
    </Card>
    {manageable && <Card title={familyId ? `Upload next version · ${title}` : 'Upload knowledge document'}>
      <form className="grid gap-3 md:grid-cols-2" onSubmit={(event) => { event.preventDefault(); upload.mutate() }}>
        <Field label="Source title"><input className="input" required maxLength={200} value={title} onChange={(event) => setTitle(event.target.value)} /></Field>
        <Field label="Category"><select className="input" value={category} onChange={(event) => setCategory(event.target.value)}>{categories.slice(1).map((item) => <option key={item} value={item}>{words(item)}</option>)}</select></Field>
        <Field label="Issuing organization"><input className="input" required value={issuer} onChange={(event) => setIssuer(event.target.value)} /></Field>
        <Field label="Source reference (URL or internal reference)"><input className="input" value={sourceReference} onChange={(event) => setSourceReference(event.target.value)} /></Field>
        <Field label="Effective from"><input className="input" type="date" value={effectiveFrom} onChange={(event) => setEffectiveFrom(event.target.value)} /></Field>
        <Field label="Effective to"><input className="input" type="date" value={effectiveTo} onChange={(event) => setEffectiveTo(event.target.value)} /></Field>
        <Field label="Description"><input className="input" value={description} onChange={(event) => setDescription(event.target.value)} /></Field>
        <Field label="File (TXT, MD, text PDF, DOCX, CSV, XLSX)"><input className="input" type="file" required accept=".txt,.md,.pdf,.docx,.csv,.xlsx" onChange={(event) => setFile(event.target.files?.[0] ?? null)} /></Field>
        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={submitForReview} onChange={(event) => setSubmitForReview(event.target.checked)} /> Submit directly for review</label>
        <div className="md:col-span-2"><Button type="submit" variant="primary" busy={upload.isPending}>{submitForReview ? 'Upload for review' : 'Save draft'}</Button></div>
      </form>
    </Card>}
  </>
}

type Ticket = { id: string; code: string; trade_ref: string; category: string; priority: string; status: string; assignee_id: string | null; assignee_name: string | null; due_date: string | null; created_at: string; description: string; resolution_notes: string; case_id: string }
export function Tickets() {
  const [page, setPage] = useState(1)
  const [status, setStatus] = useState('')
  const [search, setSearch] = useState('')
  const q = useQuery({ queryKey: ['tickets', page, status, search], queryFn: () => get<Page<Ticket>>('/tickets', { page, page_size: 25, status: status || undefined, search }) })
  const columns: Column<Ticket>[] = [
    { header: 'Ticket', cell: (t) => <Link className="font-medium link" to={`/tickets/${t.id}`}>{t.code}</Link> },
    { header: 'Trade ref', cell: (t) => t.trade_ref }, { header: 'Category', cell: (t) => words(t.category) },
    { header: 'Priority', cell: (t) => <Badge value={t.priority} /> }, { header: 'Status', cell: (t) => <Badge value={t.status} /> },
    { header: 'Assignee', cell: (t) => t.assignee_name ?? 'Unassigned' }, { header: 'Due', cell: (t) => t.due_date ?? '—' }, { header: 'Created', cell: (t) => when(t.created_at) },
  ]
  return (
    <>
      <PageTitle title="Tickets" hint="Create tickets from an exception" />
      <Card actions={<>
        <SearchInput label="Search trade reference" placeholder="Trade ref" value={search} onChange={(v) => { setSearch(v); setPage(1) }} />
        <Select label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1) }} options={CASE_STATUSES} />
      </>}>
        <State loading={q.isLoading} error={q.error} retry={q.refetch} empty={q.data?.total === 0 && 'No tickets.'}>
          <Table columns={columns} rows={q.data?.items ?? []} />
          <Pager page={page} size={25} total={q.data?.total ?? 0} onPage={setPage} />
        </State>
      </Card>
    </>
  )
}

function AttachmentPicker({ busy, onPick }: { busy: boolean; onPick: (file: File) => void }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const pick = (file?: File) => { if (file && !busy) onPick(file) }
  return (
    <div onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files[0]) }}
      className={`flex flex-col items-center rounded-xl border-2 border-dashed px-4 py-6 text-center transition ${over ? 'border-emerald-500 bg-emerald-50' : 'border-slate-300 bg-slate-50'}`}>
      <span aria-hidden className="mb-3 grid size-11 place-items-center rounded-full bg-white text-navy-700 shadow-sm"><Paperclip className="size-5" /></span>
      <p className="mb-3 text-sm text-slate-600">Drag a file here, or</p>
      <Button variant="primary" busy={busy} onClick={() => input.current?.click()}>Choose file</Button>
      <input ref={input} type="file" className="sr-only" tabIndex={-1} aria-label="Add attachment" accept=".pdf,.png,.jpg,.jpeg,.txt,.csv,.xlsx,.xls,.docx,.eml"
        onChange={(e) => { pick(e.target.files?.[0]); e.target.value = '' }} />
      <p className="mt-3 text-xs text-slate-400">PDF, image, TXT, CSV, Excel, DOCX or EML, up to 10 MB</p>
    </div>
  )
}

export function TicketDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const notify = useNotify()
  const people = usePeople()
  const q = useQuery({ queryKey: ['ticket', id], queryFn: () => get<Ticket & { attachments: { id: string; filename: string; size: number }[]; events: { id: string; kind: string; message: string; user_name: string | null; at: string }[] }>(`/tickets/${id}`) })
  const [notes, setNotes] = useState<string | null>(null)
  const patch = useAction((body: object) => api.patch(`/tickets/${id}`, body), 'Ticket updated')
  const attach = useAction((file: File) => { const body = new FormData(); body.append('file', file); return api.post(`/tickets/${id}/attachments`, body) }, 'Attachment added')
  const t = q.data
  const editable = can('tickets:write') && t?.status !== 'CLOSED'
  return (
    <State loading={q.isLoading} error={q.error} retry={q.refetch}>
      {t && (
        <>
          <PageTitle title={`${t.code} · ${t.trade_ref}`} hint={words(t.category)}>
            <Badge value={t.priority} /><Badge value={t.status} /><Link className="text-sm link" to={`/exceptions/${t.case_id}`}>Open exception</Link>
          </PageTitle>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Details">
              <p className="mb-4 whitespace-pre-wrap text-sm">{t.description}</p>
              <div className="grid gap-3 sm:grid-cols-3">
                <Field label="Status"><select className="input" disabled={!editable} value={t.status} onChange={(e) => patch.mutate({ status: e.target.value })}>{CASE_STATUSES.map((s) => <option key={s} value={s}>{words(s)}</option>)}</select></Field>
                <Field label="Assigned staff"><select className="input" disabled={!editable} value={t.assignee_id ?? ''} onChange={(e) => e.target.value && patch.mutate({ assignee_id: e.target.value })}><option value="">Unassigned</option>{people.data?.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}</select></Field>
                <Field label="Due date"><input type="date" className="input" disabled={!editable} value={t.due_date ?? ''} onChange={(e) => e.target.value && patch.mutate({ due_date: e.target.value })} /></Field>
              </div>
              <div className="mt-3">
                <Field label="Resolution notes"><textarea className="input" rows={4} disabled={!editable} value={notes ?? t.resolution_notes} onChange={(e) => setNotes(e.target.value)} /></Field>
                {editable && <Button className="mt-2" disabled={notes === null} busy={patch.isPending} onClick={() => { patch.mutate({ resolution_notes: notes }); setNotes(null) }}>Save notes</Button>}
              </div>
            </Card>
            <div className="space-y-4">
              <Card title={t.attachments.length ? `Attachments (${t.attachments.length})` : 'Attachments'}>
                {t.attachments.length > 0 && (
                  <ul className="mb-4 space-y-2 text-sm">{t.attachments.map((a) => (
                    <li key={a.id} className="flex items-center gap-3 rounded-xl border border-slate-200 p-3">
                      <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-lg bg-blue-50 text-blue-700"><FileText className="size-4" /></span>
                      <span className="min-w-0 flex-1"><span className="block truncate font-medium text-navy-900">{a.filename}</span><span className="block text-xs text-slate-400">{Math.max(1, Math.ceil(a.size / 1024))} KB</span></span>
                      <button type="button" aria-label={`Download ${a.filename}`} title="Download" className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-navy-900" onClick={() => download(`/attachments/${a.id}`).catch((e) => notify(errorMessage(e), true))}><Download aria-hidden className="size-4" /></button>
                    </li>
                  ))}</ul>
                )}
                {editable ? <AttachmentPicker busy={attach.isPending} onPick={(file) => attach.mutate(file)} />
                  : t.attachments.length === 0 && <p className="text-sm text-slate-500">No attachments.</p>}
              </Card>
              <Card title="Activity"><ol className="ml-1 space-y-4 border-l-2 border-slate-200 text-sm">{t.events.map((e) => <li key={e.id} className="relative pl-5"><span aria-hidden className="absolute -left-[7px] top-1 size-3 rounded-full bg-emerald-500 ring-4 ring-white" /><span className="block text-xs text-slate-400">{when(e.at)} · {e.user_name ?? 'System'}</span>{e.message}</li>)}</ol></Card>
            </div>
          </div>
        </>
      )}
    </State>
  )
}

export function Emails() {
  const [page, setPage] = useState(1)
  const [open, setOpen] = useState<string | null>(null)
  const q = useQuery({ queryKey: ['emails', page], queryFn: () => get<Page<Email & { trade_ref: string; case_id: string }>>('/email-drafts', { page, page_size: 15 }) })
  const selected = q.data?.items.find((e) => e.id === open)
  return (
    <>
      <PageTitle title="Email Drafts" hint="Nothing is sent unless you press Send and confirm" />
      <State loading={q.isLoading} error={q.error} retry={q.refetch}>
        {q.data?.total === 0 ? <Card><State empty="No drafts. Create one from an exception."><span /></State></Card> : (
          <div className="grid gap-4 lg:grid-cols-[22rem_1fr]">
            <Card title="Drafts">
              <ul className="-m-2 space-y-1">{q.data?.items.map((e) => (
                <li key={e.id}>
                  <button type="button" aria-pressed={open === e.id} onClick={() => setOpen(e.id)}
                    className={`flex w-full gap-3 rounded-xl p-3 text-left text-sm transition ${open === e.id ? 'bg-blue-50 ring-1 ring-inset ring-navy-700/20' : 'hover:bg-slate-50'}`}>
                    <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-full bg-navy-900 text-emerald-400"><Mail className="size-4" /></span>
                    <span className="min-w-0 flex-1">
                      <span className="flex items-center justify-between gap-2"><span className="font-semibold text-navy-900">{e.trade_ref}</span><Badge value={e.status} /></span>
                      <span className="block truncate">{e.subject}</span>
                      <span className="block truncate text-xs text-slate-400">{e.to_address || 'No recipient'} · {when(e.updated_at)}</span>
                    </span>
                  </button>
                </li>
              ))}</ul>
              <Pager page={page} size={15} total={q.data?.total ?? 0} onPage={setPage} />
            </Card>
            {selected ? (
              <Card title={`Draft for ${selected.trade_ref}`} actions={<Link className="link text-sm" to={`/exceptions/${selected.case_id}`}>Open exception</Link>}><EmailEditor key={selected.id + selected.updated_at} email={selected} /></Card>
            ) : <Card><State empty="Select a draft to read or edit it."><span /></State></Card>}
          </div>
        )}
      </State>
    </>
  )
}

type Approval = { id: string; case_id: string; trade_ref: string; priority: string; kind: string; reason: string; status: string; payload: { trade_id?: string; changes?: Record<string, string> }; requested_by: string; requested_by_name: string; requested_at: string; decided_by_name: string | null; decision_comment: string | null }
export function Approvals() {
  const { can, user } = useAuth()
  const [status, setStatus] = useState('PENDING')
  const [page, setPage] = useState(1)
  const [deciding, setDeciding] = useState<{ id: string; approve: boolean } | null>(null)
  const q = useQuery({ queryKey: ['approvals', status, page], queryFn: () => get<Page<Approval>>('/approvals', { status: status || undefined, page, page_size: 20 }) })
  const decide = useAction((v: { id: string; approve: boolean; comment: string }) => api.post(`/approvals/${v.id}/${v.approve ? 'approve' : 'reject'}`, { comment: v.comment }), 'Decision recorded')
  return (
    <>
      <PageTitle title="Approvals" hint="A request can never be decided by the person who made it">
        <Tabs label="Status" value={status} onChange={(v) => { setStatus(v); setPage(1) }} options={[['PENDING', 'Pending'], ['APPROVED', 'Approved'], ['REJECTED', 'Rejected'], ['', 'All']]} />
      </PageTitle>
      <State loading={q.isLoading} error={q.error} retry={q.refetch}>
        {q.data?.total === 0 ? <Card><State empty="Nothing here."><span /></State></Card> : (
          <>
            <ul className="grid gap-4 xl:grid-cols-2">{q.data?.items.map((a) => (
              <li key={a.id} className="flex min-w-0 flex-col rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Link className="link text-lg font-semibold" to={`/exceptions/${a.case_id}`}>{a.trade_ref}</Link>
                  <Badge value={a.priority} /><span className="ml-auto"><Badge value={a.status} /></span>
                </div>
                <p className="mt-2 text-sm font-medium text-navy-900">{words(a.kind)}</p>
                {a.payload.changes && <p className="text-xs text-slate-500">{Object.entries(a.payload.changes).map(([k, v]) => `${words(k)} → ${v}`).join(', ')}</p>}
                <blockquote className="mt-2 flex-1 rounded-lg bg-slate-50 p-3 text-sm text-slate-700">{a.reason}</blockquote>
                {a.decided_by_name && <p className="mt-2 text-xs text-slate-500">{a.decided_by_name}: {a.decision_comment}</p>}
                <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                  <p className="text-xs text-slate-500">{a.requested_by_name} · {when(a.requested_at)}</p>
                  {a.status === 'PENDING' && can('approvals:decide') && (a.requested_by === user?.id
                    ? <span className="text-xs text-slate-500">Your request</span>
                    : <span className="flex gap-2"><Button variant="primary" onClick={() => setDeciding({ id: a.id, approve: true })}>Approve</Button><Button variant="danger" onClick={() => setDeciding({ id: a.id, approve: false })}>Reject</Button></span>)}
                </div>
              </li>
            ))}</ul>
            <Pager page={page} size={20} total={q.data?.total ?? 0} onPage={setPage} />
          </>
        )}
      </State>
      {deciding && <Confirm danger={!deciding.approve} title={deciding.approve ? 'Approve request' : 'Reject request'} message="Check the evidence on the exception first. Your decision is recorded permanently." reasonLabel="Comment" confirmLabel={deciding.approve ? 'Approve' : 'Reject'} onConfirm={(comment) => decide.mutate({ ...deciding, comment })} onClose={() => setDeciding(null)} />}
    </>
  )
}
