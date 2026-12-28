import { lazy, Suspense, useState } from 'react'
import { Route, Routes } from 'react-router-dom'
import Layout, { NAV } from './components/Layout'
import LiveActivity from './components/LiveActivity'
import { errorMessage } from './lib/api'
import { useAuth } from './lib/auth'
import { AuditLogs, Brokers, Settings, Users } from './pages/Admin'
import { BulkJobsPage, HistoryPage } from './pages/Analytics'
import { BrokerCommsPage } from './pages/BrokerComms'
import { Documents, DocumentDetail, Trades, Upload } from './pages/Documents'
import ExceptionDetail from './pages/ExceptionDetail'
import EvidencePassport from './pages/EvidencePassport'
import { RiskPage, SettlementPage } from './pages/Intelligence'
import Login from './pages/Login'
import { Reconciliation, Reports } from './pages/Reconciliation'
import { AiHome, Approvals, Emails, Exceptions, KnowledgeCenter, Tickets, TicketDetail } from './pages/Workflow'

const Dashboard = lazy(() => import('./pages/Dashboard'))

export default function App() {
  const { user, ready, can, selectionRequired, selectRole } = useAuth()
  const [selecting, setSelecting] = useState(false)
  const [roleError, setRoleError] = useState('')
  if (!ready) return <p role="status" className="p-8 text-center text-slate-500">Loading…</p>
  if (!user) return <Login />
  if (selectionRequired) return <main className="min-h-screen bg-slate-50 px-4 py-12"><section className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8"><p className="text-sm font-semibold text-emerald-700">TradeSure AI workspace</p><h1 className="mt-2 text-2xl font-semibold text-navy-900">Choose your workspace</h1><p className="mt-2 text-sm text-slate-600">Signed in as {user.full_name}. Only roles granted to this identity are shown.</p>{roleError && <p role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-800">{roleError}</p>}<div className="mt-6 grid gap-3 sm:grid-cols-2">{user.roles.map((role) => <button key={role.name} type="button" disabled={selecting} onClick={async () => { setSelecting(true); setRoleError(''); try { await selectRole(role.name) } catch (error) { setRoleError(errorMessage(error)) } finally { setSelecting(false) } }} className="rounded-xl border border-slate-200 p-4 text-left transition hover:border-emerald-500 hover:bg-emerald-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-600 disabled:opacity-60"><span className="block font-semibold text-navy-900">{role.label}</span><span className="mt-1 block text-xs text-slate-500">Open authorized workspace</span></button>)}</div>{!user.roles.length && <p role="alert" className="mt-5 text-sm text-red-700">No workspace is currently granted. Ask an administrator to assign access.</p>}</section></main>

  const guard = (path: string, element: React.ReactNode) => {
    const permission = NAV.find(([to]) => to === path)?.[2]
    return !permission || can(permission) ? element : <p role="alert">You do not have access to this page.</p>
  }
  return (
    <Suspense fallback={<p role="status" className="p-8">Loading…</p>}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={guard('/', <Dashboard />)} />
          <Route path="activity" element={guard('/activity', <LiveActivity />)} />
          <Route path="upload" element={guard('/upload', <Upload />)} />
          <Route path="documents" element={guard('/documents', <Documents />)} />
          <Route path="documents/:id" element={guard('/documents', <DocumentDetail />)} />
          <Route path="reconciliation" element={guard('/reconciliation', <Reconciliation />)} />
          <Route path="bulk-jobs" element={guard('/bulk-jobs', <BulkJobsPage />)} />
          <Route path="settlement" element={guard('/settlement', <SettlementPage />)} />
          <Route path="risk" element={guard('/risk', <RiskPage />)} />
          <Route path="intelligence" element={guard('/intelligence', <HistoryPage />)} />
          <Route path="passports" element={guard('/passports', <EvidencePassport />)} />
          <Route path="passports/:resultId" element={guard('/passports', <EvidencePassport />)} />
          <Route path="trades" element={guard('/trades', <Trades />)} />
          <Route path="exceptions" element={guard('/exceptions', <Exceptions />)} />
          <Route path="exceptions/:id" element={guard('/exceptions', <ExceptionDetail />)} />
          <Route path="ai" element={guard('/ai', <AiHome />)} />
          <Route path="knowledge" element={guard('/knowledge', <KnowledgeCenter />)} />
          <Route path="tickets" element={guard('/tickets', <Tickets />)} />
          <Route path="tickets/:id" element={guard('/tickets', <TicketDetail />)} />
          <Route path="emails" element={guard('/emails', <Emails />)} />
          <Route path="broker-comms" element={guard('/broker-comms', <BrokerCommsPage />)} />
          <Route path="approvals" element={guard('/approvals', <Approvals />)} />
          <Route path="reports" element={guard('/reports', <Reports />)} />
          <Route path="audit" element={guard('/audit', <AuditLogs />)} />
          <Route path="brokers" element={guard('/brokers', <Brokers />)} />
          <Route path="users" element={guard('/users', <Users />)} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<p>Page not found.</p>} />
        </Route>
      </Routes>
    </Suspense>
  )
}
