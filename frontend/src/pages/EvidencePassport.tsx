import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { FileText } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'
import { Badge, Button, Card, PageTitle, SearchInput, State, Stat, Tabs, useAction } from '../components/ui'
import { api, download, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { when, words } from '../lib/format'

type PassportRow = { passport_id: string; result_id: string; case_id: string | null; trade_id: string;
  security: string | null; isin: string | null; currency: string | null; reconciliation_status: string;
  workflow_status: string | null; final_outcome: string; exposure: string | null; snapshot_count: number; created_at: string }
type Passport = {
  schema_version: string; passport_id: string; projection_kind: string; generated_at: string
  identity: { result_id: string; case_id: string | null; batch_id: string; trade_id: string; security: string | null; isin: string | null; direction: string | null; currency: string | null; broker: string | null; trade_date: string | null; settlement_date: string | null; missing_fields: string[] }
  summary: { reconciliation_status: string; workflow_status: string | null; workflow_stage: string; final_outcome: string; settlement_ready: boolean; responsible_operator: { id: string; name: string; permanent_role: string } | null; last_modified_at: string; document_references: number; investigation_runs: number; approval_decisions: number }
  documents: { id: string; title: string; filename: string; document_version: number | null; version_label: string; source_identifier: string; document_type: string | null; extraction_status: string; original_file_sha256: string; integrity: { status: string }; page_count: number | null; processing_method: string | null; processing_jobs: { id: string; stage: string; status: string; message: string | null; at: string }[]; source_rows: { trade_id: string; direction: string | null; page: number; row: number; validation_status: string; confidence: Record<string, number> }[]; preview_url: string; download_url: string }[]
  extraction_field_evidence: { trade_id: string; document_id: string; field: string; original_extracted_value: unknown; reviewed_value: unknown; current_value: unknown; confidence: number | null; source_location: { page: number; row: number; granularity: string }; corrections: { id: string; old_value: string | null; new_value: string | null; reason: string; source: string; actor: { id: string; name: string } | null; at: string }[] }[]
  trade_comparison: { fields: { field: string; internal_value: unknown; broker_value: unknown; match_status: string; rule_reference: { rule_version: number; engine_version: string; triggered_rules: string[] }; evidence_references: { trade_id?: string | null; document_id?: string | null }[] }[]; matching_rules: Record<string, unknown>; rule_version: number; engine_version: string; ambiguous_trade_ids: string[]; selected_trade_ids: string[]; rejected_candidate_trade_ids: string[] }
  financial_evidence: { currency: string | null; internal: Record<string, string | null>; broker: Record<string, string | null>; initial_discrepancy: string | null; remaining_discrepancy: string | null; reverification_discrepancy: string | null; financial_flags: string[]; currency_comparable: boolean; calculation_source: string; settlement_ready: boolean }
  settlement_validation: {
    status: string; readiness_status?: string; actual_settlement_status?: string
    ssi_id?: string | null; ssi_version?: number | null; calendar_id?: string | null; calendar_version?: number | null
    blocking_reasons?: string[]; checks?: { code: string; status: string; detail?: string; label?: string }[]
    summary?: string; history_count?: number; source?: string | null; available_fields: Record<string, unknown>
    no_real_settlement_note?: string
  }
  risk_assessment?: {
    score: number; band: string; config_version?: number; settlement_blocked?: boolean
    failed_reverifications?: number; case_age_hours?: number; deadline_date?: string | null
    factors?: { code: string; label: string; points: number; max_points: number; explanation: string }[]
    history_count?: number; explainable_note?: string
  }
  broker_communications?: {
    id: string; direction: string; channel: string; status: string; message_id: string | null
    from_address: string | null; to_address: string | null; subject: string
    correlation_status: string; attachment_count: number; sent_at: string | null; received_at: string | null
  }[]
  historical_evidence?: {
    supporting_evidence_only: boolean; automatic_proof: boolean; notice: string
    items: { case_id: string; result_id: string; trade_ref: string; status: string; counterparty: string | null; similarity_score: number; match_reasons: string[]; resolution_notes: string; supporting_evidence_only: boolean }[]
  }
  exception: { id: string; status: string; assigned_to: { id: string; name: string; permanent_role: string } | null; resolution_notes: string; updated_at: string } | null
  investigations: { id: string; status: string; execution_mode: string; evidence_hash: string; stale: boolean; created_at: string; completed_at: string | null; recommendation: Record<string, unknown> | null; agents: { id: string; agent_key: string; responsibility: string; attempt: number; status: string; execution_mode: string; tool_summaries: string[]; result: { summary: string; verified_facts: string[]; hypotheses: string[]; missing_evidence: string[]; warnings: string[]; values?: Record<string, unknown>; evidence: { source_id: string; source_type: string; field?: string | null }[] } | null }[] }[]
  knowledge_citations: { document_id: string; document_title: string; document_version: number; chunk_id: string; source_location: string; excerpt: string; effective_from: string | null; effective_to: string | null; retrieval_mode: string; relevance_score: number | null; investigation_id: string; current_version: boolean; historical_only: boolean; fictional_source: boolean; source_integrity: { status: string }; source_url: string | null }[]
  approvals: { id: string; kind: string; status: string; reason: string; requested_by: { id: string; name: string; permanent_role: string } | null; decided_by: { id: string; name: string; permanent_role: string } | null; requesting_workspace_at_decision: string | null; deciding_workspace_at_decision: string | null; workspace_history_note: string; requested_at: string; decided_at: string | null; decision_comment: string | null; reviewed_evidence: Record<string, unknown>; stale: boolean; evidence_superseded_after_decision: boolean; evidence_current: boolean; stale_reason: string | null }[]
  amendments: { id: string; status: string; document_id: string; document_filename: string | null; document_sha256: string | null; source_location: { page: number; row: number; granularity: string } | null; reason: string; created_at: string; changes: { field: string; previous: unknown; new: unknown }[]; source_values_at_link: Record<string, unknown>; current_target_values: Record<string, unknown> | null }[]
  reverification: { state?: string; history?: { state: string; at: string; exposure: string | null; blocking_conditions: string[]; result_status: string }[] } | null
  final_reconciliation: { outcome: string; original_result_status: string; latest_reverification: string | null; history: unknown[] }
  timeline: { id: string; type: string; stage: string; status: string; message: string; actor: { id: string; name: string; permanent_role: string } | null; at: string; source: string }[]
  audit_references: { id: number; action: string; entity: string; entity_id: string | null; actor: { id: string; name: string; permanent_role: string } | null; at: string }[]
  evidence_integrity: { status: string; checks: { source_type: string; source_id?: string; document_id?: string; status: string; sha256?: string; expected_sha256?: string | null; actual_sha256?: string | null }[]; manifest_sha256: string; not_tamper_proof: boolean; scope_note: string }
}
type Snapshot = { id: string; version: number; schema_version: string; outcome: string; manifest_sha256: string; created_at: string; created_by: string | null; integrity_verification: { status: string; expected_sha256: string; actual_sha256: string; not_tamper_proof: boolean } }
const sections = [['overview', 'Overview'], ['documents', 'Documents and extraction'], ['comparison', 'Trade comparison'], ['risk', 'Risk & settlement'], ['comms', 'Broker comms'], ['history', 'Historical context'], ['investigation', 'Investigation'], ['citations', 'Knowledge citations'], ['approvals', 'Approvals'], ['amendments', 'Amendments'], ['audit', 'Audit and integrity']] as [string, string][]
const value = (item: unknown) => item === null || item === undefined || item === '' ? 'Not recorded' : typeof item === 'object' ? JSON.stringify(item) : String(item)
const jsonBlock = (item: unknown) => JSON.stringify(item ?? {}, null, 2)

export default function EvidencePassport() {
  const { resultId } = useParams()
  const { can } = useAuth()
  const [search, setSearch] = useState('')
  const [section, setSection] = useState('overview')
  const [snapshotId, setSnapshotId] = useState('')
  const list = useQuery({ queryKey: ['passports', search], enabled: !resultId,
    queryFn: () => get<Page<PassportRow>>('/passports', { search, page: 1, page_size: 50 }) })
  const passportQuery = useQuery({ queryKey: ['passport', resultId], enabled: !!resultId,
    queryFn: () => get<Passport>(`/passports/${resultId}`) })
  const snapshots = useQuery({ queryKey: ['passport-snapshots', resultId], enabled: !!resultId,
    queryFn: () => get<{ items: Snapshot[]; total: number }>(`/passports/${resultId}/snapshots`) })
  const selectedSnapshot = useQuery({ queryKey: ['passport-snapshot', resultId, snapshotId], enabled: !!resultId && !!snapshotId,
    queryFn: () => get<Snapshot>(`/passports/${resultId}/snapshots/${snapshotId}`) })
  const finalize = useAction(() => api.post(`/passports/${resultId}/snapshots`), 'Historical passport snapshot preserved')
  const verify = useAction(() => api.post(`/passports/${resultId}/integrity-check`), 'Integrity check completed')
  const rows = list.data?.items ?? []
  const p = passportQuery.data

  if (!resultId) return <>
    <PageTitle title="Trade Evidence Passports" hint="A versioned view of existing reconciliation and workflow evidence." />
    <Card title="Find a trade passport" className="mb-4"><SearchInput label="Search passport trade IDs" value={search} onChange={setSearch} placeholder="Trade ID" /></Card>
    <State loading={list.isLoading} error={list.error} empty={rows.length === 0 && 'No reconciliation results match this search.'} retry={list.refetch}>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">{rows.map((row) => <Link key={row.result_id} to={`/passports/${row.result_id}`} className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-emerald-500 hover:shadow-md">
        <div className="flex flex-wrap items-start justify-between gap-2"><div><p className="font-semibold text-navy-900">{row.trade_id} · {row.security ?? 'Security not recorded'}</p><p className="mt-1 text-xs text-slate-500">{row.passport_id} · {row.isin ?? 'ISIN not recorded'}</p></div><Badge value={row.final_outcome} /></div>
        <div className="mt-3 flex flex-wrap gap-2"><Badge value={row.reconciliation_status} />{row.workflow_status && <Badge value={row.workflow_status} />}<span className="text-xs text-slate-500">Exposure: {value(row.exposure)} {row.currency ?? ''}</span></div>
        <p className="mt-2 text-xs text-slate-500">{row.snapshot_count} finalized snapshot(s) · {when(row.created_at)}</p>
      </Link>)}</div>
    </State>
  </>

  if (!p) return <State loading={passportQuery.isLoading} error={passportQuery.error} retry={passportQuery.refetch}>{null}</State>
  const summary = p.summary
  const finalized = ['RECONCILED', 'RESOLVED', 'CLOSED', 'EXCLUDED', 'ACCEPTED_UNRESOLVED'].includes(summary.final_outcome)
  const sectionBody = () => {
    if (section === 'overview') return <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Current reconciliation" value={words(summary.reconciliation_status)} note={summary.workflow_status ? words(summary.workflow_status) : 'No exception case'} icon={FileText} tone="bg-blue-50 text-blue-700" />
        <Stat label="Final recorded outcome" value={words(summary.final_outcome)} note={summary.settlement_ready ? 'Mandatory reverification passed' : 'Outcome does not by itself assert settlement readiness'} icon={FileText} tone="bg-emerald-50 text-emerald-700" />
        <Stat label="Initial discrepancy" value={`${value(p.financial_evidence.initial_discrepancy)} ${p.identity.currency ?? ''}`} note={p.financial_evidence.remaining_discrepancy !== null ? `Remaining: ${value(p.financial_evidence.remaining_discrepancy)} ${p.identity.currency ?? ''}` : 'No later reverification amount recorded'} icon={FileText} tone="bg-amber-50 text-amber-700" />
        <Stat label="Evidence integrity" value={words(p.evidence_integrity.status)} note={`${p.evidence_integrity.checks.length} evidence checks`} icon={FileText} tone="bg-slate-100 text-slate-700" />
      </div>
      <Card title="Trade identity"><dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-2 xl:grid-cols-4">{Object.entries({ 'Passport ID': p.passport_id, 'Trade ID': p.identity.trade_id, 'Security': p.identity.security, ISIN: p.identity.isin, Direction: p.identity.direction, Currency: p.identity.currency, Broker: p.identity.broker, 'Trade date': p.identity.trade_date, 'Settlement date': p.identity.settlement_date, 'Current stage': summary.workflow_stage, 'Responsible operator': summary.responsible_operator?.name, 'Last modified': when(summary.last_modified_at), 'Document references': summary.document_references, 'Investigation runs': summary.investigation_runs, 'Approval decisions': summary.approval_decisions }).map(([key, item]) => <div key={key}><dt className="text-xs text-slate-500">{key}</dt><dd className="mt-0.5 break-words font-medium text-slate-800">{value(item)}</dd></div>)}</dl>{p.identity.missing_fields.length > 0 && <p className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Not present in source records: {p.identity.missing_fields.join(', ')}.</p>}</Card>
      <Card title="Reconciliation timeline"><ol className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">{p.timeline.slice(-12).map((event) => <li key={`${event.source}:${event.id}`} className="rounded-lg border border-slate-200 p-3"><div className="flex items-start justify-between gap-2"><span className="text-xs text-slate-500">{words(event.stage)}</span><Badge value={event.status} /></div><p className="mt-1 text-sm font-medium">{event.message}</p><p className="mt-1 text-xs text-slate-500">{event.actor?.name ?? 'System'} · {when(event.at)}</p></li>)}</ol>{p.timeline.length === 0 && <p className="text-sm text-slate-500">No lifecycle events are recorded.</p>}</Card>
    </div>
    if (section === 'documents') return <div className="space-y-4">
      <Card title="Original documents and extraction"><ul className="grid gap-3 lg:grid-cols-2">{p.documents.map((doc) => <li key={doc.id} className="rounded-xl border border-slate-200 p-4"><div className="flex flex-wrap items-start justify-between gap-2"><div><Link className="font-semibold link" to={doc.preview_url}>{doc.title}</Link><p className="mt-1 text-xs text-slate-500">{doc.source_identifier} · {doc.version_label}</p></div><Badge value={doc.extraction_status} /></div><dl className="mt-3 grid gap-2 text-xs sm:grid-cols-2"><div><dt className="text-slate-500">Type</dt><dd>{value(doc.document_type)}</dd></div><div><dt className="text-slate-500">Page count</dt><dd>{value(doc.page_count)}</dd></div><div><dt className="text-slate-500">Extraction method</dt><dd>{value(doc.processing_method)}</dd></div><div><dt className="text-slate-500">Hash verification</dt><dd><Badge value={doc.integrity.status} /></dd></div></dl><p className="mt-2 break-all font-mono text-[11px] text-slate-500">SHA-256: {doc.original_file_sha256}</p><div className="mt-2 flex flex-wrap gap-2"><Link className="link text-xs" to={doc.preview_url}>Open document</Link><button className="link text-xs" onClick={() => void download(doc.download_url)}>Download original</button></div>{doc.source_rows.map((row) => <p key={row.trade_id} className="mt-2 text-xs text-slate-600">{words(row.direction ?? 'unknown')} · page {row.page}, row {row.row} · {words(row.validation_status)} · confidence only where supplied by extractor</p>)}<ul className="mt-2 space-y-1 text-xs text-slate-500">{doc.processing_jobs.map((job) => <li key={job.id}>{words(job.stage)}: {words(job.status)} · {job.message ?? ''}</li>)}</ul></li>)}</ul>{p.documents.length === 0 && <p className="text-sm text-slate-500">No linked original documents are recorded.</p>}</Card>
      <Card title="Extracted, reviewed and corrected fields"><div className="overflow-x-auto"><table className="w-full min-w-[800px] text-left text-xs"><thead><tr className="border-b"><th className="p-2">Field</th><th className="p-2">Source</th><th className="p-2">Original extracted value</th><th className="p-2">Current reviewed value</th><th className="p-2">Confidence</th><th className="p-2">Correction history</th></tr></thead><tbody>{p.extraction_field_evidence.map((field, i) => <tr key={`${field.trade_id}:${field.field}:${i}`} className="border-b align-top"><td className="p-2 font-medium">{words(field.field)}</td><td className="p-2">Page {field.source_location.page}, row {field.source_location.row}</td><td className="p-2">{value(field.original_extracted_value)}</td><td className="p-2">{value(field.current_value)}</td><td className="p-2">{value(field.confidence)}</td><td className="p-2">{field.corrections.map((c) => <p key={c.id}>{value(c.old_value)} → {value(c.new_value)} · {c.reason} · {c.actor?.name ?? 'actor unavailable'} · {when(c.at)}</p>)}</td></tr>)}</tbody></table></div>{p.extraction_field_evidence.length === 0 && <p className="text-sm text-slate-500">No extracted trade field records are linked.</p>}</Card>
    </div>
    if (section === 'comparison') return <div className="space-y-4">
      <Card title="Saved reconciliation comparison"><p className="mb-3 text-xs text-slate-500">Values and mismatch status come from the stored reconciliation snapshots. Rule version {p.trade_comparison.rule_version} · engine {p.trade_comparison.engine_version}.</p><div className="overflow-x-auto"><table className="w-full min-w-[680px] text-left text-sm"><thead><tr className="border-b"><th className="p-2">Field</th><th className="p-2">Internal record</th><th className="p-2">Broker confirmation</th><th className="p-2">Status</th><th className="p-2">Rule evidence</th></tr></thead><tbody>{p.trade_comparison.fields.map((field) => <tr key={field.field} className="border-b"><td className="p-2 font-medium">{words(field.field)}</td><td className="p-2">{value(field.internal_value)}</td><td className="p-2">{value(field.broker_value)}</td><td className="p-2"><Badge value={field.match_status} /></td><td className="p-2">{field.rule_reference.triggered_rules.map(words).join(', ') || `Rule v${field.rule_reference.rule_version}`}</td></tr>)}</tbody></table></div><p className="mt-3 text-xs text-slate-500">Selected records: {p.trade_comparison.selected_trade_ids.join(', ') || 'none'}. Ambiguous candidates: {p.trade_comparison.ambiguous_trade_ids.join(', ') || 'none'}.</p></Card>
      <Card title="Authoritative financial evidence"><div className="grid gap-3 md:grid-cols-2"><div className="rounded-lg border p-3"><h3 className="font-semibold">Internal record</h3>{Object.entries(p.financial_evidence.internal).map(([key, amount]) => <p key={key} className="mt-1 text-sm">{words(key)}: <span className="num font-medium">{value(amount)} {p.financial_evidence.currency ?? ''}</span></p>)}</div><div className="rounded-lg border p-3"><h3 className="font-semibold">Broker confirmation</h3>{Object.entries(p.financial_evidence.broker).map(([key, amount]) => <p key={key} className="mt-1 text-sm">{words(key)}: <span className="num font-medium">{value(amount)} {p.financial_evidence.currency ?? ''}</span></p>)}</div></div><p className="mt-3 text-sm"><strong>Initial discrepancy:</strong> {value(p.financial_evidence.initial_discrepancy)} {p.financial_evidence.currency ?? ''} · <strong>Remaining:</strong> {value(p.financial_evidence.remaining_discrepancy)} {p.financial_evidence.currency ?? ''}</p><p className="mt-1 text-xs text-slate-500">{p.financial_evidence.calculation_source}. No secondary browser-side arithmetic is applied. {p.financial_evidence.currency_comparable ? '' : 'Currencies differ; values are not directly aggregated.'}</p>{p.financial_evidence.financial_flags.map((flag) => <p key={flag} role="alert" className="mt-2 rounded bg-amber-50 p-2 text-sm">{flag}</p>)}</Card>
      <Card title="Settlement validation">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-medium text-slate-600">Readiness:</span>
          <Badge value={p.settlement_validation.readiness_status ?? p.settlement_validation.status} />
          {p.settlement_validation.actual_settlement_status && <>
            <span className="text-xs font-medium text-slate-600">Actual:</span>
            <Badge value={p.settlement_validation.actual_settlement_status} />
          </>}
          {p.settlement_validation.ssi_id && <span className="text-xs text-slate-500">SSI {p.settlement_validation.ssi_id} v{p.settlement_validation.ssi_version}</span>}
        </div>
        {p.settlement_validation.summary && <p className="mt-2 text-sm">{p.settlement_validation.summary}</p>}
        {p.settlement_validation.blocking_reasons && p.settlement_validation.blocking_reasons.length > 0 && (
          <ul className="mt-2 list-disc rounded bg-red-50 p-2 pl-6 text-xs text-red-900">
            {p.settlement_validation.blocking_reasons.map((r, i) => <li key={i}>{r}</li>)}
          </ul>
        )}
        <p className="mt-2 text-xs text-slate-500">{p.settlement_validation.no_real_settlement_note ?? 'Readiness is reported separately from actual settlement.'}</p>
        <pre className="mt-2 overflow-x-auto text-xs">{jsonBlock(p.settlement_validation.available_fields)}</pre>
      </Card>
    </div>
    if (section === 'risk') return <div className="space-y-4">
      <Card title="Settlement readiness validation" actions={<Link className="link text-xs" to="/settlement">Open Settlement</Link>}>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-sm font-medium">Readiness:</span><Badge value={p.settlement_validation.readiness_status ?? p.settlement_validation.status} />
          {p.settlement_validation.actual_settlement_status && <><span className="text-sm font-medium">Actual:</span><Badge value={p.settlement_validation.actual_settlement_status} /></>}
          {p.settlement_validation.ssi_id && <span className="text-xs text-slate-500">SSI {p.settlement_validation.ssi_id} v{p.settlement_validation.ssi_version}</span>}
          {p.settlement_validation.calendar_id && <span className="text-xs text-slate-500">Calendar {p.settlement_validation.calendar_id} v{p.settlement_validation.calendar_version}</span>}
        </div>
        {p.settlement_validation.summary && <p className="mt-2 text-sm">{p.settlement_validation.summary}</p>}
        {(p.settlement_validation.blocking_reasons ?? []).map((reason, i) => <p key={i} className="mt-1 rounded bg-red-50 p-2 text-xs text-red-900">{reason}</p>)}
        {p.settlement_validation.checks && p.settlement_validation.checks.length > 0 && (
          <div className="mt-3 overflow-x-auto"><table className="w-full text-left text-xs"><thead><tr className="border-b"><th className="p-2">Check</th><th className="p-2">Status</th><th className="p-2">Detail</th></tr></thead><tbody>{p.settlement_validation.checks.map((c, i) => <tr key={`${c.code}:${i}`} className="border-b"><td className="p-2 font-medium">{words(c.code)}</td><td className="p-2"><Badge value={c.status} /></td><td className="p-2">{c.detail ?? c.label ?? '—'}</td></tr>)}</tbody></table></div>
        )}
        <p className="mt-2 text-xs text-slate-500">{p.settlement_validation.no_real_settlement_note}</p>
      </Card>
      <Card title="Explainable risk assessment" actions={<Link className="link text-xs" to="/risk">Open Risk queue</Link>}>
        {p.risk_assessment ? <>
          <div className="flex flex-wrap items-center gap-3">
            <span className="num text-2xl font-semibold text-navy-900">{p.risk_assessment.score} / 100</span>
            <Badge value={p.risk_assessment.band} />
            {p.risk_assessment.settlement_blocked && <Badge value="BLOCKED" />}
            {p.risk_assessment.config_version && <span className="text-xs text-slate-500">Config v{p.risk_assessment.config_version}</span>}
          </div>
          <p className="mt-1 text-xs text-slate-500">{p.risk_assessment.explainable_note ?? 'Deterministic weighted operational priority score.'}</p>
          <div className="mt-3 grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {(p.risk_assessment.factors ?? []).map((f) => <div key={f.code} className="rounded-lg border border-slate-200 p-3 text-xs"><div className="flex justify-between gap-2 font-semibold"><span>{f.label}</span><span className="num">+{f.points} / {f.max_points}</span></div><p className="mt-1 text-slate-600">{f.explanation}</p></div>)}
          </div>
        </> : <p className="text-sm text-slate-500">No risk assessment recorded.</p>}
      </Card>
    </div>
    if (section === 'comms') return <Card title="Correlated broker communications" actions={<Link className="link text-xs" to="/broker-comms">Open Broker Comms</Link>}>
      {(p.broker_communications ?? []).length === 0 ? <p className="text-sm text-slate-500">No broker messages correlated to this case.</p> : (
        <ul className="space-y-3">{p.broker_communications!.map((m) => (
          <li key={m.id} className="rounded-lg border border-slate-200 p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2"><Badge value={m.direction} /><Badge value={m.status} /><Badge value={m.correlation_status} /><span className="text-xs text-slate-500">{m.channel} · {m.attachment_count} attachment(s)</span></div>
            <p className="mt-1 font-medium">{m.subject}</p>
            <p className="text-xs text-slate-500">From: {m.from_address ?? '—'} · To: {m.to_address ?? '—'} · {when(m.sent_at ?? m.received_at ?? undefined)}</p>
          </li>
        ))}</ul>
      )}
    </Card>
    if (section === 'history') return <Card title="Historical context (supporting evidence only)" actions={<Link className="link text-xs" to="/intelligence">Open Historical Intelligence</Link>}>
      <p role="note" className="mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
        {p.historical_evidence?.notice ?? 'Historical resolutions are supporting context only and never prove or auto-resolve the current trade.'}
      </p>
      {!(p.historical_evidence?.items.length) ? <p className="text-sm text-slate-500">No similar approved historical resolutions found.</p> : (
        <ul className="space-y-3">{p.historical_evidence!.items.map((item) => (
          <li key={item.case_id} className="rounded-lg border border-slate-200 p-3 text-sm">
            <div className="flex flex-wrap items-center gap-2"><Link className="font-semibold link" to={`/passports/${item.result_id}`}>{item.trade_ref}</Link><Badge value={item.status} /><span className="text-xs text-slate-500">Score {item.similarity_score} · {item.counterparty ?? 'Unknown'}</span></div>
            <p className="mt-1 text-xs text-slate-600">Reasons: {item.match_reasons.join('; ')}</p>
            {item.resolution_notes && <p className="mt-1 text-xs text-slate-700">{item.resolution_notes}</p>}
          </li>
        ))}</ul>
      )}
    </Card>
    if (section === 'investigation') return <div className="space-y-3">{p.investigations.map((run) => <Card key={run.id} title={`Investigation ${run.id}`} actions={<div className="flex gap-2"><Badge value={run.execution_mode} /><Badge value={run.status} />{run.stale && <Badge value="STALE" />}</div>}><p className="mb-3 text-xs text-slate-500">Evidence hash: <span className="font-mono">{run.evidence_hash}</span> · {when(run.created_at)} · Private prompts and hidden model reasoning are not included.</p><div className="grid gap-3 lg:grid-cols-2">{run.agents.map((agent) => <article key={agent.id} className="rounded-lg border border-slate-200 p-3"><div className="flex flex-wrap items-start justify-between gap-2"><h3 className="font-semibold">{words(agent.agent_key)}</h3><Badge value={agent.status} /></div><p className="text-xs text-slate-500">{agent.responsibility} · {agent.execution_mode} · attempt {agent.attempt}</p>{agent.result && <><p className="mt-2 text-sm">{agent.result.summary}</p>{agent.result.verified_facts.map((fact) => <p key={fact} className="mt-1 text-xs">Verified: {fact}</p>)}{agent.result.hypotheses.map((hypothesis) => <p key={hypothesis} className="mt-1 text-xs text-amber-800">Hypothesis: {hypothesis}</p>)}{agent.result.missing_evidence.map((missing) => <p key={missing} className="mt-1 text-xs text-red-700">Missing: {missing}</p>)}{agent.result.warnings.map((warning) => <p key={warning} className="mt-1 text-xs text-amber-800">Warning: {warning}</p>)}<p className="mt-2 text-xs text-slate-500">Evidence refs: {agent.result.evidence.map((e) => `${e.source_type}:${e.source_id}`).join(', ') || 'none'}.</p><details className="mt-2"><summary className="cursor-pointer text-xs font-medium">Authorized tool execution summaries</summary><ul className="mt-1 list-disc pl-4 text-xs">{agent.tool_summaries.map((tool, i) => <li key={`${i}:${tool}`}>{tool}</li>)}</ul></details></>}</article>)}</div>{run.recommendation && <div className="mt-3 rounded-lg bg-blue-50 p-3 text-sm"><strong>Final advisory recommendation</strong><pre className="mt-1 whitespace-pre-wrap">{jsonBlock(run.recommendation)}</pre></div>}</Card>)}{p.investigations.length === 0 && <Card title="Investigation evidence"><p className="text-sm text-slate-500">No seven-agent investigation run is recorded for this exception.</p></Card>}</div>
    if (section === 'citations') return <Card title="Versioned knowledge citations"><ul className="grid gap-3">{p.knowledge_citations.map((citation, i) => <li key={`${citation.investigation_id}:${citation.chunk_id}:${i}`} className="rounded-lg border border-slate-200 p-4"><div className="flex flex-wrap items-start justify-between gap-2"><div><Link className="font-semibold link" to={`/knowledge?document=${encodeURIComponent(citation.document_id)}`}>{citation.document_title}</Link><p className="mt-1 text-xs text-slate-500">Document {citation.document_id} · v{citation.document_version} · chunk {citation.chunk_id}</p></div><div className="flex flex-wrap gap-2"><Badge value={citation.retrieval_mode} /><Badge value={citation.current_version ? 'CURRENT' : 'HISTORICAL_ONLY'} /><Badge value={citation.source_integrity.status} />{citation.fictional_source && <Badge value="FICTIONAL_DEMO" />}</div></div><p className="mt-2 text-xs text-slate-500">{citation.source_location} · effective {citation.effective_from ?? 'not recorded'} through {citation.effective_to ?? 'open'} · investigation {citation.investigation_id}</p><blockquote className="mt-2 border-l-2 border-emerald-500 pl-3 text-sm">{citation.excerpt}</blockquote>{citation.historical_only && <p className="mt-2 text-xs text-amber-800">This is the exact historical citation retained by the investigation. The current source/version state differs; review the recommendation before reuse.</p>}</li>)}</ul>{p.knowledge_citations.length === 0 && <p className="text-sm text-slate-500">No knowledge citations were recorded in the saved investigation runs.</p>}</Card>
    if (section === 'approvals') return <Card title="Approval and decision history"><ul className="space-y-3">{p.approvals.map((approval) => <li key={approval.id} className="rounded-lg border border-slate-200 p-4"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">{words(approval.kind)} · {approval.id}</h3><div className="flex gap-2"><Badge value={approval.status} />{approval.stale && <Badge value="STALE" />}{approval.evidence_superseded_after_decision && <Badge value="EVIDENCE_SUPERSEDED_AFTER_DECISION" />}</div></div><p className="mt-2 text-sm">{approval.reason}</p><p className="mt-1 text-xs text-slate-500">Requested by {approval.requested_by?.name ?? 'unknown'} ({approval.requested_by?.permanent_role ?? 'role unavailable'}) · {when(approval.requested_at)}</p><p className="text-xs text-slate-500">Decision by {approval.decided_by?.name ?? 'pending'} ({approval.decided_by?.permanent_role ?? 'role unavailable'}) · {approval.decided_at ? when(approval.decided_at) : 'not decided'} · active workspace: not recorded by source system</p>{approval.decision_comment && <p className="mt-2 text-sm">Decision reason: {approval.decision_comment}</p>}<details className="mt-2"><summary className="cursor-pointer text-xs font-medium">Evidence version reviewed</summary><pre className="mt-2 overflow-x-auto rounded bg-slate-50 p-2 text-[11px]">{jsonBlock(approval.reviewed_evidence)}</pre></details>{approval.stale_reason && <p className="mt-2 text-xs text-amber-800">Evidence status: {approval.stale_reason}</p>}</li>)}</ul>{p.approvals.length === 0 && <p className="text-sm text-slate-500">No approval requests are recorded.</p>}<p className="mt-3 text-xs text-slate-500">An approval decision is a workflow record, not proof that the trade reconciled or is settlement-ready.</p></Card>
    if (section === 'amendments') return <div className="space-y-3"><Card title="Amendment and reverification timeline"><ol className="space-y-3">{p.amendments.map((amendment) => <li key={amendment.id} className="rounded-lg border border-slate-200 p-4"><div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold">Amendment {amendment.id}</h3><Badge value={amendment.status} /></div><p className="mt-1 text-xs text-slate-500">{amendment.document_filename ?? amendment.document_id} · page {amendment.source_location?.page ?? 'not recorded'}, row {amendment.source_location?.row ?? 'not recorded'} · {when(amendment.created_at)}</p><p className="mt-2 text-sm">{amendment.reason}</p>{amendment.changes.map((change) => <p key={change.field} className="mt-1 text-sm">{words(change.field)}: {value(change.previous)} → {value(change.new)}</p>)}</li>)}{(p.reverification?.history ?? []).map((entry, i) => <li key={`verify:${i}`} className="rounded-lg border border-slate-200 p-4"><div className="flex justify-between"><h3 className="font-semibold">Deterministic reverification {i + 1}</h3><Badge value={entry.state} /></div><p className="mt-1 text-sm">Result: {entry.result_status} · discrepancy: {value(entry.exposure)} {p.identity.currency ?? ''}</p><p className="text-xs text-slate-500">{when(entry.at)}</p>{entry.blocking_conditions.map((condition) => <p key={condition} className="mt-1 text-xs text-amber-800">Blocker: {condition}</p>)}</li>)}</ol>{p.amendments.length === 0 && (p.reverification?.history ?? []).length === 0 && <p className="text-sm text-slate-500">No linked amendments or reverification attempts are recorded.</p>}</Card></div>
    return <div className="space-y-4"><Card title="Evidence integrity manifest"><div className="flex flex-wrap items-center gap-2"><Badge value={p.evidence_integrity.status} /><span className="break-all font-mono text-xs">Manifest SHA-256: {p.evidence_integrity.manifest_sha256}</span></div><p className="mt-2 text-xs text-slate-500">{p.evidence_integrity.scope_note}</p><div className="mt-3 flex flex-wrap gap-2"><Button busy={verify.isPending} onClick={() => verify.mutate()}>Verify available evidence hashes</Button>{can('reports:export') && <><Button onClick={() => finalize.mutate()} disabled={!finalized} busy={finalize.isPending}>Preserve finalized snapshot</Button>{(['pdf', 'json', 'csv'] as const).map((format) => <Button key={format} onClick={() => void download(`/passports/${p.identity.result_id}/export`, { format })}>Export {format.toUpperCase()}</Button>)}</>}</div><div className="mt-3 overflow-x-auto"><table className="w-full min-w-[600px] text-left text-xs"><thead><tr className="border-b"><th className="p-2">Evidence type</th><th className="p-2">Reference</th><th className="p-2">Status</th><th className="p-2">SHA-256</th></tr></thead><tbody>{p.evidence_integrity.checks.map((check, i) => <tr key={`${check.source_type}:${check.source_id ?? check.document_id}:${i}`} className="border-b"><td className="p-2">{words(check.source_type)}</td><td className="p-2">{check.source_id ?? check.document_id ?? 'Not recorded'}</td><td className="p-2"><Badge value={check.status} /></td><td className="p-2 font-mono">{check.sha256 ?? check.expected_sha256 ?? 'Not available'}</td></tr>)}</tbody></table></div></Card>
      <Card title="Finalized historical snapshots"><ul className="space-y-2">{(snapshots.data?.items ?? []).map((snapshot) => <li key={snapshot.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-3"><div><span className="font-medium">Passport snapshot v{snapshot.version}</span> <Badge value={snapshot.outcome} /><p className="mt-1 break-all text-xs text-slate-500">{snapshot.id} · {when(snapshot.created_at)} · {snapshot.manifest_sha256}</p></div><div className="flex items-center gap-2"><Badge value={snapshot.integrity_verification.status} /><Button onClick={() => setSnapshotId(snapshot.id)}>Inspect immutable manifest</Button></div></li>)}</ul>{(snapshots.data?.items ?? []).length === 0 && <p className="text-sm text-slate-500">No finalized passport snapshot has been created.</p>}{selectedSnapshot.data && <pre className="mt-3 max-h-72 overflow-auto rounded-lg bg-slate-50 p-3 text-xs">{jsonBlock(selectedSnapshot.data)}</pre>}</Card>
      <Card title="Audit references"><ul className="grid gap-2 md:grid-cols-2">{p.audit_references.map((item) => <li key={item.id} className="rounded border p-2 text-xs"><strong>{item.action}</strong> · {item.entity} {item.entity_id} · {item.actor?.name ?? 'System'} · {when(item.at)}<span className="ml-2 text-slate-400">Audit {item.id}</span></li>)}</ul>{p.audit_references.length === 0 && <p className="text-sm text-slate-500">No matching audit records were found.</p>}</Card></div>
  }

  return <>
    <PageTitle title={`${p.identity.trade_id} · Evidence Passport`} hint={`Version ${p.schema_version} · ${p.projection_kind}`}>
      <Link className="text-sm link" to="/passports">All passports</Link>
      <Badge value={summary.final_outcome} />
    </PageTitle>
    <div className="mb-4 flex flex-wrap gap-2">{p.identity.case_id && <Link className="link text-xs" to={`/exceptions/${p.identity.case_id}`}>Exception workspace</Link>}<Link className="link text-xs" to={`/reconciliation?batch=${p.identity.batch_id}`}>Reconciliation batch</Link></div>
    <Card title="Passport sections" className="mb-4"><Tabs label="Evidence Passport sections" value={section} onChange={setSection} options={sections} /></Card>
    {sectionBody()}
  </>
}
