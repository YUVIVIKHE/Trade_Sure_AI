import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Gauge, IndianRupee, ListChecks } from 'lucide-react'
import { Badge, Button, Card, Confirm, Field, Modal, PageTitle, State, Stat, useAction, useNotify } from '../components/ui'
import { api, get } from '../lib/api'
import { useAuth } from '../lib/auth'
import { money, when, words } from '../lib/format'
import { FIELDS } from './Documents'
import { Comparison, exposure, type Result } from './Reconciliation'
import { usePeople, type CaseRow } from './Workflow'

export type Email = { id: string; to_address: string; subject: string; body: string; status: string; updated_at: string }
type Analysis = { id: string; model: string; created_at: string; sources: { source_id: string; title: string; section: number }[]; output: { issue_summary: string; detailed_explanation: string; verified_facts: string[]; root_cause_hypotheses: string[]; risk_implications: string; investigation_steps: string[]; recommended_action: string; broker_clarification_request: string; evidence_fields: string[]; source_ids_used: string[]; unverified_numbers: string[] } }
type PolicyCitation = { document_id: string; document_title: string; document_version: number; chunk_id: string; source_location: string; excerpt: string; effective_from: string | null; effective_to: string | null; retrieval_mode: string; relevance_score: number | null }
type AgentRun = { id: string; case_id: string; status: string; execution_mode: string; evidence_hash: string; stale: boolean; created_at: string; recommendation: { summary?: string; verified_facts?: string[]; missing_evidence?: string[]; values?: { recommendation?: string; policy_citations?: PolicyCitation[] } } | null; agents: { id: string; agent_key: string; responsibility: string; attempt: number; status: string; dependencies: string[]; tool_summaries: string[]; result: { summary: string; verified_facts: string[]; missing_evidence: string[]; warnings: string[]; values?: { policy_sources?: PolicyCitation[]; retrieval_mode?: string }; evidence: { source_id: string; source_type: string; field?: string | null }[] } | null; error: string | null }[] }
type Detail = CaseRow & {
  resolution_notes: string; ai_available: boolean
  reverification: { state?: string; result_status?: string; exposure?: string | null; exposure_currency?: string | null; blocking_conditions?: string[]; rule_version?: number; history?: { at: string; state: string; exposure?: string | null; result_status?: string }[] } | null
  amendments: { id: string; document_id: string; source_trade_id: string; reason: string; created_at: string }[]
  result: Result & { bank_trade_id: string | null; broker_trade_id: string | null; related_trade_ids: string[] }
  events: { id: string; message: string; user_name: string | null; at: string; kind: string }[]
  tickets: { id: string; number: number; status: string; priority: string }[]
  emails: Email[]; analyses: Analysis[]; investigations: AgentRun[]
  approvals: { id: string; kind: string; status: string; reason: string; requested_by_name: string; decided_by_name: string | null; decision_comment: string | null }[]
}
type Lifecycle = { result: { trade_ref: string; status: string; exposure: string | null; currency: string | null; case_status: string | null; financial_flags: string[]; reverification: { state?: string } | null }; responsible_role: string; stages: { number: number; name: string; status: string; source: string; next_action: string | null }[]; documents: { id: string; filename: string; status: string }[]; approval_state: string | null; amendment_version: number; reverification_outcome: string | null }

