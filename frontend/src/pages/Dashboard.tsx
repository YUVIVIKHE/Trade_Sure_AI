import { useQuery } from '@tanstack/react-query'
import { ArrowLeftRight, CheckCircle2, Clock, Copy, FileQuestion, FileX2, IndianRupee, Layers, ShieldAlert, TriangleAlert, Upload, XCircle, type LucideIcon } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Bar, BarChart, CartesianGrid, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Badge, Card, PageTitle, Stat, State } from '../components/ui'
import { get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { money, when, words } from '../lib/format'
import type { Doc } from './Documents'
import { exposure, type Batch, type Summary } from './Reconciliation'
import type { CaseRow } from './Workflow'

type Report = {
  batch: Batch | null
  summary: Summary | null
  workflow_counts: Record<string, number>
  insights: {
    fields: { field: string; count: number }[]
    top_exposures: { id: string; trade_ref: string; stock: string | null; status: string; exposure: string; exposure_currency: string }[]
  } | null
  trend: { name: string; MATCHED: number; exceptions: number }[]
}
type Activity = { uploads: Doc[]; approvals_pending: number; activity: { id: number; action: string; user_email: string | null; at: string }[] }
type WorkQueue = { role: string; metrics: Record<string, number> }

const STATUSES: [keyof Summary['counts'], string, LucideIcon][] = [
  ['MATCHED', '#059669', CheckCircle2], ['MISMATCH', '#dc2626', XCircle], ['DUPLICATE', '#7c3aed', Copy],
  ['MISSING_IN_BANK', '#ea580c', FileX2], ['MISSING_FROM_BROKER', '#d97706', FileQuestion],
  ['PENDING_REVIEW', '#0284c7', Clock], ['PROCESSING_ERROR', '#475569', TriangleAlert],
]
const PRIORITY_COLOURS = { HIGH: '#dc2626', MEDIUM: '#d97706', LOW: '#0284c7' } as const
const tooltip = { borderRadius: 8, border: '1px solid #e2e8f0', fontSize: 12 }
const axis = { tick: { fontSize: 12, fill: '#64748b' }, axisLine: false, tickLine: false }

export default function Dashboard() {
  const { user, can } = useAuth()
  const report = useQuery({ queryKey: ['summary'], queryFn: () => get<Report>('/reports/summary') })
  const extra = useQuery({ queryKey: ['activity'], queryFn: () => get<Activity>('/dashboard/activity') })
  const queue = useQuery({ queryKey: ['work-queue', user?.active_role], queryFn: () => get<WorkQueue>('/dashboard/work-queue') })
  const recent = useQuery({ queryKey: ['exceptions', 'recent', report.data?.batch?.id], enabled: can('exceptions:read') && !!report.data?.batch, queryFn: () => get<Page<CaseRow>>('/exceptions', { page_size: 6, batch_id: report.data!.batch!.id }) })

  const batch = report.data?.batch
  const s = report.data?.summary
  const insights = report.data?.insights
  const total = s?.total_results ?? 0
  const share = (n: number) => (total ? Math.round((n / total) * 100) : 0)
  const statuses = STATUSES.map(([key, fill, icon]) => ({ key, name: words(key), value: s?.counts[key] ?? 0, fill, icon }))
  const amounts = s ? Object.entries(s.exposure).map(([currency, v]) => money(v, currency)) : []
  // numbers are used only to size the bars; every amount shown comes from the exact string
  const largest = Math.max(1, ...(insights?.top_exposures.map((t) => Number(t.exposure)) ?? []))

  return (
    <>
      <PageTitle title="Dashboard"
        hint={batch ? `Welcome, ${user?.full_name}. Latest run: ${batch.name}, ${when(batch.created_at)}` : `Welcome, ${user?.full_name}.`}>
        {can('documents:write') && <Link to="/upload" className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium hover:bg-slate-100"><Upload className="size-4" aria-hidden />Upload documents</Link>}
        {can('recon:run') && <Link to="/reconciliation" className="inline-flex items-center gap-2 rounded-lg bg-navy-900 px-3 py-2 text-sm font-medium text-white hover:bg-navy-800"><ArrowLeftRight className="size-4" aria-hidden />New reconciliation</Link>}
      </PageTitle>

      <State loading={report.isLoading} error={report.error} retry={report.refetch}>
        <Card className="mb-4" title={`${words(user?.active_role ?? 'Workspace')} work queue`}>
          <State loading={queue.isLoading} error={queue.error} retry={queue.refetch} empty={!Object.keys(queue.data?.metrics ?? {}).length && 'No operational work is currently queued.'}>
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">{Object.entries(queue.data?.metrics ?? {}).map(([name, value]) => <div key={name} className="rounded-lg bg-slate-50 p-3"><dt className="text-xs leading-relaxed text-slate-500">{words(name)}</dt><dd className="num mt-1 text-xl font-semibold text-navy-900">{value}</dd></div>)}</dl>
          </State>
        </Card>
        {!s && (
          <section className="mb-6 rounded-xl bg-gradient-to-r from-navy-900 to-navy-700 p-6 text-white shadow-sm">
            <h2 className="text-lg font-semibold">No reconciliation yet</h2>
            <p className="mt-1 text-sm text-slate-300">Statistics and charts appear after your first run.</p>
            <ol className="mt-4 grid gap-3 text-sm md:grid-cols-3">
              {[['/upload', 'Upload documents', 'Broker confirmations and bank records'], ['/documents', 'Review the extraction', 'Check any fields OCR was unsure of'], ['/reconciliation', 'Run reconciliation', 'Match trades and find exceptions']].map(([to, title, text], i) => (
                <li key={to}>
                  <Link to={to} className="flex h-full gap-3 rounded-lg bg-white/10 p-4 ring-1 ring-inset ring-white/15 hover:bg-white/20">
                    <span className="grid size-7 shrink-0 place-items-center rounded-full bg-emerald-500 font-semibold">{i + 1}</span>
                    <span><span className="block font-medium">{title}</span><span className="text-slate-300">{text}</span></span>
                  </Link>
                </li>
              ))}
            </ol>
          </section>
        )}

        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <Stat label="Trade results" value={total} note={`${s?.total_inbound ?? 0} broker · ${s?.total_outbound ?? 0} bank records`} icon={Layers} tone="bg-blue-50 text-blue-700" />
          <Stat label="Match rate" value={s ? `${share(s.counts.MATCHED)}%` : '—'} note={`${s?.counts.MATCHED ?? 0} matched of ${total} results`} icon={CheckCircle2} tone="bg-emerald-50 text-emerald-700" />
          <Stat label="Exceptions" value={total - (s?.counts.MATCHED ?? 0)} note={`${s?.priorities.HIGH ?? 0} high priority`} icon={ShieldAlert} tone="bg-red-50 text-red-700" />
          <Stat label="Financial exposure" value={amounts.length ? amounts.map((a) => <span key={a} className="block whitespace-nowrap">{a}</span>) : '—'} note={s?.not_comparable ? `${s.not_comparable} result(s) in differing currencies not included` : 'Value at risk in the latest run'} icon={IndianRupee} tone="bg-amber-50 text-amber-700" />
        </div>

        {s && (
          <>
            <Card title="Current exception lifecycle">
              <p className="mb-3 text-xs text-slate-500">The batch charts below remain immutable source results. These counts show each exception’s current approval and reverification state.</p>
              <div className="flex flex-wrap gap-2">{Object.entries(report.data?.workflow_counts ?? {}).sort(([a], [b]) => a.localeCompare(b)).map(([status, count]) => (
                <span key={status} className="inline-flex items-center gap-2 rounded-lg border border-slate-200 px-3 py-2 text-sm"><Badge value={status} /><span className="num font-semibold">{count}</span></span>
              ))}</div>
            </Card>
            <ul className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-7">
              {statuses.map(({ key, name, value, fill, icon: Icon }) => (
                <li key={key} className="rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
                  <p className="flex items-center gap-1.5 text-xs text-slate-500"><Icon className="size-3.5 shrink-0" style={{ color: fill }} aria-hidden />{name}</p>
                  <p className="num mt-1 text-xl font-semibold text-navy-900">{value}</p>
                  <div aria-hidden className="mt-2 h-1 rounded-full bg-slate-100"><div className="h-1 rounded-full" style={{ width: `${share(value)}%`, background: fill }} /></div>
                </li>
              ))}
            </ul>

            <div className="mt-4 grid gap-4 xl:grid-cols-3">
              <Card title="Results by status">
                <div className="flex flex-wrap items-center gap-4">
                  <div className="relative h-52 min-w-44 flex-1">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie data={statuses.filter((x) => x.value)} dataKey="value" nameKey="name" innerRadius="68%" outerRadius="95%" paddingAngle={2} isAnimationActive={false} />
                        <Tooltip contentStyle={tooltip} />
                      </PieChart>
                    </ResponsiveContainer>
                    <div className="pointer-events-none absolute inset-0 grid place-content-center text-center">
                      <span className="num text-3xl font-semibold text-navy-900">{total}</span><span className="text-xs text-slate-500">results</span>
                    </div>
                  </div>
                  <ul className="space-y-1.5 text-xs text-slate-600">
                    {statuses.filter((x) => x.value).map((x) => (
                      <li key={x.key} className="flex items-center gap-2"><span aria-hidden className="size-2.5 rounded-sm" style={{ background: x.fill }} />{x.name}<span className="num ml-auto pl-3 font-semibold">{share(x.value)}%</span></li>
                    ))}
                  </ul>
                </div>
              </Card>
              <Card title="Exceptions by priority">
                <ResponsiveContainer width="100%" height={208}>
                  <BarChart data={(['HIGH', 'MEDIUM', 'LOW'] as const).map((k) => ({ name: words(k), Exceptions: s.priorities[k], fill: PRIORITY_COLOURS[k] }))}>
                    <CartesianGrid stroke="#eef2f7" vertical={false} /><XAxis dataKey="name" {...axis} /><YAxis allowDecimals={false} width={28} {...axis} /><Tooltip contentStyle={tooltip} cursor={{ fill: '#f8fafc' }} />
                    <Bar dataKey="Exceptions" radius={[6, 6, 0, 0]} maxBarSize={56} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </Card>
              <Card title="Recent runs">
                <ResponsiveContainer width="100%" height={208}>
                  <BarChart data={report.data!.trend}>
                    <CartesianGrid stroke="#eef2f7" vertical={false} /><XAxis dataKey="name" {...axis} /><YAxis allowDecimals={false} width={28} {...axis} /><Tooltip contentStyle={tooltip} cursor={{ fill: '#f8fafc' }} /><Legend iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12 }} />
                    <Bar dataKey="MATCHED" name="Matched" stackId="a" fill="#059669" maxBarSize={48} isAnimationActive={false} />
                    <Bar dataKey="exceptions" name="Exceptions" stackId="a" fill="#dc2626" radius={[6, 6, 0, 0]} maxBarSize={48} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </Card>
            </div>

            <div className="mt-4 grid gap-4 lg:grid-cols-2">
              <Card title="Fields that differ most">
                <State empty={!insights?.fields.length && 'No field differences.'}>
                  <ResponsiveContainer width="100%" height={Math.max(160, (insights?.fields.length ?? 0) * 34)}>
                    <BarChart layout="vertical" data={insights?.fields.map((f) => ({ name: words(f.field), Trades: f.count }))}>
                      <CartesianGrid stroke="#eef2f7" horizontal={false} /><XAxis type="number" allowDecimals={false} {...axis} /><YAxis type="category" dataKey="name" width={110} {...axis} /><Tooltip contentStyle={tooltip} cursor={{ fill: '#f8fafc' }} />
                      <Bar dataKey="Trades" fill="#234a78" radius={[0, 6, 6, 0]} maxBarSize={18} isAnimationActive={false} />
                    </BarChart>
                  </ResponsiveContainer>
                </State>
              </Card>
              <Card title="Largest exposures">
                <State empty={!insights?.top_exposures.length && 'No value at risk.'}>
                  <ol className="space-y-3">
                    {insights?.top_exposures.map((t) => (
                      <li key={t.id} className="text-sm">
                        <div className="flex items-center justify-between gap-3">
                          <span className="truncate"><span className="font-medium text-navy-900">{t.trade_ref}</span> <span className="text-slate-500">{t.stock} · {words(t.status)}</span></span>
                          <span className="num whitespace-nowrap font-semibold">{money(t.exposure, t.exposure_currency)}</span>
                        </div>
                        <div aria-hidden className="mt-1 h-1.5 rounded-full bg-slate-100"><div className="h-1.5 rounded-full bg-amber-500" style={{ width: `${(Number(t.exposure) / largest) * 100}%` }} /></div>
                      </li>
                    ))}
                  </ol>
                </State>
              </Card>
            </div>
          </>
        )}
      </State>

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card title="Recent exceptions">
          <State loading={recent.isLoading && recent.fetchStatus !== 'idle'} error={recent.error} empty={!recent.data?.items.length && 'None.'}>
            <ul className="divide-y divide-slate-100 text-sm">{recent.data?.items.map((c) => <li key={c.id} className="flex items-center justify-between gap-2 py-2"><Link className="font-medium text-navy-700 hover:underline" to={`/exceptions/${c.id}`}>{c.trade_ref}</Link><span className="num">{exposure(c)}</span><Badge value={c.priority} /></li>)}</ul>
          </State>
        </Card>
        <Card title="Recent uploads">
          <State loading={extra.isLoading} error={extra.error} empty={!extra.data?.uploads.length && 'None.'}>
            <ul className="divide-y divide-slate-100 text-sm">{extra.data?.uploads.map((d) => <li key={d.id} className="flex items-center justify-between gap-2 py-2"><Link className="truncate text-navy-700 hover:underline" to={`/documents/${d.id}`}>{d.filename}</Link><Badge value={d.status} /></li>)}</ul>
          </State>
        </Card>
        <Card title="Recent activity" actions={can('exceptions:read') && <Link className="text-xs font-medium text-navy-700 hover:underline" to="/approvals">{extra.data?.approvals_pending ?? 0} approval(s) pending</Link>}>
          <State loading={extra.isLoading} error={extra.error} empty={!extra.data?.activity.length && 'None.'}>
            <ol className="space-y-3 text-sm">
              {extra.data?.activity.map((a) => (
                <li key={a.id} className="flex gap-3">
                  <span aria-hidden className="mt-1.5 size-2 shrink-0 rounded-full bg-emerald-500" />
                  <span className="min-w-0"><span className="block truncate text-slate-700">{words(a.action.replace(/\./g, ' '))}</span><span className="block truncate text-xs text-slate-500">{a.user_email ?? 'system'} · {when(a.at)}</span></span>
                </li>
              ))}
            </ol>
          </State>
        </Card>
      </div>
    </>
  )
}
