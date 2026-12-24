import { zodResolver } from '@hookform/resolvers/zod'
import { AlertCircle, ArrowRight, Check, Lock, Mail, ShieldCheck } from 'lucide-react'
import { useState, type KeyboardEvent } from 'react'
import { useForm } from 'react-hook-form'
import { z } from 'zod'
import { Button } from '../components/ui'
import { errorMessage } from '../lib/api'
import { useAuth } from '../lib/auth'

const schema = z.object({
  email: z.string().trim().min(1, 'Enter your email').regex(/^[^@\s]+@[^@\s]+$/, 'Enter a valid email'),
  password: z.string().min(1, 'Enter your password'),
})

function Brand({ light }: { light?: boolean }) {
  return (
    <div className="flex items-center gap-3">
      <span className="grid size-10 place-items-center rounded-lg bg-emerald-500 text-navy-950"><ShieldCheck aria-hidden className="size-5" /></span>
      <span className={`text-lg font-semibold tracking-tight ${light ? 'text-white' : 'text-navy-900'}`}>TradeSure AI</span>
    </div>
  )
}

/** An illustration of what the product does. The figures are an example, not live data. */
function ExampleSlip() {
  const rows: [string, string, string, boolean][] = [
    ['ISIN', 'INE467B01029', 'INE467B01029', false], ['Side', 'SELL', 'SELL', false],
    ['Quantity', '200', '250', true], ['Price', '3,200.00', '3,200.00', false],
  ]
  return (
    <figure className="max-w-md -rotate-1 rounded-xl bg-white p-5 text-sm text-slate-700 shadow-2xl shadow-black/40">
      <figcaption className="flex items-center justify-between border-b border-dashed border-slate-300 pb-3">
        <span className="font-semibold text-navy-900">TRD003 · TCS</span>
        <span className="rounded-full bg-red-50 px-2.5 py-0.5 text-xs font-medium text-red-700 ring-1 ring-inset ring-red-600/20">Quantity differs</span>
      </figcaption>
      <table className="num mt-2 w-full">
        <thead><tr className="text-left text-[11px] uppercase tracking-wide text-slate-400"><th className="py-1 font-medium">Example</th><th className="font-medium">Our record</th><th className="font-medium">Broker</th><th /></tr></thead>
        <tbody>
          {rows.map(([field, bank, broker, differs]) => (
            <tr key={field} className={differs ? 'bg-red-50 font-semibold text-red-800' : ''}>
              <th scope="row" className="rounded-l-md py-1.5 pl-1 text-left font-normal text-slate-500">{field}</th>
              <td className="font-mono text-xs">{bank}</td><td className="font-mono text-xs">{broker}</td>
              <td className="rounded-r-md pr-1 text-right">{differs ? <AlertCircle aria-label="differs" className="ml-auto size-4" /> : <Check aria-label="matches" className="ml-auto size-4 text-emerald-600" />}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </figure>
  )
}

export default function Login() {
  const { signIn } = useAuth()
  const [failure, setFailure] = useState('')
  const [shown, setShown] = useState(false)
  const [capsLock, setCapsLock] = useState(false)
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<z.infer<typeof schema>>({ resolver: zodResolver(schema) })
  const submit = handleSubmit(async ({ email, password }) => {
    setFailure('')
    try { await signIn(email, password) } catch (error) { setFailure(errorMessage(error)) }
  })
  const watchCaps = (e: KeyboardEvent<HTMLInputElement>) => setCapsLock(e.getModifierState?.('CapsLock') ?? false)
  const field = (bad: boolean) => `input !rounded-lg !py-3 !pl-11 !text-base ${bad ? '!border-red-500' : ''}`

  return (
    <div className="min-h-screen bg-white lg:grid lg:grid-cols-[1.1fr_1fr]">
      <aside className="hidden flex-col justify-between gap-10 overflow-hidden bg-navy-950 p-12 text-slate-300 lg:flex xl:p-16"
        style={{ backgroundImage: 'repeating-linear-gradient(to bottom, transparent 0 39px, rgb(255 255 255 / 0.045) 39px 40px)' }}>
        <Brand light />
        <div className="space-y-8">
          <div>
            <p className="max-w-lg text-4xl font-semibold leading-tight tracking-tight text-white xl:text-5xl">Both sides of every trade, checked line by line.</p>
            <p className="mt-4 max-w-md text-base leading-relaxed">Compare broker confirmations with your own records, see exactly what differs, and settle it with a second pair of eyes.</p>
          </div>
          <ExampleSlip />
        </div>
        <p className="text-sm text-slate-400">Changes and approvals are recorded in the audit log.</p>
      </aside>

      <main className="flex min-h-screen flex-col px-6 py-10 sm:px-12">
        <div className="lg:hidden"><Brand /></div>
        <div className="flex flex-1 items-center justify-center py-10">
          <form onSubmit={submit} noValidate className="w-full max-w-sm">
            <h1 className="text-3xl font-semibold tracking-tight text-navy-900">Welcome back</h1>
            <p className="mt-2 text-slate-500">Sign in with your work account.</p>

            {failure && <p role="alert" className="mt-6 flex gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800"><AlertCircle aria-hidden className="mt-0.5 size-4 shrink-0" />{failure}</p>}

            <div className="mt-8 space-y-5">
              <div>
                <label htmlFor="email" className="mb-1.5 block text-sm font-medium text-slate-700">Email</label>
                <div className="relative">
                  <Mail aria-hidden className="pointer-events-none absolute left-3.5 top-1/2 size-5 -translate-y-1/2 text-slate-400" />
                  <input id="email" type="email" autoFocus autoComplete="username" placeholder="name@company.com" aria-invalid={!!errors.email} className={field(!!errors.email)} {...register('email')} />
                </div>
                {errors.email && <p role="alert" className="mt-1.5 text-sm text-red-700">{errors.email.message}</p>}
              </div>
              <div>
                <label htmlFor="password" className="mb-1.5 block text-sm font-medium text-slate-700">Password</label>
                <div className="relative">
                  <Lock aria-hidden className="pointer-events-none absolute left-3.5 top-1/2 size-5 -translate-y-1/2 text-slate-400" />
                  <input id="password" type={shown ? 'text' : 'password'} autoComplete="current-password" aria-invalid={!!errors.password} onKeyUp={watchCaps} className={`${field(!!errors.password)} !pr-16`} {...register('password')} />
                  <button type="button" aria-pressed={shown} onClick={() => setShown(!shown)} className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md px-2 py-1 text-sm font-medium text-slate-500 hover:bg-slate-100 hover:text-navy-900">{shown ? 'Hide' : 'Show'}</button>
                </div>
                {capsLock && <p role="status" className="mt-1.5 text-sm text-amber-700">Caps Lock is on.</p>}
                {errors.password && <p role="alert" className="mt-1.5 text-sm text-red-700">{errors.password.message}</p>}
              </div>
            </div>

            <Button type="submit" variant="primary" className="mt-7 w-full !py-3 !text-base" busy={isSubmitting}>Sign in<ArrowRight aria-hidden className="size-4" /></Button>
            <p className="mt-5 text-center text-sm text-slate-500">Trouble signing in? Ask your administrator to reset your access.</p>
          </form>
        </div>
        <p className="text-center text-xs text-slate-400">Authorised users only</p>
      </main>
    </div>
  )
}