export function EmailEditor({ email }: { email: Email }) {
  const { can } = useAuth()
  const notify = useNotify()
  const [form, setForm] = useState({ to_address: email.to_address, subject: email.subject, body: email.body })
  const [confirming, setConfirming] = useState(false)
  const config = useQuery({ queryKey: ['settings'], queryFn: () => get<{ email_configured: boolean }>('/settings') })
  const dirty = form.to_address !== email.to_address || form.subject !== email.subject || form.body !== email.body
  const save = useAction(() => api.patch(`/email-drafts/${email.id}`, form), 'Draft saved')
  const send = useAction(() => api.post(`/email-drafts/${email.id}/send`, { confirm: true }), 'Email sent')
  const locked = email.status !== 'DRAFT' || !can('emails:write')
  const copy = () => navigator.clipboard.writeText(`Subject: ${form.subject}\n\n${form.body}`).then(() => notify('Copied')).catch(() => notify('Copy was blocked by the browser', true))
  return (
    <div className="space-y-2">
      <Field label="To"><input className="input" type="email" disabled={locked} value={form.to_address} onChange={(e) => setForm({ ...form, to_address: e.target.value })} /></Field>
      <Field label="Subject"><input className="input" disabled={locked} value={form.subject} onChange={(e) => setForm({ ...form, subject: e.target.value })} /></Field>
      <Field label="Message"><textarea className="input font-mono text-xs" rows={12} disabled={locked} value={form.body} onChange={(e) => setForm({ ...form, body: e.target.value })} /></Field>
      <div className="flex flex-wrap items-center gap-2">
        <Badge value={email.status} />
        {!locked && <Button variant="primary" disabled={!dirty} busy={save.isPending} onClick={() => save.mutate()}>Save draft</Button>}
        <Button onClick={copy}>Copy</Button>
        {email.status === 'DRAFT' && can('emails:send') && <Button disabled={dirty || !config.data?.email_configured || !form.to_address} busy={send.isPending} onClick={() => setConfirming(true)}>Send…</Button>}
        {config.data && !config.data.email_configured && <span className="text-xs text-slate-500">No mail server configured; copy the draft instead.</span>}
      </div>
      {confirming && <Confirm title="Send this email?" message={`It will be sent to ${form.to_address} outside your organisation and cannot be recalled.`} confirmLabel="Send" onConfirm={() => send.mutate()} onClose={() => setConfirming(false)} />}
    </div>
  )
}

function AnalysisView({ a }: { a: Analysis }) {
  const o = a.output
  const list = (title: string, items: string[]) => items.length > 0 && <div><h4 className="font-medium">{title}</h4><ul className="list-disc pl-5">{items.map((i) => <li key={i}>{i}</li>)}</ul></div>
  return (
    <div className="space-y-2 text-sm">
      <p className="text-xs text-slate-500">{a.model.startsWith('local-rules/') ? `Local rule-based analysis (${a.model}); no external model call` : `Structured provider analysis (${a.model})`}, {when(a.created_at)}. Check against source records before acting.</p>
      {o.unverified_numbers.length > 0 && <p role="alert" className="rounded bg-amber-50 p-2 text-amber-900">These numbers do not appear in the evidence: {o.unverified_numbers.join(', ')}</p>}
      <p className="font-medium">{o.issue_summary}</p><p>{o.detailed_explanation}</p>
      {list('Verified facts', o.verified_facts)}
      {list('Possible causes (hypotheses, not verified)', o.root_cause_hypotheses)}
      <div><h4 className="font-medium">Risk</h4><p>{o.risk_implications}</p></div>
      {list('Investigation steps', o.investigation_steps)}
      <div><h4 className="font-medium">Recommended action</h4><p>{o.recommended_action}</p></div>
      <div><h4 className="font-medium">Clarification to request</h4><p className="whitespace-pre-wrap">{o.broker_clarification_request}</p></div>
      <p className="text-xs text-slate-500">Fields used: {o.evidence_fields.map((f) => words(f)).join(', ') || 'none'}. Policy sources: {a.sources.filter((s) => o.source_ids_used.includes(s.source_id)).map((s) => `${s.title} §${s.section}`).join('; ') || 'none'}.</p>
    </div>
  )
}

function evidenceSummary(items: NonNullable<AgentRun['agents'][number]['result']>['evidence']) {
  const grouped = new Map<string, Set<string>>()
  for (const item of items) {
    const key = `${item.source_type}:${item.source_id}`
    const fields = grouped.get(key) ?? new Set<string>()
    if (item.field) fields.add(item.field)
    grouped.set(key, fields)
  }
  return [...grouped].map(([source, fields]) => fields.size ? `${source} [${[...fields].join(', ')}]` : source).join('; ') || 'none'
}

