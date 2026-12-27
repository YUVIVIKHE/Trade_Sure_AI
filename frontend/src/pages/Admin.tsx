import { zodResolver } from '@hookform/resolvers/zod'
import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Building2, Cpu, Mail, ScanText, Upload } from 'lucide-react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { Button, Card, Confirm, Field, Modal, PageTitle, Pager, SearchInput, State, Stat, Table, useAction } from '../components/ui'
import { api, get, type Page } from '../lib/api'
import { useAuth } from '../lib/auth'
import { when, words } from '../lib/format'

type Audit = { id: number; at: string; user_email: string | null; action: string; entity: string; entity_id: string | null; details: object; correlation_id: string | null }
export function AuditLogs() {
  const [page, setPage] = useState(1)
  const [action, setAction] = useState('')
  const [email, setEmail] = useState('')
  const q = useQuery({ queryKey: ['audit', page, action, email], queryFn: () => get<Page<Audit>>('/audit-logs', { page, page_size: 50, action, user_email: email }) })
  return (
    <>
      <PageTitle title="Audit Logs" hint="Append only: entries cannot be edited or deleted" />
      <Card actions={<>
        <SearchInput label="Action starts with" placeholder="Action, e.g. approval." value={action} onChange={(v) => { setAction(v); setPage(1) }} />
        <SearchInput label="User email" placeholder="User email" value={email} onChange={(v) => { setEmail(v); setPage(1) }} />
      </>}>
        <State loading={q.isLoading} error={q.error} retry={q.refetch} empty={q.data?.total === 0 && 'No entries.'}>
          <Table rows={q.data?.items ?? []} expand={(a) => <pre className="overflow-x-auto text-xs">{JSON.stringify({ ...a.details, entity_id: a.entity_id, correlation_id: a.correlation_id }, null, 2)}</pre>}
            columns={[{ header: 'When', cell: (a) => when(a.at) }, { header: 'User', cell: (a) => a.user_email ?? 'System' }, { header: 'Action', cell: (a) => <code className="rounded-md bg-slate-100 px-2 py-0.5 text-xs text-navy-900">{a.action}</code> }, { header: 'Entity', cell: (a) => words(a.entity) }]} />
          <Pager page={page} size={50} total={q.data?.total ?? 0} onPage={setPage} />
        </State>
      </Card>
    </>
  )
}

