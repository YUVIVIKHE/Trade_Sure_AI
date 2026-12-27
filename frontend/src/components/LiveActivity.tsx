import { useQuery } from '@tanstack/react-query'
import { Activity, ChevronDown, ChevronUp, CircleAlert, LoaderCircle, RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { useLocation } from 'react-router-dom'
import { get } from '../lib/api'
import { when, words } from '../lib/format'
import { Button, State } from './ui'

type EventRow = { id: string; stage: string; event_type: string; status: string; message: string; actor_name: string | null; at: string; attempt: number | null; details: Record<string, unknown> }
type EventList = { items: EventRow[] }

export default function LiveActivity() {
  const location = useLocation()
  const [open, setOpen] = useState(false)
  const caseId = location.pathname.match(/^\/exceptions\/([^/]+)/)?.[1]
  const documentId = location.pathname.match(/^\/documents\/([^/]+)/)?.[1]
  const query = useQuery({
    queryKey: ['workflow-events', caseId ?? documentId ?? 'visible'],
    queryFn: () => get<EventList>('/activity', caseId ? { case_id: caseId } : documentId ? { document_id: documentId } : {}),
    refetchInterval: 5000,
  })
  const active = query.data?.items.some((event) => event.status === 'RUNNING')
  const queued = !active && query.data?.items.some((event) => event.status === 'QUEUED')
  return <>
    <div className="mb-3 flex justify-end lg:hidden"><Button aria-expanded={open} onClick={() => setOpen(!open)}><Activity className="mr-2 size-4" aria-hidden />Live activity {active ? '· Processing' : queued ? '· Queued' : ''}</Button></div>
    <aside aria-label="Live workflow activity" className={`${open ? 'block' : 'hidden'} min-w-0 rounded-xl border border-slate-200 bg-white p-4 shadow-sm lg:sticky lg:top-5 lg:block lg:max-h-[calc(100vh-2.5rem)] lg:overflow-auto`}>
      <header className="flex items-start justify-between gap-2 border-b border-slate-100 pb-3"><div><h2 className="flex items-center gap-2 text-sm font-semibold text-navy-900"><Activity className="size-4 text-emerald-700" aria-hidden />Live Activity</h2><p className="mt-1 text-xs text-slate-500">{caseId ? 'This case' : documentId ? 'This document' : 'Authorized events'}</p></div><div className="flex items-center gap-1">{active && <span className="flex items-center gap-1 text-xs text-blue-700"><LoaderCircle className="size-3 animate-spin" aria-hidden />Processing</span>}{queued && <span className="text-xs text-slate-500">Queued</span>}<button type="button" aria-label={open ? 'Collapse activity panel' : 'Expand activity panel'} className="rounded p-1 text-slate-500 hover:bg-slate-100 lg:hidden" onClick={() => setOpen(!open)}>{open ? <ChevronUp className="size-4" /> : <ChevronDown className="size-4" />}</button></div></header>
      <div className="pt-3"><State loading={query.isLoading} error={query.error} retry={query.refetch} empty={!query.data?.items.length && 'No recorded activity yet.'}>
        <ol className="space-y-4">{query.data?.items.map((event) => <li key={event.id} className="relative pl-4 before:absolute before:bottom-[-1rem] before:left-[3px] before:top-2 before:w-px before:bg-slate-200 last:before:hidden"><span className={`absolute left-0 top-1 size-2 rounded-full ${event.status === 'FAILED' ? 'bg-red-500' : event.status === 'RUNNING' ? 'animate-pulse bg-blue-600' : event.status === 'WAITING_INPUT' || event.status === 'QUEUED' || event.status === 'RETRYING' ? 'bg-amber-500' : 'bg-emerald-600'}`} aria-hidden /><div className="flex items-start justify-between gap-2"><p className="text-xs font-semibold text-navy-900">{words(event.event_type)}</p>{event.status !== 'DONE' && <span className="text-[10px] font-medium uppercase tracking-wide text-slate-500">{words(event.status)}</span>}{event.status === 'FAILED' && <CircleAlert className="size-3 shrink-0 text-red-600" aria-label="Failed" />}</div><p className="mt-1 break-words text-xs leading-relaxed text-slate-600">{event.message}</p><p className="mt-1 text-[11px] text-slate-400">{event.actor_name ?? 'System'} · {when(event.at)}{event.attempt ? ` · Attempt ${event.attempt}` : ''}</p>{Object.keys(event.details).length > 0 && <details className="mt-1 text-[11px] text-slate-500"><summary className="cursor-pointer">Event details</summary><pre className="mt-1 overflow-x-auto whitespace-pre-wrap">{JSON.stringify(event.details, null, 2)}</pre></details>}</li>)}</ol>
      </State></div>
      {query.isError && <Button className="mt-3" onClick={() => query.refetch()}><RefreshCw className="mr-1 size-3" aria-hidden />Retry</Button>}
    </aside>
  </>
}