function AmendmentLinkForm({ caseId }: { caseId: string }) {
  const [documentId, setDocumentId] = useState('')
  const [tradeId, setTradeId] = useState('')
  const [reason, setReason] = useState('')
  const documents = useQuery({ queryKey: ['amendment-documents'], queryFn: () => get<{ items: { id: string; filename: string }[] }>('/documents', { status: 'EXTRACTED', doc_type: 'BROKER_CONFIRMATION', page: 1, page_size: 100 }) })
  const selected = useQuery({ queryKey: ['amendment-document', documentId], enabled: !!documentId, queryFn: () => get<{ trades: { id: string; trade_ref: string; isin: string | null; price: string | null; row_no: number }[] }>(`/documents/${documentId}`) })
  const linkAmendment = useAction(() => api.post(`/exceptions/${caseId}/amendments`, { document_id: documentId, source_trade_id: tradeId, reason }), 'Amended confirmation linked')
  return <div className="w-full rounded-lg border border-slate-200 p-3">
    <p className="mb-2 text-sm font-medium">Link an amended confirmation</p>
    <p className="mb-2 text-xs text-slate-500">Upload it in the Document Center first. The original file remains preserved.</p>
    <div className="grid gap-2 sm:grid-cols-3">
      <Field label="Processed broker document"><select className="input" value={documentId} onChange={(e) => { setDocumentId(e.target.value); setTradeId('') }}>
        <option value="">Choose document</option>{documents.data?.items.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}
      </select></Field>
      <Field label="Extracted row"><select className="input" value={tradeId} onChange={(e) => setTradeId(e.target.value)} disabled={!selected.data}>
        <option value="">Choose row</option>{selected.data?.trades.map((t) => <option key={t.id} value={t.id}>Row {t.row_no + 1}: {t.trade_ref} · {t.isin ?? 'no ISIN'} · {t.price ?? 'no price'}</option>)}
      </select></Field>
      <Field label="Correction reason"><input className="input" minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
    </div>
    <div className="mt-2 flex flex-wrap gap-2"><Link className="link self-center text-sm" to="/documents">Open Document Center</Link>
      <Button variant="primary" disabled={!documentId || !tradeId || reason.trim().length < 3} busy={linkAmendment.isPending}
        onClick={() => linkAmendment.mutate()}>Link evidence</Button></div>
  </div>
}

function ApprovalForm({ detail, onClose }: { detail: Detail; onClose: () => void }) {
  const r = detail.result
  const records = [...new Set([r.bank_trade_id, r.broker_trade_id, ...r.related_trade_ids].filter(Boolean))] as string[]
  const describe = (id: string, n: number) => id === r.bank_trade_id ? 'Bank record' : id === r.broker_trade_id ? 'Broker record' : `Record ${n + 1}`
  const [kind, setKind] = useState('ACCEPT_EXCEPTION')
  const [tradeId, setTradeId] = useState(records[0] ?? '')
  const [field, setField] = useState<string>(r.differences[0]?.field ?? 'quantity')
  const [value, setValue] = useState('')
  const [reason, setReason] = useState('')
  const [amendmentId, setAmendmentId] = useState(detail.amendments[0]?.id ?? '')
  const trade = useQuery({ queryKey: ['trade', tradeId], enabled: !!tradeId, queryFn: () => get<Record<string, string | null>>(`/trades/${tradeId}`) })
  const submit = useAction(() => api.post('/approvals', {
    case_id: detail.id, kind, reason,
    payload: kind === 'ACCEPT_EXCEPTION' ? {} : kind === 'EXCLUDE_TRADE' ? { trade_id: tradeId } : kind === 'AMEND_CONFIRMATION' ? { amendment_id: amendmentId } : { trade_id: tradeId, changes: { [field]: value } },
  }), 'Sent for approval', onClose)
  return (
    <Modal title="Request approval" onClose={onClose}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); submit.mutate() }}>
        <Field label="Request"><select className="input" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="ACCEPT_EXCEPTION">Accept unresolved discrepancy</option>
          <option value="AMEND_TRADE">Amend a trade record</option>
          <option value="AMEND_CONFIRMATION" disabled={!detail.amendments.length}>Approve linked amended confirmation</option>
          <option value="EXCLUDE_TRADE">Exclude a record (wrong or duplicate booking)</option>
        </select></Field>
        {kind === 'AMEND_CONFIRMATION' && <Field label="Amended confirmation"><select className="input" required value={amendmentId} onChange={(e) => setAmendmentId(e.target.value)}>{detail.amendments.map((a) => <option key={a.id} value={a.id}>{a.document_id} · {a.reason}</option>)}</select></Field>}
        {kind !== 'ACCEPT_EXCEPTION' && kind !== 'AMEND_CONFIRMATION' && <Field label="Record"><select className="input" value={tradeId} onChange={(e) => setTradeId(e.target.value)}>{records.map((id, n) => <option key={id} value={id}>{describe(id, n)}</option>)}</select></Field>}
        {kind === 'AMEND_TRADE' && (
          <div className="grid grid-cols-2 gap-3">
            <Field label="Field"><select className="input" value={field} onChange={(e) => setField(e.target.value)}>{FIELDS.map((f) => <option key={f} value={f}>{words(f)}</option>)}</select></Field>
            <Field label={`New value (now ${trade.data?.[field] ?? '—'})`}><input className="input" required value={value} onChange={(e) => setValue(e.target.value)} /></Field>
          </div>
        )}
        <Field label="Reason and evidence"><textarea className="input" rows={3} required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={submit.isPending}>Send for approval</Button></div>
      </form>
    </Modal>
  )
}