type Broker = { id: string; name: string; email: string | null; aliases: string[]; is_active: boolean }
const brokerSchema = z.object({ name: z.string().trim().min(1, 'Name is required'), email: z.union([z.literal(''), z.email('Enter a valid email')]), aliases: z.string(), is_active: z.boolean() })
function BrokerForm({ broker, onClose }: { broker: Broker | null; onClose: () => void }) {
  const { register, handleSubmit, formState: { errors } } = useForm<z.infer<typeof brokerSchema>>({ resolver: zodResolver(brokerSchema), defaultValues: { name: broker?.name ?? '', email: broker?.email ?? '', aliases: broker?.aliases.join('\n') ?? '', is_active: broker?.is_active ?? true } })
  const save = useAction((v: z.infer<typeof brokerSchema>) => {
    const body = { ...v, email: v.email || null, aliases: v.aliases.split('\n').map((a) => a.trim()).filter(Boolean) }
    return broker ? api.put(`/brokers/${broker.id}`, body) : api.post('/brokers', body)
  }, 'Broker saved', onClose)
  return (
    <Modal title={broker ? 'Edit broker' : 'New broker'} onClose={onClose}>
      <form noValidate className="space-y-3" onSubmit={handleSubmit((v) => save.mutate(v))}>
        <Field label="Name" error={errors.name?.message}><input className="input" {...register('name')} /></Field>
        <Field label="Email" error={errors.email?.message}><input className="input" {...register('email')} /></Field>
        <Field label="Other spellings (one per line)"><textarea className="input" rows={3} {...register('aliases')} /></Field>
        <label className="flex gap-2 text-sm"><input type="checkbox" {...register('is_active')} /> Active</label>
        <div className="flex justify-end gap-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" busy={save.isPending}>Save</Button></div>
      </form>
    </Modal>
  )
}
export function Brokers() {
  const q = useQuery({ queryKey: ['brokers'], queryFn: () => get<Broker[]>('/brokers') })
  const [editing, setEditing] = useState<Broker | 'new' | null>(null)
  return (
    <>
      <PageTitle title="Broker Management" hint="Spellings listed here are standardised to the broker name on new uploads"><Button variant="primary" onClick={() => setEditing('new')}>Add broker</Button></PageTitle>
      <State loading={q.isLoading} error={q.error}>
        {q.data?.length === 0 ? <Card><State empty="No brokers configured."><span /></State></Card> : (
          <div role="table" aria-label="Brokers" className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {q.data?.map((b) => (
              <div role="row" key={b.id} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex items-center gap-3">
                  <span aria-hidden className="grid size-11 place-items-center rounded-xl bg-blue-50 text-blue-700"><Building2 className="size-5" /></span>
                  <div role="cell" className="min-w-0 flex-1 truncate font-semibold text-navy-900">{b.name}</div>
                  <span role="cell" className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${b.is_active ? 'bg-emerald-50 text-emerald-800' : 'bg-slate-100 text-slate-600'}`}>{b.is_active ? 'Active' : 'Inactive'}</span>
                </div>
                <dl role="cell" className="mt-4 space-y-2 text-sm">
                  <div><dt className="text-xs text-slate-400">Email</dt><dd className="truncate">{b.email ?? '—'}</dd></div>
                  <div><dt className="text-xs text-slate-400">Other spellings</dt><dd>{b.aliases.join(', ') || '—'}</dd></div>
                </dl>
                <div role="cell" className="mt-4 border-t border-slate-100 pt-3"><Button onClick={() => setEditing(b)}>Edit</Button></div>
              </div>
            ))}
          </div>
        )}
      </State>
      {editing && <BrokerForm broker={editing === 'new' ? null : editing} onClose={() => setEditing(null)} />}
    </>
  )
}

type Account = { id: string; email: string; full_name: string; role: string; is_active: boolean; granted_roles: string[] }
const ROLES = ['ADMIN', 'OPERATIONS', 'APPROVER', 'AUDITOR'] as const
const WORKSPACE_ROLES = ['TRADE_OPERATIONS', 'RECONCILIATION_SPECIALIST', 'EXCEPTION_INVESTIGATOR', 'SUPERVISOR', 'AUDITOR'] as const
const userSchema = z.object({ email: z.email('Enter a valid email'), full_name: z.string().trim().min(1, 'Name is required'), password: z.string().min(12, 'At least 12 characters'), role: z.enum(ROLES) })
export function Users() {
  const { user: me } = useAuth()
  const [page, setPage] = useState(1)
  const [creating, setCreating] = useState(false)
  const [toggling, setToggling] = useState<Account | null>(null)
  const [resetting, setResetting] = useState<Account | null>(null)
  const q = useQuery({ queryKey: ['users', page], queryFn: () => get<Page<Account>>('/users', { page, page_size: 25 }) })
  const roles = useQuery({ queryKey: ['roles'], queryFn: () => get<{ permissions: string[]; roles: { name: string; permissions: string[] }[] }>('/roles') })
  const { register, handleSubmit, reset, formState: { errors } } = useForm<z.infer<typeof userSchema>>({ resolver: zodResolver(userSchema), defaultValues: { role: 'OPERATIONS' } })
  const create = useAction((v: z.infer<typeof userSchema>) => api.post('/users', v), 'User created', () => { setCreating(false); reset() })
  const patch = useAction((v: { id: string; body: object }) => api.patch(`/users/${v.id}`, v.body), 'User updated')
  const setRole = useAction((v: { name: string; permissions: string[] }) => api.put(`/roles/${v.name}`, { permissions: v.permissions }), 'Permissions saved')
  const grant = useAction((v: { id: string; roles: string[] }) => api.put(`/users/${v.id}/role-grants`, { roles: v.roles }), 'Workspace access saved')
  return (
    <>
      <PageTitle title="User Management"><Button variant="primary" onClick={() => setCreating(true)}>Add user</Button></PageTitle>
      <Card className="mb-4">
        <State loading={q.isLoading} error={q.error}>
          <Table rows={q.data?.items ?? []} columns={[
            { header: 'Name', cell: (u) => <span className="flex items-center gap-3 whitespace-nowrap font-medium"><span aria-hidden className="grid size-8 place-items-center rounded-full bg-navy-900 text-xs font-semibold text-white">{u.full_name.split(/\s+/).map((w) => w[0]).slice(0, 2).join('').toUpperCase()}</span>{u.full_name}</span> }, { header: 'Email', cell: (u) => u.email },
            { header: 'Role', cell: (u) => <select aria-label={`Role of ${u.full_name}`} className="input w-auto" disabled={u.id === me?.id} value={u.role} onChange={(e) => patch.mutate({ id: u.id, body: { role: e.target.value } })}>{ROLES.map((r) => <option key={r} value={r}>{words(r)}</option>)}</select> },
            { header: 'Granted workspaces', cell: (u) => <details className="min-w-48"><summary className="cursor-pointer text-xs font-medium text-navy-700">{u.granted_roles.map(words).join(', ') || 'No access'}</summary><div className="mt-2 space-y-1.5 rounded-lg border border-slate-200 bg-white p-2">{WORKSPACE_ROLES.map((role) => <label key={role} className="flex items-center gap-2 text-xs"><input type="checkbox" disabled={u.id === me?.id || grant.isPending} checked={u.granted_roles.includes(role)} onChange={(e) => grant.mutate({ id: u.id, roles: e.target.checked ? [...u.granted_roles.filter((r) => r !== 'ADMIN'), role] : u.granted_roles.filter((r) => r !== role && r !== 'ADMIN') })} />{words(role)}</label>)}{u.role === 'ADMIN' && <p className="pt-1 text-[11px] text-slate-500">Administrator workspace is separately controlled.</p>}</div></details> },
            { header: 'State', cell: (u) => <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${u.is_active ? 'bg-emerald-50 text-emerald-800' : 'bg-slate-100 text-slate-600'}`}>{u.is_active ? 'Active' : 'Inactive'}</span> },
            { header: '', cell: (u) => <span className="flex gap-1"><Button onClick={() => setResetting(u)}>Reset password</Button>{u.id !== me?.id && <Button onClick={() => setToggling(u)}>{u.is_active ? 'Deactivate' : 'Activate'}</Button>}</span> },
          ]} />
          <Pager page={page} size={25} total={q.data?.total ?? 0} onPage={setPage} />
        </State>
      </Card>
      <Card title="Role permissions">
        <State loading={roles.isLoading} error={roles.error}>
          <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="bg-slate-50 text-xs uppercase text-slate-500"><th scope="col" className="px-2 py-2 text-left">Permission</th>{ROLES.map((r) => <th key={r} scope="col" className="px-2">{words(r)}</th>)}</tr></thead>
            <tbody>{roles.data?.permissions.map((p) => <tr key={p} className="border-t border-slate-100 hover:bg-blue-50/50"><th scope="row" className="px-2 py-1.5 text-left font-mono text-xs font-normal">{p}</th>{ROLES.map((name) => {
              const current = roles.data.roles.find((r) => r.name === name)?.permissions ?? []
              return <td key={name} className="px-2 text-center"><input type="checkbox" aria-label={`${name} ${p}`} disabled={name === 'ADMIN' || setRole.isPending} checked={current.includes(p)} onChange={(e) => setRole.mutate({ name, permissions: e.target.checked ? [...current, p] : current.filter((x) => x !== p) })} /></td>
            })}</tr>)}</tbody></table></div>
          <p className="mt-2 text-xs text-slate-500">Administrator permissions are fixed. Auditors can only hold read permissions.</p>
        </State>
      </Card>
      {creating && (
        <Modal title="New user" onClose={() => setCreating(false)}>
          <form noValidate className="space-y-3" onSubmit={handleSubmit((v) => create.mutate(v))}>
            <Field label="Full name" error={errors.full_name?.message}><input className="input" {...register('full_name')} /></Field>
            <Field label="Email" error={errors.email?.message}><input className="input" {...register('email')} /></Field>
            <Field label="Temporary password" error={errors.password?.message}><input type="password" autoComplete="new-password" className="input" {...register('password')} /></Field>
            <Field label="Role"><select className="input" {...register('role')}>{ROLES.map((r) => <option key={r} value={r}>{words(r)}</option>)}</select></Field>
            <div className="flex justify-end gap-2"><Button onClick={() => setCreating(false)}>Cancel</Button><Button type="submit" variant="primary" busy={create.isPending}>Create</Button></div>
          </form>
        </Modal>
      )}
      {toggling && <Confirm title={toggling.is_active ? 'Deactivate user' : 'Activate user'} message={`${toggling.full_name} (${toggling.email})`} danger={toggling.is_active} onConfirm={() => patch.mutate({ id: toggling.id, body: { is_active: !toggling.is_active } })} onClose={() => setToggling(null)} />}
      {resetting && <Confirm title="Reset password" message={`Set a new password for ${resetting.email}. At least 12 characters; their sessions will end.`} reasonLabel="New password" onConfirm={(password) => patch.mutate({ id: resetting.id, body: { password } })} onClose={() => setResetting(null)} />}
    </>
  )
}

type Config = { fields: Record<string, { mode: string; tolerance: string | null }>; high_value_threshold: Record<string, string>; high_priority_fields: string[]; [key: string]: unknown }
type SettingsData = { rules: { version: number; config: Config; note: string; created_at: string }; ai_configured: boolean; email_configured: boolean; max_upload_mb: number; ocr_confidence_threshold: number; can_manage_rules: boolean; can_reset_data: boolean }
const RULE_ORDER = ['isin', 'side', 'quantity', 'price', 'currency', 'trade_date', 'settlement_date', 'counterparty']
const RULE_STYLE: Record<string, string> = { exact: 'bg-navy-900 text-white', tolerance: 'bg-amber-500 text-white', ignore: 'bg-slate-500 text-white' }

function RulesEditor({ data }: { data: SettingsData }) {
  const [config, setConfig] = useState<Config>(data.rules.config)
  const [note, setNote] = useState('')
  const save = useAction(() => api.put('/settings/rules', { config, note }), 'New rule version saved', () => setNote(''))
  const locked = !data.can_manage_rules
  const dirty = JSON.stringify(config) !== JSON.stringify(data.rules.config)
  const field = (name: string, patch: object) => setConfig({ ...config, fields: { ...config.fields, [name]: { ...config.fields[name], ...patch } } })
  const names = Object.keys(config.fields).sort((a, b) => RULE_ORDER.indexOf(a) - RULE_ORDER.indexOf(b))
  return (
    <Card title="Reconciliation rules" actions={<span className="rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-navy-900">Version {data.rules.version}</span>}>
      <p className="mb-5 text-sm text-slate-500">{data.rules.note}. Changes create a new version and apply to future runs only.</p>
      <div className="grid items-start gap-5 xl:grid-cols-[1fr_20rem]">
        <ul className="grid gap-3 md:grid-cols-2">
          {names.map((name) => {
            const rule = config.fields[name]
            const modes = name === 'price' || name === 'quantity' ? ['exact', 'tolerance', 'ignore'] : ['exact', 'ignore']
            return (
              <li key={name} className="rounded-xl border border-slate-200 p-4">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="font-semibold text-navy-900">{words(name)}
                    {config.high_priority_fields.includes(name) && <span className="ml-2 rounded-full bg-red-50 px-2 py-0.5 text-[11px] font-medium text-red-700">High priority</span>}
                  </p>
                  <div role="radiogroup" aria-label={`${words(name)} rule`} className="inline-flex rounded-lg bg-slate-100 p-1">
                    {modes.map((mode) => (
                      <label key={mode} className={`rounded-md px-3 py-1 text-xs font-medium transition has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-navy-700 ${rule.mode === mode ? RULE_STYLE[mode] : 'text-slate-600'} ${locked ? 'opacity-60' : 'cursor-pointer'}`}>
                        <input type="radio" className="sr-only" name={`rule-${name}`} disabled={locked} checked={rule.mode === mode} onChange={() => field(name, { mode, tolerance: mode === 'tolerance' ? rule.tolerance ?? '0' : null })} />
                        {words(mode)}
                      </label>
                    ))}
                  </div>
                </div>
                {rule.mode === 'tolerance' && (
                  <label className="mt-3 flex items-center justify-between gap-3 border-t border-slate-100 pt-3 text-sm text-slate-600">
                    Allowed difference (±)
                    <input aria-label={`${words(name)} tolerance`} inputMode="decimal" className="input num !w-28 text-right" disabled={locked} value={rule.tolerance ?? ''} onChange={(e) => field(name, { tolerance: e.target.value })} />
                  </label>
                )}
              </li>
            )
          })}
        </ul>
        <div className="space-y-4 rounded-xl bg-slate-50 p-4">
          <Field label="High priority from (value difference)">
            <span className="relative block">
              <span aria-hidden className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-sm text-slate-400">INR</span>
              <input inputMode="decimal" className="input num !pl-12" disabled={locked} value={config.high_value_threshold.INR ?? ''} onChange={(e) => setConfig({ ...config, high_value_threshold: { ...config.high_value_threshold, INR: e.target.value } })} />
            </span>
          </Field>
          <p className="text-xs leading-relaxed text-slate-500">Risk score points and ticket due dates are demonstration values until your business approves thresholds.</p>
          {!locked && (
            <div className="space-y-3 border-t border-slate-200 pt-4">
              <p className={`text-xs font-medium ${dirty ? 'text-amber-700' : 'text-slate-400'}`}>{dirty ? 'You have unsaved changes' : 'No changes yet'}</p>
              <Field label="Change note"><textarea className="input" rows={2} placeholder="Why is this changing?" value={note} onChange={(e) => setNote(e.target.value)} /></Field>
              <Button variant="primary" className="w-full" disabled={!dirty || note.trim().length < 3} busy={save.isPending} onClick={() => save.mutate()}>Save new version</Button>
              {dirty && <Button className="w-full" onClick={() => { setConfig(data.rules.config); setNote('') }}>Discard changes</Button>}
            </div>
          )}
        </div>
      </div>
    </Card>
  )
}

function ClearData() {
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const close = () => { setOpen(false); setTyped('') }
  const clear = useAction(() => api.post('/settings/clear-data', { confirm: 'RESET' }), 'All data cleared', close)
  return (
    <section className="rounded-xl border border-red-200 bg-red-50/60 p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold text-red-800">Clear all data</h2>
          <p className="mt-1 text-sm text-slate-600">Start over and upload the same documents again. Not available in production.</p>
        </div>
        <Button variant="danger" onClick={() => setOpen(true)}>Clear all data…</Button>
      </div>
      {open && (
        <Modal title="Clear all data?" onClose={close}>
          <form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); clear.mutate() }}>
            <p><span className="font-semibold">Permanently deleted:</span> uploaded files, trade records, reconciliation runs, exceptions, tickets, email drafts, approvals, AI analyses and the audit log.</p>
            <p><span className="font-semibold">Kept:</span> users, brokers, matching rules and policy documents.</p>
            <Field label="Type RESET to confirm"><input className="input" autoComplete="off" value={typed} onChange={(e) => setTyped(e.target.value)} /></Field>
            <div className="flex justify-end gap-2">
              <Button onClick={close}>Cancel</Button>
              <Button type="submit" variant="danger" disabled={typed !== 'RESET'} busy={clear.isPending}>Delete everything</Button>
            </div>
          </form>
        </Modal>
      )}
    </section>
  )
}

export function Settings() {
  const q = useQuery({ queryKey: ['settings'], queryFn: () => get<SettingsData>('/settings') })
  return (
    <>
      <PageTitle title="Settings" />
      <State loading={q.isLoading} error={q.error} retry={q.refetch}>
        {q.data && <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Stat label="AI provider" value={q.data.ai_configured ? 'Configured' : 'Off'} note="Explanations only" icon={Cpu} tone="bg-violet-50 text-violet-700" />
            <Stat label="Email sending" value={q.data.email_configured ? 'Configured' : 'Off'} note="Always needs confirmation" icon={Mail} tone="bg-blue-50 text-blue-700" />
            <Stat label="Upload limit" value={`${q.data.max_upload_mb} MB`} note="Per file" icon={Upload} tone="bg-emerald-50 text-emerald-700" />
            <Stat label="OCR review threshold" value={`${q.data.ocr_confidence_threshold}%`} note="Demonstration setting" icon={ScanText} tone="bg-amber-50 text-amber-700" />
          </div>
          <RulesEditor key={q.data.rules.version} data={q.data} />
          {q.data.can_reset_data && <ClearData />}
        </div>}
      </State>
    </>
  )
}
