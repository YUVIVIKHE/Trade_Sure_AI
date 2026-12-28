import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Mail, RefreshCw, Send, Upload } from 'lucide-react'
import { Badge, Button, Card, Confirm, Field, Modal, PageTitle, Pager, Select, State, Table, Tabs, useAction, type Column } from '../components/ui'
import { api, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { when, words } from '../lib/format'

type CommsStatus = {
  email_mode: string; smtp_configured: boolean; imap_configured: boolean
  allowed_domains: string[]; max_attachment_mb: number; max_retries: number
}

type BrokerMsg = {
  id: string; direction: string; channel: string; case_id: string | null; result_id: string | null
  message_id: string; in_reply_to: string | null; thread_key: string | null
  from_address: string; to_address: string; subject: string; body: string
  attachments: { filename?: string; size?: number; content_type?: string; document_id?: string }[]
  status: string; correlation_status: string; correlation_notes: string
  approval_requested_by: string | null; approved_by: string | null; decision_comment: string | null
  attempts: number; max_attempts: number; last_error: string | null
  sent_at: string | null; received_at: string | null; created_at: string
}

function MessageDetailModal({ msg, onClose }: { msg: BrokerMsg; onClose: () => void }) {
  const { user, can } = useAuth()
  const [edit, setEdit] = useState({ to_address: msg.to_address, subject: msg.subject, body: msg.body })
  const [correlateCaseId, setCorrelateCaseId] = useState(msg.case_id ?? '')
  const [correlateNote, setCorrelateNote] = useState('')
  const [confirmSend, setConfirmSend] = useState(false)
  const [deciding, setDeciding] = useState<'approve' | 'reject' | null>(null)

  const canEdit = msg.direction === 'OUTBOUND' && ['DRAFT', 'REJECTED'].includes(msg.status) && can('emails:write')
  const dirty = edit.to_address !== msg.to_address || edit.subject !== msg.subject || edit.body !== msg.body

  const saveEdit = useAction(() => api.patch(`/broker-comms/messages/${msg.id}`, edit), 'Draft updated')
  const reqApproval = useAction(() => api.post(`/broker-comms/messages/${msg.id}/request-approval`), 'Sent for maker-checker approval', onClose)
  const decide = useAction(({ kind, comment }: { kind: 'approve' | 'reject'; comment: string }) =>
    api.post(`/broker-comms/messages/${msg.id}/${kind}`, { comment }), 'Decision recorded', onClose)
  const send = useAction(() => api.post(`/broker-comms/messages/${msg.id}/send`, { confirm: true }), 'Outbound message dispatched', onClose)
  const retry = useAction(() => api.post(`/broker-comms/messages/${msg.id}/retry`), 'Retry requested', onClose)
  const correlate = useAction(() => api.post(`/broker-comms/messages/${msg.id}/correlate`, {
    case_id: correlateCaseId.trim(), note: correlateNote.trim(),
  }), 'Message correlated to exception', onClose)
  const processAmend = useAction(() => api.post(`/broker-comms/messages/${msg.id}/process-amendment`), 'Amendment attachments processed (review required; never auto-approved)')

  const isOwnRequest = Boolean(msg.approval_requested_by && msg.approval_requested_by === user?.id)

  return (
    <Modal title={`${words(msg.direction)} · ${msg.subject}`} onClose={onClose}>
      <div className="space-y-4 text-sm">
        <div className="flex flex-wrap items-center gap-2">
          <Badge value={msg.direction} />
          <Badge value={msg.status} />
          <Badge value={msg.correlation_status} />
          <span className="text-xs text-slate-500">{msg.channel} · attempts {msg.attempts}/{msg.max_attempts}</span>
        </div>
        <dl className="grid gap-2 rounded-lg bg-slate-50 p-3 text-xs sm:grid-cols-2">
          <div><dt className="text-slate-500">Message ID</dt><dd className="break-all font-mono">{msg.message_id}</dd></div>
          <div><dt className="text-slate-500">In-Reply-To</dt><dd className="break-all font-mono">{msg.in_reply_to ?? '—'}</dd></div>
          <div><dt className="text-slate-500">From</dt><dd>{msg.from_address || '—'}</dd></div>
          <div><dt className="text-slate-500">To</dt><dd>{msg.to_address || '—'}</dd></div>
          <div><dt className="text-slate-500">Case</dt><dd>{msg.case_id ? <Link className="link" to={`/exceptions/${msg.case_id}`}>{msg.case_id}</Link> : 'Unlinked'}</dd></div>
          <div><dt className="text-slate-500">Timestamp</dt><dd>{when(msg.sent_at ?? msg.received_at ?? msg.created_at)}</dd></div>
        </dl>
        {msg.last_error && <p role="alert" className="rounded bg-red-50 p-2 text-xs text-red-800">{msg.last_error}</p>}
        {msg.decision_comment && <p className="rounded bg-slate-100 p-2 text-xs text-slate-700">Decision note: {msg.decision_comment}</p>}
        {msg.correlation_notes && <p className="text-xs text-slate-600">Correlation: {msg.correlation_notes}</p>}

        {canEdit ? (
          <div className="space-y-2 border-t border-slate-100 pt-3">
            <Field label="To"><input className="input" type="email" value={edit.to_address} onChange={(e) => setEdit({ ...edit, to_address: e.target.value })} /></Field>
            <Field label="Subject"><input className="input" value={edit.subject} onChange={(e) => setEdit({ ...edit, subject: e.target.value })} /></Field>
            <Field label="Body"><textarea className="input font-mono text-xs" rows={6} value={edit.body} onChange={(e) => setEdit({ ...edit, body: e.target.value })} /></Field>
            <div className="flex flex-wrap gap-2">
              <Button variant="primary" disabled={!dirty} busy={saveEdit.isPending} onClick={() => saveEdit.mutate()}>Save draft</Button>
              <Button disabled={dirty} busy={reqApproval.isPending} onClick={() => reqApproval.mutate()}>Request approval</Button>
            </div>
          </div>
        ) : (
          <pre className="max-h-52 overflow-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-white p-3 font-mono text-xs">{msg.body || '(empty body)'}</pre>
        )}

        {msg.direction === 'OUTBOUND' && msg.status === 'PENDING_APPROVAL' && can('approvals:decide') && (
          <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3">
            {isOwnRequest
              ? <span className="text-xs text-amber-800">Your approval request — a second reviewer must decide.</span>
              : <>
                <Button variant="primary" onClick={() => setDeciding('approve')}>Approve outbound</Button>
                <Button variant="danger" onClick={() => setDeciding('reject')}>Reject</Button>
              </>}
          </div>
        )}

        {msg.direction === 'OUTBOUND' && msg.status === 'APPROVED' && can('emails:send') && (
          <div className="flex gap-2 border-t border-slate-100 pt-3">
            <Button variant="primary" busy={send.isPending} onClick={() => setConfirmSend(true)}><Send className="size-4" aria-hidden />Send message…</Button>
          </div>
        )}

        {msg.direction === 'OUTBOUND' && ['FAILED', 'RETRY_PENDING'].includes(msg.status) && can('emails:send') && (
          <div className="flex gap-2 border-t border-slate-100 pt-3">
            <Button busy={retry.isPending} onClick={() => retry.mutate()}>Retry send</Button>
          </div>
        )}

        {msg.attachments.length > 0 && (
          <div className="space-y-2 border-t border-slate-100 pt-3">
            <p className="text-xs font-semibold text-slate-600">Attachments ({msg.attachments.length})</p>
            <ul className="list-disc pl-5 text-xs text-slate-600">
              {msg.attachments.map((att, i) => <li key={i}>{att.filename ?? `attachment-${i + 1}`}{att.size ? ` (${att.size} bytes)` : ''}{att.document_id ? ` · Doc ${att.document_id}` : ''}</li>)}
            </ul>
            {msg.direction === 'INBOUND' && msg.case_id && can('documents:write') && (
              <Button busy={processAmend.isPending} onClick={() => processAmend.mutate()}>Process amendment attachments</Button>
            )}
          </div>
        )}

        {msg.direction === 'INBOUND' && can('emails:write') && (
          <form className="space-y-2 border-t border-slate-100 pt-3" onSubmit={(e) => { e.preventDefault(); correlate.mutate() }}>
            <p className="text-xs font-semibold text-slate-600">Manual correlation to exception case</p>
            <div className="grid gap-2 sm:grid-cols-2">
              <Field label="Case ID"><input className="input" required value={correlateCaseId} onChange={(e) => setCorrelateCaseId(e.target.value)} placeholder="Exception case UUID" /></Field>
              <Field label="Note"><input className="input" value={correlateNote} onChange={(e) => setCorrelateNote(e.target.value)} placeholder="Why this email matches" /></Field>
            </div>
            <Button type="submit" busy={correlate.isPending}>Correlate</Button>
          </form>
        )}
      </div>

      {confirmSend && (
        <Confirm
          title="Send broker communication?"
          message={`Dispatch this approved message to ${msg.to_address}. Sandbox mode stores locally; SMTP sends externally.`}
          confirmLabel="Send"
          onConfirm={() => send.mutate()}
          onClose={() => setConfirmSend(false)}
        />
      )}
      {deciding && (
        <Confirm
          title={deciding === 'approve' ? 'Approve outbound broker email?' : 'Reject outbound broker email?'}
          message={`Maker-checker decision on "${msg.subject}".`}
          reasonLabel="Comment"
          confirmLabel={deciding === 'approve' ? 'Approve' : 'Reject'}
          danger={deciding === 'reject'}
          onConfirm={(comment) => decide.mutate({ kind: deciding, comment })}
          onClose={() => setDeciding(null)}
        />
      )}
    </Modal>
  )
}

export function BrokerCommsPage() {
  const { can } = useAuth()
  const [tab, setTab] = useState('messages')
  const [direction, setDirection] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [corrFilter, setCorrFilter] = useState('')
  const [page, setPage] = useState(1)
  const [selected, setSelected] = useState<BrokerMsg | null>(null)

  const [draft, setDraft] = useState({ case_id: '', to_address: '', subject: '', body: '', use_ai: false })
  const [inbound, setInbound] = useState({ from_address: '', to_address: 'reconcile@sandbox.local', subject: '', body: '', in_reply_to: '' })
  const [emlFile, setEmlFile] = useState<File | null>(null)

  const commsStatus = useQuery({ queryKey: ['broker-comms-status'], queryFn: () => get<CommsStatus>('/broker-comms/status') })
  const messages = useQuery({
    queryKey: ['broker-comms-messages', direction, statusFilter, corrFilter, page],
    queryFn: () => get<Page<BrokerMsg>>('/broker-comms/messages', {
      direction: direction || undefined, status: statusFilter || undefined,
      correlation_status: corrFilter || undefined, page, page_size: 25,
    }),
  })

  const createDraft = useAction(() => api.post('/broker-comms/outbound/draft', {
    case_id: draft.case_id.trim(),
    to_address: draft.to_address.trim() || null,
    subject: draft.subject.trim() || null,
    body: draft.body || null,
    use_ai: draft.use_ai,
  }), 'Outbound draft created', () => { setDraft({ case_id: '', to_address: '', subject: '', body: '', use_ai: false }); setTab('messages') })

  const ingestSandbox = useAction(() => api.post('/broker-comms/inbound/sandbox', {
    from_address: inbound.from_address.trim(),
    to_address: inbound.to_address.trim() || 'reconcile@sandbox.local',
    subject: inbound.subject.trim(),
    body: inbound.body,
    in_reply_to: inbound.in_reply_to.trim() || null,
    attachments: [],
  }), 'Sandbox inbound email ingested', () => { setInbound({ from_address: '', to_address: 'reconcile@sandbox.local', subject: '', body: '', in_reply_to: '' }); setTab('messages') })

  const uploadEml = useAction(() => {
    const fd = new FormData()
    fd.append('file', emlFile!)
    return api.post('/broker-comms/inbound/eml', fd)
  }, 'EML ingested', () => { setEmlFile(null); setTab('messages') })

  const pollImap = useAction(() => api.post('/broker-comms/inbound/poll'), 'IMAP poll completed')

  const cols: Column<BrokerMsg>[] = [
    { header: 'Dir', cell: (m) => <Badge value={m.direction} /> },
    { header: 'Subject', cell: (m) => <button type="button" className="text-left font-medium link" onClick={() => setSelected(m)}>{m.subject}</button> },
    { header: 'From / To', cell: (m) => <span className="text-xs text-slate-600">{m.direction === 'INBOUND' ? m.from_address : m.to_address}</span> },
    { header: 'Status', cell: (m) => <Badge value={m.status} /> },
    { header: 'Correlation', cell: (m) => <Badge value={m.correlation_status} /> },
    { header: 'Att.', right: true, cell: (m) => m.attachments.length },
    { header: 'When', cell: (m) => <span className="text-xs">{when(m.sent_at ?? m.received_at ?? m.created_at)}</span> },
  ]

  return (
    <>
      <PageTitle title="Broker Communications" hint="Sandbox & SMTP/IMAP inbox/outbox with deduplication, correlation, and maker-checker approval." />

      <Card className="mb-4">
        <div className="flex flex-wrap items-center justify-between gap-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Mail className="size-4 text-slate-500" aria-hidden />
            <span className="font-medium">Mode:</span>
            <Badge value={commsStatus.data?.email_mode?.toUpperCase() ?? 'LOADING'} />
            <span className="text-xs text-slate-500">SMTP: {commsStatus.data?.smtp_configured ? 'configured' : 'not set'}</span>
            <span className="text-xs text-slate-500">IMAP: {commsStatus.data?.imap_configured ? 'configured' : 'not set'}</span>
            {commsStatus.data?.allowed_domains.length ? <span className="text-xs text-slate-500">Allowlist: {commsStatus.data.allowed_domains.join(', ')}</span> : null}
          </div>
          {can('emails:write') && (
            <Button busy={pollImap.isPending} onClick={() => pollImap.mutate()} disabled={!commsStatus.data?.imap_configured}>
              <RefreshCw className="size-4" aria-hidden />Poll IMAP
            </Button>
          )}
        </div>
      </Card>

      <Card className="mb-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs label="Broker communications sections" value={tab} onChange={setTab} options={[
            ['messages', 'Inbox / Outbox'], ['draft', 'New outbound draft'], ['inbound', 'Sandbox / .eml ingest'],
          ]} />
          {tab === 'messages' && (
            <div className="flex flex-wrap gap-2">
              <Select label="Direction" value={direction} onChange={(v) => { setDirection(v); setPage(1) }} options={['INBOUND', 'OUTBOUND']} />
              <Select label="Status" value={statusFilter} onChange={(v) => { setStatusFilter(v); setPage(1) }} options={['DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'REJECTED', 'SENT', 'RECEIVED', 'RETRY_PENDING', 'FAILED']} />
              <Select label="Correlation" value={corrFilter} onChange={(v) => { setCorrFilter(v); setPage(1) }} options={['CORRELATED', 'UNMATCHED', 'AMBIGUOUS', 'NOT_APPLICABLE']} />
            </div>
          )}
        </div>
      </Card>

      {tab === 'messages' && (
        <Card title="Messages">
          <State loading={messages.isLoading} error={messages.error} empty={!messages.data?.total && 'No broker messages recorded yet.'} retry={messages.refetch}>
            <Table columns={cols} rows={messages.data?.items ?? []} />
            <Pager page={page} size={25} total={messages.data?.total ?? 0} onPage={setPage} />
          </State>
        </Card>
      )}

      {tab === 'draft' && (
        <Card title="Create reviewable outbound draft">
          {can('emails:write') ? (
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); createDraft.mutate() }}>
              <div className="grid gap-3 md:grid-cols-2">
                <Field label="Exception Case ID"><input className="input" required value={draft.case_id} onChange={(e) => setDraft({ ...draft, case_id: e.target.value })} placeholder="Exception case UUID" /></Field>
                <Field label="To address (optional if broker has email)"><input className="input" type="email" value={draft.to_address} onChange={(e) => setDraft({ ...draft, to_address: e.target.value })} /></Field>
              </div>
              <Field label="Subject (optional; auto-generated if empty)"><input className="input" value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} /></Field>
              <Field label="Body (optional; auto-generated if empty)"><textarea className="input font-mono text-xs" rows={8} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} /></Field>
              <label className="flex items-center gap-2 text-sm text-slate-700">
                <input type="checkbox" checked={draft.use_ai} onChange={(e) => setDraft({ ...draft, use_ai: e.target.checked })} /> Seed body from latest AI analysis (if present)
              </label>
              <Button type="submit" variant="primary" busy={createDraft.isPending}>Create draft</Button>
            </form>
          ) : <p className="text-sm text-slate-500">You need email drafting permission to create outbound drafts.</p>}
        </Card>
      )}

      {tab === 'inbound' && (
        <div className="grid gap-4 lg:grid-cols-2">
          <Card title="Simulate sandbox inbound email">
            {can('emails:write') ? (
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); ingestSandbox.mutate() }}>
                <Field label="From address"><input className="input" type="email" required value={inbound.from_address} onChange={(e) => setInbound({ ...inbound, from_address: e.target.value })} /></Field>
                <Field label="To address"><input className="input" type="email" value={inbound.to_address} onChange={(e) => setInbound({ ...inbound, to_address: e.target.value })} /></Field>
                <Field label="Subject"><input className="input" required value={inbound.subject} onChange={(e) => setInbound({ ...inbound, subject: e.target.value })} /></Field>
                <Field label="In-Reply-To Message-ID (optional)"><input className="input font-mono text-xs" value={inbound.in_reply_to} onChange={(e) => setInbound({ ...inbound, in_reply_to: e.target.value })} /></Field>
                <Field label="Body"><textarea className="input font-mono text-xs" rows={6} value={inbound.body} onChange={(e) => setInbound({ ...inbound, body: e.target.value })} /></Field>
                <Button type="submit" variant="primary" busy={ingestSandbox.isPending}>Ingest sandbox email</Button>
              </form>
            ) : <p className="text-sm text-slate-500">You need email write permission.</p>}
          </Card>

          <Card title="Upload .eml file">
            {can('emails:write') ? (
              <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); if (emlFile) uploadEml.mutate() }}>
                <Field label="RFC-822 .eml file">
                  <input className="input" type="file" required accept=".eml,message/rfc822" onChange={(e) => setEmlFile(e.target.files?.[0] ?? null)} />
                </Field>
                <p className="text-xs text-slate-500">Max size: {commsStatus.data?.max_attachment_mb ?? 10} MB. Duplicate message IDs are deduplicated safely.</p>
                <Button type="submit" variant="primary" disabled={!emlFile} busy={uploadEml.isPending}><Upload className="size-4" aria-hidden />Upload .eml</Button>
              </form>
            ) : <p className="text-sm text-slate-500">You need email write permission.</p>}
          </Card>
        </div>
      )}

      {selected && <MessageDetailModal msg={selected} onClose={() => setSelected(null)} />}
    </>
  )
}
