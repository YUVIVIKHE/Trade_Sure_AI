import { lazy, Suspense } from 'react'
import { Route, Routes } from 'react-router-dom'
import Layout, { NAV } from './components/Layout'
import { useAuth } from './lib/auth'
import { AuditLogs, Brokers, Settings, Users } from './pages/Admin'
import { Documents, DocumentDetail, Trades, Upload } from './pages/Documents'
import ExceptionDetail from './pages/ExceptionDetail'
import Login from './pages/Login'
import { Reconciliation, Reports } from './pages/Reconciliation'
import { AiHome, Approvals, Emails, Exceptions, Tickets, TicketDetail } from './pages/Workflow'

const Dashboard = lazy(() => import('./pages/Dashboard'))

export default function App() {
  const { user, ready, can } = useAuth()
  if (!ready) return <p role="status" className="p-8 text-center text-slate-500">Loading…</p>
  if (!user) return <Login />

  const guard = (path: string, element: React.ReactNode) => {
    const permission = NAV.find(([to]) => to === path)?.[2]
    return !permission || can(permission) ? element : <p role="alert">You do not have access to this page.</p>
  }
  return (
    <Suspense fallback={<p role="status" className="p-8">Loading…</p>}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={guard('/', <Dashboard />)} />
          <Route path="upload" element={guard('/upload', <Upload />)} />
          <Route path="documents" element={guard('/documents', <Documents />)} />
          <Route path="documents/:id" element={guard('/documents', <DocumentDetail />)} />
          <Route path="reconciliation" element={guard('/reconciliation', <Reconciliation />)} />
          <Route path="trades" element={guard('/trades', <Trades />)} />
          <Route path="exceptions" element={guard('/exceptions', <Exceptions />)} />
          <Route path="exceptions/:id" element={guard('/exceptions', <ExceptionDetail />)} />
          <Route path="ai" element={guard('/ai', <AiHome />)} />
          <Route path="tickets" element={guard('/tickets', <Tickets />)} />
          <Route path="tickets/:id" element={guard('/tickets', <TicketDetail />)} />
          <Route path="emails" element={guard('/emails', <Emails />)} />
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
