import { useQuery } from '@tanstack/react-query'
import { CircleAlert, LoaderCircle, RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { get } from '../lib/api'
import { when, words } from '../lib/format'
import { Badge, Button, Card, PageTitle, Select, State } from './ui'

type EventRow = {
  id: string; case_id: string | null; document_id: string | null; batch_id: string | null
  stage: string; event_type: string; status: string; message: string; actor_name: string | null
  at: string; attempt: number | null; details: Record<string, unknown>
}
type EventList = { items: EventRow[] }

export default function LiveActivity() {
  const [params] = useSearchParams()
  const caseId = params.get('case_id')
  const documentId = params.get('document_id')
  const batchId = params.get('batch_id')
  const [statusFilter, setStatusFilter] = useState('')
  const [stageFilter, setStageFilter] = useState('')

  const requestParams: Record<string, string> = {}
  if (caseId) requestParams.case_id = caseId
  else if (documentId) requestParams.document_id = documentId
  else if (batchId) requestParams.batch_id = batchId

  const query = useQuery({
    queryKey: ['workflow-events', caseId ?? documentId ?? batchId ?? 'visible'],
    queryFn: () => get<EventList>('/activity', requestParams),
    refetchInterval: 5000,
  })

  const allItems = query.data?.items ?? []
  const items = allItems.filter((event) =>
    (!statusFilter || event.status === statusFilter)
    && (!stageFilter || event.stage === stageFilter),
  )
  const stages = [...new Set(allItems.map((e) => e.stage))].sort()
  const active = allItems.some((event) => event.status === 'RUNNING')
  const queued = !active && allItems.some((event) => event.status === 'QUEUED')
  const scopeHint = caseId
    ? `Events for case ${caseId}`
    : documentId
      ? `Events for document ${documentId}`
      : batchId
        ? `Events for batch ${batchId}`
        : 'Real-time operational timeline of authorized workflow events (auto-refreshes every 5s).'

  return (
    <>
      <PageTitle title="Live Activity" hint={scopeHint}>
        {active && (
          <span className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-medium text-blue-700 ring-1 ring-inset ring-blue-600/20">
            <LoaderCircle className="size-3 animate-spin" aria-hidden />Processing
          </span>
        )}
        {queued && <Badge value="QUEUED" />}
        <Button onClick={() => query.refetch()} busy={query.isFetching}>
          <RefreshCw className="size-4" aria-hidden />Refresh
        </Button>
      </PageTitle>

      <Card
        title="Workflow events"
        actions={
          <>
            <Select label="Status" value={statusFilter} onChange={setStatusFilter} options={['DONE', 'RUNNING', 'QUEUED', 'WAITING_INPUT', 'RETRYING', 'NEEDS_REVIEW', 'BLOCKED', 'FAILED']} />
            <Select label="Stage" value={stageFilter} onChange={setStageFilter} options={stages} />
          </>
        }
      >
        <State
          loading={query.isLoading}
          error={query.error}
          retry={query.refetch}
          empty={!items.length && (allItems.length ? 'No events match these filters.' : 'No recorded activity yet.')}
        >
          <ol className="space-y-4">
            {[...items].reverse().map((event) => (
              <li
                key={event.id}
                className="relative pl-6 before:absolute before:bottom-[-1rem] before:left-[5px] before:top-3 before:w-px before:bg-slate-200 last:before:hidden"
              >
                <span
                  aria-hidden
                  className={`absolute left-0 top-1.5 size-3 rounded-full ring-4 ring-white ${
                    event.status === 'FAILED'
                      ? 'bg-red-500'
                      : event.status === 'RUNNING'
                        ? 'animate-pulse bg-blue-600'
                        : ['WAITING_INPUT', 'QUEUED', 'RETRYING', 'NEEDS_REVIEW', 'BLOCKED'].includes(event.status)
                          ? 'bg-amber-500'
                          : 'bg-emerald-600'
                  }`}
                />
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <p className="text-sm font-semibold text-navy-900">{words(event.event_type)}</p>
                      <Badge value={event.status} />
                      <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">{words(event.stage)}</span>
                      {event.status === 'FAILED' && <CircleAlert className="size-4 text-red-600" aria-label="Failed" />}
                    </div>
                    <p className="text-xs text-slate-400">
                      {event.actor_name ?? 'System'} · {when(event.at)}{event.attempt ? ` · Attempt ${event.attempt}` : ''}
                    </p>
                  </div>
                  <p className="mt-2 break-words text-sm text-slate-700">{event.message}</p>
                  {Object.keys(event.details).length > 0 && (
                    <details className="mt-2 text-xs text-slate-500">
                      <summary className="cursor-pointer font-medium">Event details</summary>
                      <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded-lg bg-slate-50 p-3">{JSON.stringify(event.details, null, 2)}</pre>
                    </details>
                  )}
                </div>
              </li>
            ))}
          </ol>
        </State>
      </Card>
    </>
  )
}
