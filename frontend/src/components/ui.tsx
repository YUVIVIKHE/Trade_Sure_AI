import { useMutation, useQueryClient } from '@tanstack/react-query'
import { CircleAlert, Inbox, LoaderCircle, Search, type LucideIcon } from 'lucide-react'
import { createContext, useContext, useEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { errorMessage } from '../lib/api'
import { words } from '../lib/format'
import { ICONS } from '../lib/icons'

type Toast = { id: number; text: string; bad: boolean }
const Notify = createContext<(text: string, bad?: boolean) => void>(() => {})
export const useNotify = () => useContext(Notify)

export function Toaster({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([])
  const next = useRef(0)
  const push = (text: string, bad = false) => {
    const id = ++next.current
    setItems((all) => [...all.slice(-2), { id, text, bad }])
    setTimeout(() => setItems((all) => all.filter((t) => t.id !== id)), bad ? 9000 : 4000)
  }
  return (
    <Notify.Provider value={push}>
      {children}
      <div aria-live="polite" className="fixed bottom-4 right-4 z-50 flex max-w-sm flex-col gap-2">
        {items.map((t) => (
          <div key={t.id} role={t.bad ? 'alert' : 'status'}
            className={`rounded-md px-4 py-3 text-sm text-white shadow-lg ${t.bad ? 'bg-red-700' : 'bg-emerald-700'}`}>
            {t.text}
          </div>
        ))}
      </div>
    </Notify.Provider>
  )
}

/** A mutation that reports success or failure and refreshes what is on screen. */
export function useAction<V = void>(run: (variables: V) => Promise<unknown>, success?: string, after?: (data: unknown) => void) {
  const queries = useQueryClient()
  const notify = useNotify()
  return useMutation({
    mutationFn: run,
    onSuccess: (data) => { if (success) notify(success); queries.invalidateQueries(); after?.(data) },
    onError: (error) => { notify(errorMessage(error), true); queries.invalidateQueries() },
  })
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: 'primary' | 'secondary' | 'danger' | 'ghost'; busy?: boolean }
export function Button({ variant = 'secondary', busy, className = '', children, disabled, type = 'button', ...rest }: ButtonProps) {
  const styles = {
    primary: 'bg-navy-900 text-white hover:bg-navy-800',
    secondary: 'border border-slate-300 bg-white text-slate-800 hover:bg-slate-100',
    danger: 'bg-red-700 text-white hover:bg-red-800',
    ghost: 'text-navy-700 hover:underline',
  }[variant]
  return (
    <button type={type} disabled={disabled || busy} {...rest}
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${styles} ${className}`}>
      {busy ? 'Working…' : children}
    </button>
  )
}

const TONES: Record<string, string> = {
  MATCHED: 'emerald', COMPLETED: 'emerald', EXTRACTED: 'emerald', RESOLVED: 'emerald', APPROVED: 'emerald', VALID: 'emerald', SENT: 'emerald',
  READY: 'emerald', SETTLED: 'emerald', PASS: 'emerald', CORRELATED: 'emerald', EXACT_MATCH: 'emerald', VERIFIED: 'emerald', CURRENT: 'emerald',
  LIVE: 'emerald', LOCAL_EMBEDDINGS_READY: 'emerald',
  MISMATCH: 'red', HIGH: 'red', CRITICAL: 'red', FAILED: 'red', REVERIFICATION_FAILED: 'red', STALE: 'red', INVALID: 'red', REJECTED: 'red',
  MISSING_IN_BANK: 'red', MISSING_FROM_BROKER: 'red', PROCESSING_ERROR: 'red', BLOCKED: 'red', FAIL: 'red', PARTIAL_FAILED: 'red',
  MEDIUM: 'amber', PENDING: 'amber', PENDING_REVIEW: 'amber', PENDING_APPROVAL: 'amber', REVERIFICATION_PENDING: 'amber',
  ACCEPTED_UNRESOLVED: 'amber', PENDING_BROKER: 'amber', NEEDS_REVIEW: 'amber', NEEDS_CLASSIFICATION: 'amber',
  RETRY_PENDING: 'amber', AMBIGUOUS: 'amber', SETTLEMENT_PENDING: 'amber', UNMATCHED: 'amber', HISTORICAL_ONLY: 'amber', KEYWORD_FALLBACK: 'amber',
  QUEUED: 'blue', PROCESSING: 'blue', RUNNING: 'blue', IN_PROGRESS: 'blue', ASSIGNED: 'blue', OPEN: 'blue',
  GEMINI: 'blue', OPENAI: 'blue', GROUPED: 'blue', INBOUND: 'blue', OUTBOUND: 'blue', LOW: 'blue',
}
const BADGE: Record<string, string> = {
  emerald: 'bg-emerald-50 text-emerald-800 ring-emerald-600/25', red: 'bg-red-50 text-red-800 ring-red-600/25',
  amber: 'bg-amber-50 text-amber-800 ring-amber-600/30', blue: 'bg-blue-50 text-blue-800 ring-blue-600/20',
  slate: 'bg-slate-100 text-slate-700 ring-slate-500/20',
}
export function Badge({ value }: { value?: string | null }) {
  if (!value) return <span className="text-slate-400">—</span>
  return <span className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ring-inset ${BADGE[TONES[value] ?? 'slate']}`}>{words(value)}</span>
}

export function PageTitle({ title, hint, children }: { title: string; hint?: string; children?: ReactNode }) {
  const Icon = ICONS['/' + (useLocation().pathname.split('/')[1] ?? '')]
  return (
    <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
      <div className="flex min-w-0 items-center gap-4">
        {Icon && <span aria-hidden className="hidden size-12 shrink-0 place-items-center rounded-2xl bg-gradient-to-br from-navy-800 to-navy-950 text-emerald-400 shadow-md sm:grid"><Icon className="size-6" /></span>}
        <div className="min-w-0">
          <h1 className="break-words text-2xl font-semibold tracking-tight text-navy-900">{title}</h1>
          {hint && <p className="mt-0.5 text-sm text-slate-500">{hint}</p>}
        </div>
      </div>
      <div className="flex min-w-0 max-w-full flex-wrap items-center gap-2">{children}</div>
    </header>
  )
}

export function Stat({ label, value, note, icon: Icon, tone }: { label: string; value: ReactNode; note?: string; icon: LucideIcon; tone: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-3">
        <p className="text-sm font-medium text-slate-500">{label}</p>
        <span className={`grid size-10 shrink-0 place-items-center rounded-xl ${tone}`}><Icon className="size-5" aria-hidden /></span>
      </div>
      <p className="num mt-1 text-[1.7rem] font-semibold leading-9 tracking-tight text-navy-900">{value}</p>
      {note && <p className="mt-1 text-xs text-slate-500">{note}</p>}
    </div>
  )
}

export function SearchInput({ label, value, onChange, placeholder }: { label: string; value: string; onChange: (v: string) => void; placeholder: string }) {
  return (
    <span className="relative block">
      <Search aria-hidden className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-slate-400" />
      <input aria-label={label} placeholder={placeholder} className="input !w-52 !pl-9" value={value} onChange={(e) => onChange(e.target.value)} />
    </span>
  )
}

/** A row of mutually exclusive choices. */
export function Tabs({ label, value, onChange, options }: { label: string; value: string; onChange: (v: string) => void; options: [string, string][] }) {
  return (
    <div role="group" aria-label={label} className="inline-flex flex-wrap gap-1 rounded-xl bg-slate-200/70 p-1">
      {options.map(([key, text]) => (
        <button key={key} type="button" aria-pressed={value === key} onClick={() => onChange(key)}
          className={`rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${value === key ? 'bg-white text-navy-900 shadow-sm' : 'text-slate-600 hover:text-navy-900'}`}>
          {text}
        </button>
      ))}
    </div>
  )
}

export function Card({ title, actions, children, className = '' }: { title?: string; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white shadow-sm min-w-0 ${className}`}>
      {(title || actions) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-navy-900">{title}</h2>
          <div className="flex flex-wrap gap-2">{actions}</div>
        </div>
      )}
      <div className="p-5">{children}</div>
    </section>
  )
}

export function Field({ label, error, children }: { label: string; error?: string; children: ReactNode }) {
  return (
    <div className="text-sm">
      <label className="block">
        <span className="mb-1 block font-medium text-slate-700">{label}</span>
        {children}
      </label>
      {error && <span role="alert" className="mt-1 block text-xs text-red-700">{error}</span>}
    </div>
  )
}

export function Select({ label, value, onChange, options, all = 'All' }: { label: string; value: string; onChange: (v: string) => void; options: (string | [string, string])[]; all?: string }) {
  return (
    <select aria-label={label} className="input w-auto" value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{all === 'All' ? `${label}: all` : all}</option>
      {options.map((o) => {
        const [key, text] = typeof o === 'string' ? [o, words(o)] : o
        return <option key={key} value={key}>{text}</option>
      })}
    </select>
  )
}

export function State({ loading, error, empty, retry, children }: { loading?: boolean; error?: unknown; empty?: string | false; retry?: () => void; children: ReactNode }) {
  if (loading) return <p role="status" className="flex items-center justify-center gap-2 py-10 text-sm text-slate-500"><LoaderCircle aria-hidden className="size-4 animate-spin" />Loading…</p>
  if (error) return (
    <div role="alert" className="py-8 text-center text-sm text-red-700">
      <CircleAlert aria-hidden className="mx-auto mb-2 size-8" />
      {errorMessage(error)} {retry && <Button variant="ghost" onClick={retry}>Try again</Button>}
    </div>
  )
  if (empty) return (
    <div className="py-10 text-center text-sm text-slate-500">
      <span aria-hidden className="mx-auto mb-3 grid size-12 place-items-center rounded-full bg-slate-100 text-slate-400"><Inbox className="size-6" /></span>
      <p>{empty}</p>
    </div>
  )
  return <>{children}</>
}

export type Column<T> = { header: string; cell: (row: T) => ReactNode; sort?: string; right?: boolean }
export function Table<T extends { id: string | number }>({ columns, rows, sort, order, onSort, expand }: {
  columns: Column<T>[]; rows: T[]; sort?: string; order?: string; onSort?: (key: string) => void; expand?: (row: T) => ReactNode
}) {
  const [open, setOpen] = useState<string | number | null>(null)
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-slate-200 bg-slate-50 text-left text-xs uppercase tracking-wide text-slate-500">
            {expand && <th className="w-8"><span className="sr-only">Details</span></th>}
            {columns.map((c) => (
              <th key={c.header} scope="col" className={`whitespace-nowrap px-3 py-2 font-semibold ${c.right ? 'text-right' : ''}`}
                aria-sort={c.sort && sort === c.sort ? (order === 'desc' ? 'descending' : 'ascending') : undefined}>
                {c.sort && onSort
                  ? <button type="button" className="uppercase hover:text-navy-900" onClick={() => onSort(c.sort!)}>{c.header}{sort === c.sort ? (order === 'desc' ? ' ↓' : ' ↑') : ''}</button>
                  : c.header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => [
            <tr key={row.id} className="border-b border-slate-100 align-top transition-colors hover:bg-blue-50/50">
              {expand && (
                <td className="pl-2 pt-2">
                  <button type="button" aria-expanded={open === row.id} aria-label="Toggle details"
                    className="rounded px-1 text-slate-500 hover:bg-slate-200" onClick={() => setOpen(open === row.id ? null : row.id)}>
                    {open === row.id ? '▾' : '▸'}
                  </button>
                </td>
              )}
              {columns.map((c) => <td key={c.header} className={`px-3 py-3 ${c.right ? 'num text-right' : ''}`}>{c.cell(row)}</td>)}
            </tr>,
            expand && open === row.id && (
              <tr key={`${row.id}-x`} className="bg-slate-50"><td colSpan={columns.length + 1} className="p-4">{expand(row)}</td></tr>
            ),
          ])}
        </tbody>
      </table>
    </div>
  )
}

export function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (p: number) => void }) {
  const last = Math.max(1, Math.ceil(total / size))
  return (
    <nav aria-label="Pagination" className="mt-3 flex items-center justify-between text-sm text-slate-600">
      <span>{total} item{total === 1 ? '' : 's'}</span>
      <span className="flex items-center gap-2">
        <Button disabled={page <= 1} onClick={() => onPage(page - 1)}>Previous</Button>
        Page {page} of {last}
        <Button disabled={page >= last} onClick={() => onPage(page + 1)}>Next</Button>
      </span>
    </nav>
  )
}

export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { const d = ref.current; if (d && !d.open) d.showModal?.() }, [])
  return (
    <dialog ref={ref} open={typeof HTMLDialogElement.prototype.showModal !== 'function' || undefined}
      onCancel={(e) => { e.preventDefault(); onClose() }} aria-label={title}
      className="m-auto w-full max-w-lg rounded-lg p-0 shadow-xl backdrop:bg-navy-950/50">
      <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
        <h2 className="font-semibold text-navy-900">{title}</h2>
        <button type="button" aria-label="Close" className="rounded px-2 text-slate-500 hover:bg-slate-100" onClick={onClose}>✕</button>
      </div>
      <div className="max-h-[75vh] overflow-y-auto p-5">{children}</div>
    </dialog>
  )
}

/** Asks for a confirmation and, optionally, a written reason. */
export function Confirm({ title, message, reasonLabel, confirmLabel = 'Confirm', danger, onConfirm, onClose }: {
  title: string; message: string; reasonLabel?: string; confirmLabel?: string; danger?: boolean; onConfirm: (reason: string) => void; onClose: () => void
}) {
  const [reason, setReason] = useState('')
  return (
    <Modal title={title} onClose={onClose}>
      <form onSubmit={(e) => { e.preventDefault(); onConfirm(reason.trim()); onClose() }} className="space-y-4">
        <p className="text-sm text-slate-600">{message}</p>
        {reasonLabel && (
          <Field label={reasonLabel}>
            <textarea className="input" rows={3} required minLength={3} value={reason} onChange={(e) => setReason(e.target.value)} />
          </Field>
        )}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant={danger ? 'danger' : 'primary'}>{confirmLabel}</Button>
        </div>
      </form>
    </Modal>
  )
}
