import { LogOut, Menu, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { NavLink, Outlet, useNavigate } from 'react-router-dom'
import { useAuth } from '../lib/auth'
import { words } from '../lib/format'
import { errorMessage } from '../lib/api'
import { ICONS } from '../lib/icons'

export const NAV: [string, string, string | null][] = [
  ['/', 'Dashboard', 'reports:read'], ['/activity', 'Live Activity', null], ['/upload', 'Document Upload', 'documents:write'],
  ['/documents', 'Documents', 'documents:read'], ['/reconciliation', 'Reconciliation', 'exceptions:read'],
  ['/bulk-jobs', 'Bulk Import Jobs', 'exceptions:read'],
  ['/settlement', 'Settlement Validation', 'exceptions:read'],
  ['/risk', 'Risk Intelligence', 'exceptions:read'],
  ['/intelligence', 'Historical Intelligence', 'reports:read'],
  ['/passports', 'Trade Passports', 'exceptions:read'],
  ['/trades', 'Trade Records', 'documents:read'], ['/exceptions', 'Exceptions', 'exceptions:read'],
  ['/ai', 'AI Investigation', 'exceptions:read'], ['/knowledge', 'Knowledge Center', 'exceptions:read'],
  ['/tickets', 'Tickets', 'exceptions:read'],
  ['/emails', 'Email Drafts', 'exceptions:read'], ['/broker-comms', 'Broker Comms', 'exceptions:read'],
  ['/approvals', 'Approvals', 'exceptions:read'],
  ['/reports', 'Reports', 'reports:read'], ['/audit', 'Audit Logs', 'audit:read'],
  ['/brokers', 'Broker Management', 'brokers:manage'], ['/users', 'User Management', 'users:manage'],
  ['/settings', 'Settings', null],
]

const GROUPS: [string, string[]][] = [
  ['Overview', ['/', '/activity', '/reports', '/intelligence']],
  ['Data', ['/upload', '/bulk-jobs', '/documents', '/trades']],
  ['Reconcile', ['/reconciliation', '/settlement', '/risk', '/passports', '/exceptions', '/ai', '/knowledge']],
  ['Workflow', ['/tickets', '/emails', '/broker-comms', '/approvals']],
  ['Administration', ['/audit', '/brokers', '/users', '/settings']],
]

// Role-tailored sidebar visibility (UX only; backend permissions & route guards enforce security).
const WORKSPACE_NAV: Record<string, Set<string>> = {
  RECONCILIATION_SPECIALIST: new Set([
    '/', '/activity', '/reports', '/intelligence',
    '/documents', '/trades', '/bulk-jobs',
    '/reconciliation', '/settlement', '/risk', '/passports', '/exceptions',
    '/settings',
  ]),
  EXCEPTION_INVESTIGATOR: new Set([
    '/', '/activity', '/reports', '/intelligence',
    '/documents',
    '/settlement', '/risk', '/passports', '/exceptions', '/ai', '/knowledge',
    '/tickets', '/emails', '/broker-comms', '/approvals',
    '/settings',
  ]),
  SUPERVISOR: new Set([
    '/', '/activity', '/reports', '/intelligence',
    '/approvals', '/settlement', '/broker-comms', '/knowledge',
    '/exceptions', '/passports',
    '/settings',
  ]),
  AUDITOR: new Set([
    '/', '/activity', '/reports', '/intelligence',
    '/documents', '/reconciliation', '/settlement', '/risk', '/passports', '/exceptions', '/knowledge',
    '/audit', '/settings',
  ]),
}

export default function Layout() {
  const { user, can, signOut, selectRole } = useAuth()
  const [open, setOpen] = useState(false)
  const [roleError, setRoleError] = useState('')
  const navigate = useNavigate()
  const initials = (user?.full_name ?? '').split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase()
  return (
    <div className="min-h-screen lg:flex">
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:z-50 focus:bg-white focus:p-2">Skip to content</a>
      <aside className="bg-gradient-to-b from-navy-950 to-navy-900 text-slate-300 lg:sticky lg:top-0 lg:flex lg:h-screen lg:w-64 lg:shrink-0 lg:flex-col">
        <div className="flex items-center justify-between gap-3 px-5 py-5">
          <div className="flex items-center gap-3">
            <span className="grid size-10 place-items-center rounded-xl bg-gradient-to-br from-emerald-400 to-teal-600 text-white shadow-lg shadow-emerald-900/40">
              <ShieldCheck className="size-5" aria-hidden />
            </span>
            <span>
              <span className="block text-lg font-semibold leading-tight text-white">TradeSure <span className="text-emerald-400">AI</span></span>
              <span className="block text-xs text-slate-400">Trade reconciliation</span>
            </span>
          </div>
          <button type="button" className="rounded-lg border border-white/20 p-2 lg:hidden" aria-label="Menu" aria-expanded={open} onClick={() => setOpen(!open)}>
            <Menu className="size-4" aria-hidden />
          </button>
        </div>
        <nav aria-label="Main" className={`${open ? 'block' : 'hidden'} no-scrollbar flex-1 overflow-y-auto px-3 pb-4 lg:block`}>
          {GROUPS.map(([group, paths]) => {
            const allowed = user?.active_role ? WORKSPACE_NAV[user.active_role] : undefined
            const items = paths
              .filter((path) => !allowed || allowed.has(path))
              .map((path) => NAV.find(([to]) => to === path)!)
              .filter(([, , p]) => !p || can(p))
            if (!items.length) return null
            return (
              <div key={group} className="mt-4 first:mt-1">
                <p className="px-3 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{group}</p>
                {items.map(([to, label]) => {
                  const Icon = ICONS[to]
                  return (
                    <NavLink key={to} to={to} end={to === '/'} onClick={() => setOpen(false)}
                      className={({ isActive }) => `group mb-0.5 flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors ${isActive
                        ? 'bg-emerald-500/15 font-medium text-white ring-1 ring-inset ring-emerald-400/30 [&>svg]:text-emerald-400'
                        : 'hover:bg-white/5 hover:text-white'}`}>
                      <Icon className="size-4 shrink-0 text-slate-400 group-hover:text-slate-200" aria-hidden />
                      {label}
                    </NavLink>
                  )
                })}
              </div>
            )
          })}
        </nav>
        <div className={`${open ? 'flex' : 'hidden'} m-3 items-center gap-3 rounded-xl bg-white/5 p-3 text-sm ring-1 ring-inset ring-white/10 lg:flex`}>
          <span aria-hidden className="grid size-9 shrink-0 place-items-center rounded-full bg-navy-700 text-xs font-semibold text-white">{initials}</span>
          <div className="min-w-0 flex-1">
            <p className="truncate font-medium text-white">{user?.full_name}</p>
            <p className="truncate text-xs text-emerald-300">{user?.roles.find((r) => r.name === user.active_role)?.label ?? words(user?.role)}</p>
          </div>
          <button type="button" aria-label="Sign out" title="Sign out" className="rounded-lg p-2 text-slate-400 hover:bg-white/10 hover:text-white" onClick={signOut}>
            <LogOut className="size-4" aria-hidden />
          </button>
        </div>
      </aside>
      <main id="main" className="min-w-0 flex-1 p-4 md:p-8"><div className="mx-auto max-w-[1800px]"><div className="mb-4 flex flex-wrap items-center justify-end gap-2">{roleError && <span role="alert" className="text-xs text-red-700">{roleError}</span>}<label htmlFor="active-workspace" className="text-xs font-medium text-slate-500">Active workspace</label><select id="active-workspace" className="input !w-auto max-w-full" value={user?.active_role ?? ''} onChange={async (e) => { setRoleError(''); try { await selectRole(e.target.value); navigate('/') } catch (error) { setRoleError(errorMessage(error)) } }} aria-label="Active workspace">{user?.roles.map((role) => <option key={role.name} value={role.name}>{role.label}</option>)}</select></div><Outlet /></div></main>
    </div>
  )
}
