import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Toaster } from '../components/ui'
import LiveActivity from '../components/LiveActivity'
import * as apiModule from '../lib/api'
import { AuthContext } from '../lib/auth'
import { money } from '../lib/format'
import Login from '../pages/Login'
import { DocumentDetail } from '../pages/Documents'
import { ResultsTable, type Result } from '../pages/Reconciliation'
import { Approvals, Exceptions, KnowledgeCenter } from '../pages/Workflow'

vi.mock('../lib/api', async (original) => ({
  ...(await original<typeof apiModule>()),
  get: vi.fn(),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn() },
}))
const get = vi.mocked(apiModule.get)
const post = vi.mocked(apiModule.api.post)

const signIn = vi.fn()
function show(node: ReactNode, permissions: string[] = []) {
  const user = { id: 'me', email: 'a@b.example', full_name: 'A', role: 'X', active_role: 'TRADE_OPERATIONS', roles: [{ name: 'TRADE_OPERATIONS', label: 'Trade Operations Analyst' }], permissions }
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Toaster>
        <AuthContext.Provider value={{ user, ready: true, selectionRequired: false, can: (p) => permissions.includes(p), signIn, selectRole: vi.fn(), signOut: vi.fn() }}>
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

describe('live activity', () => {
  it('shows persisted case events and exposes a compact mobile toggle', async () => {
    get.mockResolvedValue({ items: [{ id: 'e1', case_id: 'case-1', document_id: null, batch_id: null, actor_id: null, actor_name: 'System', stage: 'MATCHING', event_type: 'MATCHING_COMPLETED', status: 'DONE', message: 'Trade TRD001 matched', related_type: 'result', related_id: 'r1', attempt: null, details: {}, at: '2026-12-27T10:00:00Z' }] } as never)
    const view = show(<LiveActivity />)
    expect(view.container.querySelector('.lg\\:block')).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: /Live activity/ }))
    expect(await screen.findByText('Trade TRD001 matched')).toBeVisible()
    expect(get).toHaveBeenCalledWith('/activity', {})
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

describe('knowledge center', () => {
  it('opens a cited source even when the library category filter hides it', async () => {
    const doc = { id: 'policy-1', family_id: '', document_code: 'DEMO-PRICE-01', version: 1,
      title: 'Fictional execution price discrepancy review', category: 'RECONCILIATION_RULES',
      filename: 'price.txt', description: '', issuer: 'Fictional Demo', source_reference: 'demo://price',
      effective_from: null, effective_to: null, status: 'APPROVED', review_status: 'APPROVED',
      approval_status: 'APPROVED', indexing_mode: 'KEYWORD_FALLBACK', chunk_count: 1,
      embedding_count: 0, uploaded_at: null, approved_at: null }
    get.mockImplementation(async (url: string) => {
      if (url === '/knowledge/embedding-status') return { available: false, model_id: 'local-only' } as never
      if (url === '/knowledge/search') return { mode: 'KEYWORD_FALLBACK', semantic_available: false,
        items: [{ document_id: doc.id, document_code: doc.document_code, title: doc.title,
          category: doc.category, issuer: doc.issuer, document_version: 1, document_status: 'APPROVED',
          chunk_id: 'chunk-1', source_location: 'paragraph 1', heading: '', excerpt: 'Corrected written confirmation.',
          effective_from: null, effective_to: null, retrieval_methods: ['keyword'],
          retrieval_mode: 'KEYWORD_FALLBACK', relevance_score: 0.1 }], insufficient_evidence: false,
        message: null, conflicts: [] } as never
      if (url === '/knowledge') {
        const params = get.mock.calls.at(-1)?.[1] as { category?: string } | undefined
        return (params?.category ? [] : [doc]) as never
      }
      if (url === `/knowledge/${doc.id}/versions`) return [doc] as never
      if (url === `/knowledge/${doc.id}`) return { ...doc,
        chunks: [{ id: 'chunk-1', position: 0, source_location: 'paragraph 1', heading: '', text: 'Corrected written confirmation.' }] } as never
      return [] as never
    })
    show(<KnowledgeCenter />, ['knowledge:manage', 'knowledge:approve'])
    await userEvent.type(screen.getByLabelText('Search policy and operational guidance'), 'price discrepancy')
    await userEvent.click(await screen.findByRole('button', { name: doc.title }))
    expect(await screen.findByText('Version history')).toBeVisible()
    expect(await screen.findAllByText('Corrected written confirmation.')).toHaveLength(2)
  })
})

describe('error states', () => {
  it('shows a failed PDF preview instead of loading forever', async () => {
    get.mockResolvedValue({ id: 'doc', filename: 'synthetic.pdf', extension: 'pdf', status: 'EXTRACTED',
      doc_type: 'BANK_RECORD', warnings: [], trades: [], stages: [], uploaded_at: '2026-12-23T00:00:00Z' } as never)
    vi.mocked(apiModule.api.get).mockRejectedValue({ response: { status: 503 } })
    show(<DocumentDetail />)
    await userEvent.click(await screen.findByRole('button', { name: 'Preview' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Request failed (503)')
    expect(screen.queryByText('Loading preview…')).toBeNull()
  })

  it('shows the server message and allows a retry', async () => {
    get.mockRejectedValue({ response: { status: 503, data: { error: { message: 'The database is unavailable.' } } } })
    show(<Exceptions />)
    expect(await screen.findByRole('alert')).toHaveTextContent('The database is unavailable.')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeVisible()
  })
})
