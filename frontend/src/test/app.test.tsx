import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Toaster } from '../components/ui'
import * as apiModule from '../lib/api'
import { AuthContext } from '../lib/auth'
import { money } from '../lib/format'
import Login from '../pages/Login'
import { ResultsTable, type Result } from '../pages/Reconciliation'
import { Approvals, Exceptions } from '../pages/Workflow'

vi.mock('../lib/api', async (original) => ({
  ...(await original<typeof apiModule>()),
  get: vi.fn(),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
}))
const get = vi.mocked(apiModule.get)
const post = vi.mocked(apiModule.api.post)

const signIn = vi.fn()
function show(node: ReactNode, permissions: string[] = []) {
  const user = { id: 'me', email: 'a@b.example', full_name: 'A', role: 'X', permissions }
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Toaster>
        <AuthContext.Provider value={{ user, ready: true, can: (p) => permissions.includes(p), signIn, signOut: vi.fn() }}>
          <MemoryRouter><Routes><Route path="*" element={node} /></Routes></MemoryRouter>
        </AuthContext.Provider>
      </Toaster>
    </QueryClientProvider>,
  )
}
const page = <T,>(items: T[], total = items.length) => ({ items, total, page: 1, page_size: 25 })
const result: Result = {
  id: 'r1', trade_ref: 'TRD003', stock: 'TCS', status: 'MISMATCH', counterparty: 'Alpha', priority: 'HIGH', risk_score: 60,
  differences: [{ field: 'quantity', bank_value: '200', broker_value: '250' }],
  bank_snapshot: { quantity: '200', price: '3200', trade_value: '640000' },
  broker_snapshot: { quantity: '250', price: '3200', trade_value: '800000' },
  exposure: '160000', exposure_currency: 'INR', triggered_rules: ['quantity'], financial_flags: [],
  explanation: 'Broker quantity differs by 50 shares.', suggested_action: 'Check order slip.',
}

beforeEach(() => { vi.clearAllMocks() })

describe('money', () => {
  it('groups without converting to floating point', () => {
    expect(money('1431300', 'INR')).toBe('INR 14,31,300')
    expect(money('12345678901234567.0000000001')).toBe('12,34,56,78,90,12,34,567.0000000001')
    expect(money('1234567.5', 'USD')).toBe('USD 1,234,567.5')
    expect(money(null)).toBe('—')
  })
})

describe('login', () => {
  it('validates before calling the server, then signs in', async () => {
    show(<Login />)
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByText('Enter your email')).toBeVisible()
    expect(signIn).not.toHaveBeenCalled()
    await userEvent.type(screen.getByLabelText('Email'), 'ops@tradesure.example')
    await userEvent.type(screen.getByLabelText('Password'), 'secret')
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(signIn).toHaveBeenCalledWith('ops@tradesure.example', 'secret'))
  })
})

describe('results table', () => {
  beforeEach(() => get.mockImplementation(async (url: string) => (url === '/brokers' ? [{ name: 'Alpha' }] : page([result], 60)) as never))
  const lastParams = () => get.mock.calls.filter(([u]) => u.includes('/results')).at(-1)![1] as Record<string, unknown>

  it('filters, sorts, pages and expands', async () => {
    show(<ResultsTable batchId="b1" />)
    await screen.findByText('TRD003')
    expect(screen.getByText('INR 1,60,000')).toBeVisible()
    await userEvent.selectOptions(screen.getByLabelText('Priority'), 'HIGH')
    await waitFor(() => expect(lastParams().priority).toBe('HIGH'))
    await userEvent.click(await screen.findByRole('button', { name: /Exposure/ }))
    await waitFor(() => expect(lastParams().sort).toBe('exposure'))
    await userEvent.click(await screen.findByRole('button', { name: /Exposure/ }))
    await waitFor(() => expect(lastParams().order).toBe('desc'))
    await userEvent.click(await screen.findByRole('button', { name: 'Next' }))
    await waitFor(() => expect(lastParams().page).toBe(2))
    await userEvent.click(await screen.findByRole('button', { name: 'Toggle details' }))
    expect(screen.getByRole('table', { name: 'Side by side comparison' })).toBeVisible()
  })

  it('hides export from users without permission', async () => {
    show(<ResultsTable batchId="b1" />)
    await screen.findByText('TRD003')
    expect(screen.queryByRole('button', { name: 'Export Excel' })).toBeNull()
  })
})

describe('approvals', () => {
  const request = (requested_by: string) => ({ id: 'p1', case_id: 'c1', trade_ref: 'TRD003', priority: 'HIGH', kind: 'ACCEPT_EXCEPTION', reason: 'checked', status: 'PENDING', payload: {}, requested_by, requested_by_name: 'Ops', requested_at: '2026-12-24T00:00:00Z' })

  it('does not offer a decision on your own request', async () => {
    get.mockResolvedValue(page([request('me')]) as never)
    show(<Approvals />, ['approvals:decide'])
    expect(await screen.findByText('Your request')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  })

  it('sends the decision with a comment', async () => {
    get.mockResolvedValue(page([request('someone-else')]) as never)
    post.mockResolvedValue({} as never)
    show(<Approvals />, ['approvals:decide'])
    await userEvent.click(await screen.findByRole('button', { name: 'Approve' }))
    await userEvent.type(screen.getByLabelText('Comment'), 'verified slip')
    await userEvent.click(screen.getAllByRole('button', { name: 'Approve' }).at(-1)!)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/approvals/p1/approve', { comment: 'verified slip' }))
  })
})

describe('error states', () => {
  it('shows the server message and allows a retry', async () => {
    get.mockRejectedValue({ response: { status: 503, data: { error: { message: 'The database is unavailable.' } } } })
    show(<Exceptions />)
    expect(await screen.findByRole('alert')).toHaveTextContent('The database is unavailable.')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
  })
})