export default function ExceptionDetail() {
  const { id } = useParams()
  const { can } = useAuth()
  const people = usePeople()
  const q = useQuery({ queryKey: ['exception', id], queryFn: () => get<Detail>(`/exceptions/${id}`) })
  const lifecycle = useQuery({ queryKey: ['lifecycle', q.data?.result.id], enabled: !!q.data?.result.id, queryFn: () => get<Lifecycle>(`/workflow/results/${q.data!.result.id}/lifecycle`) })
  const settle = useQuery({ queryKey: ['settlement-result', q.data?.result.id], enabled: !!q.data?.result.id, queryFn: () => get<{ latest: { readiness_status: string; actual_settlement_status: string; blocking_reasons: string[]; summary: string } }>(`/settlement/results/${q.data!.result.id}`) })
  const riskInfo = useQuery({ queryKey: ['risk-result', q.data?.result.id], enabled: !!q.data?.result.id, queryFn: () => get<{ latest: { score: number; band: string; settlement_blocked: boolean; factors: { code: string; label: string; points: number; max_points: number }[] } }>(`/risk/results/${q.data!.result.id}`) })
  const aiStatus = useQuery({ queryKey: ['ai-provider-status'], queryFn: () => get<{ provider: string; agent_mode: string; live_agents_enabled: boolean; model: string | null }>('/ai/provider-status') })
  const [note, setNote] = useState('')
  const [requesting, setRequesting] = useState(false)
  const [resolving, setResolving] = useState(false)
  const assign = useAction((assignee_id: string) => api.post(`/exceptions/${id}/assign`, { assignee_id }), 'Assigned')
  const update = useAction((body: object) => api.patch(`/exceptions/${id}`, body), 'Updated')
  const resolve = useAction((notes: string) => api.post(`/exceptions/${id}/resolve`, { notes }), 'Resolved')
  const reverify = useAction(() => api.post(`/exceptions/${id}/reverify`), 'Reverification completed')
  const investigate = useAction(() => api.post('/ai/investigate', { case_id: id }), 'Investigation completed')
  const retryInvestigation = useAction((runId: string) => api.post(`/ai/investigations/${runId}/retry`), 'Investigation retry finished')
  const cancelInvestigation = useAction((runId: string) => api.post(`/ai/investigations/${runId}/cancel`), 'Cancellation requested')
  const ticket = useAction(() => api.post('/tickets', { case_id: id }), 'Ticket created')
  const email = useAction((use_ai: boolean) => api.post('/ai/generate-email', { case_id: id, use_ai }), 'Draft created')
  const d = q.data
  if (!d) return <State loading={q.isLoading} error={q.error} retry={q.refetch}>{null}</State>
  const r = d.result
  const open = !['RESOLVED', 'CLOSED', 'PENDING_APPROVAL', 'REVERIFICATION_PENDING', 'ACCEPTED_UNRESOLVED', 'EXCLUDED'].includes(d.status)
  const needsApproval = d.priority === 'HIGH' || d.priority === 'MEDIUM'

  return (
    <>
      <PageTitle title={`${r.trade_ref} · ${r.stock ?? ''}`} hint={r.counterparty ?? undefined}>
        <Badge value={r.status} /><Badge value={r.priority} /><Badge value={d.status} />
        <Link className="text-sm link" to={`/reconciliation?batch=${d.batch_id}`}>View run</Link>
        <Link className="text-sm link" to={`/passports/${r.id}`}>Trade Passport</Link>
      </PageTitle>
      <div className="mb-4 grid gap-4 md:grid-cols-4">
        <Stat label="Financial impact" value={exposure(r)} icon={IndianRupee} tone="bg-amber-50 text-amber-700" />
        <Stat label="Explainable risk" value={riskInfo.data ? `${riskInfo.data.latest.score} (${riskInfo.data.latest.band})` : r.risk_score} note={riskInfo.data ? 'Weighted Phase 16 priority score' : 'Base deterministic score'} icon={Gauge} tone="bg-red-50 text-red-700" />
        <Stat label="Settlement readiness" value={settle.data ? words(settle.data.latest.readiness_status) : 'Checking…'} note={settle.data ? `Actual: ${words(settle.data.latest.actual_settlement_status)}` : undefined} icon={ListChecks} tone={settle.data?.latest.readiness_status === 'BLOCKED' ? 'bg-red-50 text-red-700' : 'bg-emerald-50 text-emerald-700'} />
        <Stat label="Rules triggered" value={r.triggered_rules.length} note={r.triggered_rules.map((t) => words(t)).join(', ')} icon={ListChecks} tone="bg-blue-50 text-blue-700" />
      </div>
      <Card title="Connected trade lifecycle" className="mb-4" actions={<span className="text-xs text-slate-500">Responsible workspace: {words(lifecycle.data?.responsible_role ?? 'loading')}</span>}>
        <State loading={lifecycle.isLoading} error={lifecycle.error} retry={lifecycle.refetch}>
          {lifecycle.data && <><div className="mb-3 flex flex-wrap items-center gap-2 text-xs"><Badge value={lifecycle.data.result.case_status ?? lifecycle.data.result.status} /><span>Discrepancy: {money(lifecycle.data.result.exposure, lifecycle.data.result.currency ?? undefined)}</span><span>Approval: {words(lifecycle.data.approval_state ?? 'not required')}</span><span>Amendment version: {lifecycle.data.amendment_version}</span>{lifecycle.data.reverification_outcome && <span>Reverification: {words(lifecycle.data.reverification_outcome)}</span>}</div><ol className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{lifecycle.data.stages.map((stage) => <li key={stage.number} className={`rounded-lg border p-3 ${stage.status === 'BLOCKED' ? 'border-red-200 bg-red-50/60' : stage.status === 'WAITING' || stage.status === 'WAITING_INPUT' ? 'border-amber-200 bg-amber-50/60' : 'border-slate-200 bg-white'}`}><div className="flex items-start justify-between gap-2"><span className="text-xs font-semibold text-slate-500">{String(stage.number).padStart(2, '0')}</span><Badge value={stage.status} /></div><p className="mt-1 text-sm font-medium text-navy-900">{stage.name}</p><p className="mt-1 text-[11px] text-slate-500">Observed from {stage.source}</p>{stage.next_action && <p className="mt-2 text-xs font-medium text-amber-800">Next action: {stage.next_action}</p>}</li>)}</ol><div className="mt-3 flex flex-wrap gap-3">{lifecycle.data.documents.map((doc) => <Link key={doc.id} className="link text-xs" to={`/documents/${doc.id}`}>Evidence: {doc.filename} ({words(doc.status)})</Link>)}<Link className="link text-xs" to={`/reconciliation?batch=${d.batch_id}`}>Open reconciliation result</Link></div></>}
        </State>
      </Card>
      <div className="grid gap-4 xl:grid-cols-3">
        <div className="min-w-0 space-y-4 xl:col-span-2">
          <Card title="Discrepancy">
            <p className="text-sm">{r.explanation}</p>
            <p className="mt-3 rounded-lg bg-blue-50 p-3 text-sm text-navy-900"><span className="font-semibold">Suggested action:</span> {r.suggested_action}</p>
            {r.differences.length > 0 && <ul className="mt-3 grid gap-3 text-sm sm:grid-cols-2">{r.differences.map((x) => (
              <li key={x.field} className="rounded-xl border border-red-200 bg-red-50/50 p-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-red-700">{words(x.field)}</p>
                <dl className="mt-2 grid grid-cols-2 gap-2">
                  <div><dt className="text-xs text-slate-500">Bank</dt><dd className="num font-semibold">{['price', 'quantity'].includes(x.field) ? money(x.bank_value) : x.bank_value}</dd></div>
                  <div><dt className="text-xs text-slate-500">Broker</dt><dd className="num font-semibold">{['price', 'quantity'].includes(x.field) ? money(x.broker_value) : x.broker_value}</dd></div>
                </dl>
              </li>
            ))}</ul>}
          </Card>
          <Card title="Source records side by side"><Comparison result={r} />
            <p className="mt-2 flex gap-4 text-sm">{[r.bank_snapshot, r.broker_snapshot].map((s, i) => s && <Link key={i} className="link" to={`/documents/${s.document_id}`}>Open {i === 0 ? 'bank' : 'broker'} source (page {s.page}, row {Number(s.row) + 1})</Link>)}</p>
          </Card>
          <Card title="Seven-agent investigation" actions={can('ai:use') && <Button variant="primary" busy={investigate.isPending} onClick={() => investigate.mutate()}>{d.investigations.length ? 'Run latest evidence' : 'Start investigation'}</Button>}>
            <p className="mb-3 text-xs text-slate-500">
              {aiStatus.data?.live_agents_enabled
                ? `Configured mode: LIVE (${aiStatus.data.provider.toUpperCase()}${aiStatus.data.model ? ` · ${aiStatus.data.model}` : ''}). `
                : 'Configured mode: LOCAL_RULES (no external model call). '}
              Read-only advisory findings require human review.
            </p>
            {d.investigations.map((run) => <section key={run.id} className="mb-4 rounded-xl border border-slate-200 p-3">
              <div className="flex flex-wrap items-center gap-2"><Badge value={run.status} /><Badge value={run.execution_mode} /><span className="text-xs text-slate-500">Evidence {run.evidence_hash.slice(0, 12)} · {when(run.created_at)}</span></div>
              {run.stale && <p role="alert" className="mt-2 rounded bg-amber-50 p-2 text-sm text-amber-900">Evidence changed after this run. Do not use this recommendation for current approval.</p>}
              {run.recommendation && <div className="mt-3 rounded-lg bg-blue-50 p-3 text-sm"><p className="font-semibold">Advisory recommendation</p><p>{run.recommendation.values?.recommendation ?? run.recommendation.summary}</p>{run.recommendation.missing_evidence?.length ? <p className="mt-2 text-amber-900">Missing: {run.recommendation.missing_evidence.join(' ')}</p> : null}{run.recommendation.values?.policy_citations?.map((citation) => <details key={citation.chunk_id} className="mt-2 rounded border border-blue-200 bg-white p-2"><summary className="cursor-pointer font-medium">Supported by {citation.document_title} v{citation.document_version} · {citation.source_location}</summary><p className="mt-2 whitespace-pre-wrap text-slate-700">{citation.excerpt}</p><p className="mt-1 break-all text-[10px] text-slate-500">Document {citation.document_id} · chunk {citation.chunk_id} · {citation.retrieval_mode} · effective {citation.effective_from ?? 'not specified'}–{citation.effective_to ?? 'open'}</p></details>)}</div>}
              <ol className="mt-3 grid gap-2 sm:grid-cols-2">{run.agents.filter((a) => a.attempt === 1).map((agent) => <li key={agent.id} className="rounded-lg border border-slate-200 p-2 text-xs"><div className="flex justify-between gap-2"><span className="font-semibold">{words(agent.agent_key)}</span><Badge value={agent.status} /></div><p className="mt-1 text-slate-500">{agent.responsibility}</p>{agent.result && <><p className="mt-1">{agent.result.summary}</p>{agent.result.verified_facts.length > 0 && <p className="mt-1 text-slate-600">{agent.result.verified_facts.join(' ')}</p>}{agent.result.missing_evidence.length > 0 && <p className="mt-1 text-amber-800">Missing: {agent.result.missing_evidence.join(' ')}</p>}{agent.result.warnings.length > 0 && <p className="mt-1 text-red-700">{agent.result.warnings.join(' ')}</p>}{agent.result.values?.policy_sources?.map((citation) => <details key={citation.chunk_id} className="mt-2 rounded border border-slate-200 p-2"><summary className="cursor-pointer font-medium">{citation.document_title} v{citation.document_version} · {citation.source_location}</summary><p className="mt-2 whitespace-pre-wrap">{citation.excerpt}</p><p className="mt-1 break-all text-[10px] text-slate-500">chunk {citation.chunk_id} · {citation.retrieval_mode}</p></details>)}<p className="mt-1 break-words text-slate-500">Evidence: {evidenceSummary(agent.result.evidence)} · Tools: {agent.tool_summaries.join(', ') || 'none'}</p></>}{agent.error && <p className="mt-1 text-red-700">Failed: {agent.error}</p>}</li>)}</ol>
              {run.status === 'FAILED' && can('ai:use') && <Button className="mt-3" busy={retryInvestigation.isPending} onClick={() => retryInvestigation.mutate(run.id)}>Retry failed run</Button>}
              {['QUEUED', 'RUNNING', 'RETRY_PENDING'].includes(run.status) && can('ai:use') && <Button className="mt-3" busy={cancelInvestigation.isPending} onClick={() => cancelInvestigation.mutate(run.id)}>Cancel run</Button>}
            </section>)}
            {!d.investigations.length && <p className="text-sm text-slate-500">No investigation has been run for this case.</p>}
            {d.analyses[0] && <AnalysisView a={d.analyses[0]} />}
          </Card>
          <Card title="Email to broker" actions={can('emails:write') && <>
            <Button busy={email.isPending} onClick={() => email.mutate(false)}>New draft</Button>
            {d.analyses.length > 0 && <Button onClick={() => email.mutate(true)}>Draft from AI text</Button>}
          </>}>
            {d.emails[0] ? <EmailEditor key={d.emails[0].id + d.emails[0].updated_at} email={d.emails[0]} /> : <p className="text-sm text-slate-500">No draft yet.</p>}
          </Card>
        </div>
        <div className="space-y-4">
          <Card title="Review and resolution">
            <p className="mb-3 text-sm"><span className="font-medium">Current workflow:</span> {words(d.status)}</p>
            {d.status === 'REVERIFICATION_PENDING' && <p role="status" className="mb-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Corrective action approved. A fresh deterministic verification is required before resolution.</p>}
            {d.reverification && <div className="mb-3 rounded-lg border border-slate-200 p-3 text-sm">
              <p className="font-medium">Latest reverification: {words(d.reverification.state ?? '')}</p>
              <p>Result: {words(d.reverification.result_status ?? '')} · Remaining exposure: {money(d.reverification.exposure)} {d.reverification.exposure_currency ?? ''}</p>
              {d.reverification.blocking_conditions?.length ? <ul className="mt-2 list-disc pl-5 text-red-800">{d.reverification.blocking_conditions.map((b) => <li key={b}>{b}</li>)}</ul> : null}
            </div>}
            {(d.status === 'REVERIFICATION_PENDING' || d.status === 'REVERIFICATION_FAILED') && can('recon:run') && <Button variant="primary" busy={reverify.isPending} onClick={() => reverify.mutate()}>Run deterministic reverification</Button>}
            <Field label="Assigned staff">
              <select className="input" disabled={!open || !can('exceptions:assign')} value={d.assignee_id ?? ''} onChange={(e) => e.target.value && assign.mutate(e.target.value)}>
                <option value="">Unassigned</option>{people.data?.map((p) => <option key={p.id} value={p.id}>{p.full_name}</option>)}
              </select>
            </Field>
            {can('exceptions:write') && open && (
              <div className="mt-3 flex flex-wrap gap-2">
                <Button onClick={() => update.mutate({ status: 'IN_PROGRESS' })}>Start work</Button>
                <Button onClick={() => update.mutate({ status: 'PENDING_BROKER' })}>Waiting for broker</Button>
              </div>
            )}
            <div className="mt-2 flex flex-wrap gap-2">
              {can('documents:write') && open && <AmendmentLinkForm caseId={d.id} />}
              {can('approvals:request') && open && <Button variant="primary" onClick={() => setRequesting(true)}>Request approval</Button>}
              {can('exceptions:write') && open && !needsApproval && <Button onClick={() => setResolving(true)}>Resolve</Button>}
              {can('exceptions:write') && d.status === 'RESOLVED' && <Button onClick={() => update.mutate({ status: 'CLOSED' })}>Close</Button>}
            </div>
            {needsApproval && open && <p className="mt-2 text-xs text-slate-500">This priority needs a second person to approve resolution.</p>}
            {d.status === 'PENDING_APPROVAL' && <p className="mt-2 text-sm text-amber-800">Waiting for an approver.</p>}
            {d.status === 'ACCEPTED_UNRESOLVED' && <p className="mt-2 text-sm text-amber-800">Accepted with unresolved discrepancy. This is not a reconciled trade.</p>}
            {d.amendments.map((a) => <p key={a.id} className="mt-2 text-xs text-slate-600">Amended document {a.document_id}, row linked for review: {a.reason}</p>)}
            {d.resolution_notes && <p className="mt-2 whitespace-pre-wrap text-sm"><span className="font-medium">Resolution:</span> {d.resolution_notes}</p>}
            {d.approvals.map((a) => <p key={a.id} className="mt-2 text-xs text-slate-600"><Badge value={a.status} /> {words(a.kind)} by {a.requested_by_name}: {a.reason}{a.decided_by_name && ` — ${a.decided_by_name}: ${a.decision_comment}`}</p>)}
          </Card>
          <Card title="Ticket" actions={can('tickets:write') && !d.tickets.some((t) => t.status !== 'CLOSED') && <Button busy={ticket.isPending} onClick={() => ticket.mutate()}>Create ticket</Button>}>
            {d.tickets.length ? d.tickets.map((t) => <p key={t.id} className="flex items-center gap-2 text-sm"><Link className="link" to={`/tickets/${t.id}`}>TKT-{String(t.number).padStart(5, '0')}</Link><Badge value={t.status} /></p>) : <p className="text-sm text-slate-500">No ticket.</p>}
          </Card>
          <Card title="Activity timeline">
            {can('exceptions:write') && d.status !== 'CLOSED' && d.status !== 'PENDING_APPROVAL' && (
              <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); update.mutate({ note }); setNote('') }}>
                <input aria-label="Investigation note" placeholder="Add an investigation note" className="input" required value={note} onChange={(e) => setNote(e.target.value)} />
                <Button type="submit">Add</Button>
              </form>
            )}
            <ol className="ml-1 space-y-4 border-l-2 border-slate-200 text-sm">{d.events.map((e) => <li key={e.id} className="relative pl-5"><span aria-hidden className="absolute -left-[7px] top-1 size-3 rounded-full bg-emerald-500 ring-4 ring-white" /><span className="block text-xs text-slate-400">{when(e.at)} · {e.user_name ?? 'System'}</span>{e.message}</li>)}</ol>
          </Card>
        </div>
      </div>
      {requesting && <ApprovalForm detail={d} onClose={() => setRequesting(false)} />}
      {resolving && <Confirm title="Resolve exception" message="Record how this was resolved." reasonLabel="Resolution notes" confirmLabel="Resolve" onConfirm={(n) => resolve.mutate(n)} onClose={() => setResolving(false)} />}
    </>
  )
}
