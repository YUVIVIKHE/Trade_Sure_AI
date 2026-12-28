import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { ReactNode } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Toaster } from '../components/ui'
import Layout from '../components/Layout'
import * as apiModule from '../lib/api'
import { AuthContext } from '../lib/auth'
import { BulkJobsPage, HistoryPage } from '../pages/Analytics'
import { BrokerCommsPage } from '../pages/BrokerComms'
import { RiskPage, SettlementPage } from '../pages/Intelligence'
import { Reconciliation } from '../pages/Reconciliation'
import { AiHome } from '../pages/Workflow'

vi.mock('../lib/api', async (original) => ({
  ...(await original<typeof apiModule>()),
  get: vi.fn(),
  api: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), put: vi.fn(), delete: vi.fn() },
}))

const get = vi.mocked(apiModule.get)
const post = vi.mocked(apiModule.api.post)
const put = vi.mocked(apiModule.api.put)

function show(node: ReactNode, permissions: string[] = []) {
  const user = {
    id: 'me',
    email: 'ops@example.com',
    full_name: 'Ops User',
    role: 'OPERATIONS',
    active_role: 'SUPERVISOR',
    roles: [{ name: 'SUPERVISOR', label: 'Supervisor' }],
    permissions,
  }
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <Toaster>
        <AuthContext.Provider value={{
          user,
          ready: true,
          selectionRequired: false,
          can: (p) => permissions.includes(p),
          signIn: vi.fn(),
          selectRole: vi.fn(),
          signOut: vi.fn(),
        }}>
          <MemoryRouter><Routes><Route path="*" element={node} /></Routes></MemoryRouter>
        </AuthContext.Provider>
      </Toaster>
    </QueryClientProvider>,
  )
}

const page = <T,>(items: T[], total = items.length) => ({ items, total, page: 1, page_size: 25 })

beforeEach(() => { vi.clearAllMocks() })

describe('Phase 16 SettlementPage', () => {
  it('enforces maker-checker by hiding Approve on own draft SSI and allowing Approve on peer draft', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/settlement/summary') {
        return {
          batch_id: null,
          total_results: 2,
          readiness: { READY: 1, BLOCKED: 1, UNASSESSED: 0 },
          zero_difference_but_blocked: 1,
          actual_settled_count: 0,
          blocker_breakdown: [{ code: 'SSI_EXPIRED', count: 1 }],
          no_real_settlement_note: 'No real transfer.',
        } as never
      }
      if (url === '/settlement/instructions') {
        return [
          { id: 's-own', family_id: 'f1', version: 1, counterparty: 'OwnBroker', currency: 'INR', market: 'NSE', security_isin: null, account_number: '111', beneficiary_name: 'Own', bic_swift: '', depository: '', settlement_cycle_days: 1, effective_from: '2026-01-01', effective_to: null, status: 'DRAFT', notes: '', created_by: 'me', approved_by: null, created_at: '2026-01-01T00:00:00Z' },
          { id: 's-peer', family_id: 'f2', version: 1, counterparty: 'PeerBroker', currency: 'INR', market: 'NSE', security_isin: null, account_number: '222', beneficiary_name: 'Peer', bic_swift: '', depository: '', settlement_cycle_days: 1, effective_from: '2026-01-01', effective_to: null, status: 'DRAFT', notes: '', created_by: 'other', approved_by: null, created_at: '2026-01-01T00:00:00Z' },
        ] as never
      }
      return [] as never
    })
    post.mockResolvedValue({} as never)

    show(<SettlementPage />, ['exceptions:read', 'reports:read', 'approvals:decide'])
    expect(await screen.findByText(/Ssi expired/i)).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'SSIs' }))
    expect(await screen.findByText('Your draft')).toBeVisible()
    const approveButtons = screen.getAllByRole('button', { name: 'Approve' })
    expect(approveButtons).toHaveLength(1)
    await userEvent.click(approveButtons[0])
    await userEvent.type(screen.getByLabelText('Approval comment'), 'verified instruction')
    await userEvent.click(screen.getAllByRole('button', { name: 'Approve' }).at(-1)!)
    await waitFor(() => expect(post).toHaveBeenCalledWith('/settlement/instructions/s-peer/approve', { comment: 'verified instruction' }))
  })
})

describe('Phase 16 RiskPage', () => {
  it('expands explainable factor breakdown and saves updated config', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/risk/summary') {
        return {
          batch_id: null, total_results: 1, unassessed: 0,
          bands: { LOW: 0, MEDIUM: 0, HIGH: 1, CRITICAL: 0 },
          average_score: 62, settlement_blocked_count: 1, failed_reverification_cases: 0, top_risks: [],
        } as never
      }
      if (url === '/risk/cases') {
        return page([{
          id: 'ra1', result_id: 'r1', case_id: 'c1', trade_ref: 'TRD-900', counterparty: 'Alpha',
          result_status: 'MATCHED', score: 62, band: 'HIGH', exposure: '0', exposure_currency: 'INR',
          settlement_blocked: true, failed_reverifications: 0, deadline_date: '2026-12-30',
          case_age_hours: 12, config_version: 1, evaluated_at: '2026-12-28T00:00:00Z',
          factors: [{ code: 'SETTLEMENT_READINESS', label: 'Settlement readiness', points: 18, max_points: 18, value: 'BLOCKED', explanation: 'SSI expired.' }],
        }]) as never
      }
      if (url === '/risk/config') {
        return { id: 'cfg1', version: 1, config: { medium_threshold: 25, high_threshold: 50, critical_threshold: 75 }, note: 'default', created_at: '2026-12-28T00:00:00Z' } as never
      }
      return [] as never
    })
    put.mockResolvedValue({} as never)

    show(<RiskPage />, ['exceptions:read', 'reports:read', 'rules:manage'])
    await screen.findByText('TRD-900')
    await userEvent.click(screen.getByRole('button', { name: 'Toggle details' }))
    expect(await screen.findByText('SSI expired.')).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Scoring config' }))
    await userEvent.type(await screen.findByLabelText('Change note'), 'raise threshold')
    await userEvent.click(screen.getByRole('button', { name: 'Save new version' }))
    await waitFor(() => expect(put).toHaveBeenCalledWith('/risk/config', {
      config: { medium_threshold: 25, high_threshold: 50, critical_threshold: 75 },
      note: 'raise threshold',
    }))
  })
})

describe('Phase 16 AiHome provider status', () => {
  it('shows live Gemini status instead of hard-coded LOCAL_RULES', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/knowledge') return [] as never
      if (url === '/exceptions') return page([]) as never
      if (url === '/ai/provider-status') {
        return {
          provider: 'gemini',
          agent_mode: 'live',
          live_agents_enabled: true,
          key_configured: true,
          model: 'gemini-3.5-flash-lite',
          embedding_status: { available: false, model_id: 'sentence-transformers-local' },
        } as never
      }
      return [] as never
    })

    show(<AiHome />, ['exceptions:read'])
    expect(await screen.findByText(/LIVE · GEMINI \(gemini-3.5-flash-lite\)/)).toBeVisible()
    expect(screen.getByText(/Keyword fallback/)).toBeVisible()
  })
})

describe('Phase 17 BrokerCommsPage', () => {
  it('hides self-approval on own outbound request and supports sandbox inbound submission', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/broker-comms/status') {
        return { email_mode: 'sandbox', smtp_configured: false, imap_configured: false, allowed_domains: ['broker.example'], max_attachment_mb: 10, max_retries: 3 } as never
      }
      if (url === '/broker-comms/messages') {
        return page([{
          id: 'm1', direction: 'OUTBOUND', channel: 'SANDBOX', case_id: 'c1', result_id: 'r1',
          message_id: '<m1@local>', in_reply_to: null, thread_key: 't1',
          from_address: 'ops@local', to_address: 'desk@broker.example', subject: 'Query TRD-100',
          body: 'Please verify qty', attachments: [], status: 'PENDING_APPROVAL',
          correlation_status: 'NOT_APPLICABLE', correlation_notes: '',
          approval_requested_by: 'me', approved_by: null, decision_comment: null,
          attempts: 0, max_attempts: 3, last_error: null, sent_at: null, received_at: null, created_at: '2026-12-28T00:00:00Z',
        }]) as never
      }
      return [] as never
    })
    post.mockResolvedValue({} as never)

    show(<BrokerCommsPage />, ['exceptions:read', 'emails:write', 'approvals:decide'])
    expect(await screen.findByText('Sandbox')).toBeVisible()
    await userEvent.click(await screen.findByRole('button', { name: 'Query TRD-100' }))
    expect(await screen.findByText(/Your approval request/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Approve outbound' })).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))

    await userEvent.click(screen.getByRole('button', { name: 'Sandbox / .eml ingest' }))
    await userEvent.type(screen.getByLabelText('From address'), 'desk@broker.example')
    await userEvent.type(screen.getByLabelText('Subject'), 'Re: Query TRD-100')
    await userEvent.click(screen.getByRole('button', { name: 'Ingest sandbox email' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/broker-comms/inbound/sandbox', expect.objectContaining({
      from_address: 'desk@broker.example',
      subject: 'Re: Query TRD-100',
    })))
  })
})

describe('Phase 18 BulkJobsPage, HistoryPage & GROUPED toggle', () => {
  it('renders bulk job progress and triggers recover-stale', async () => {
    get.mockResolvedValue(page([{
      id: 'j1', name: 'Morning Pack', status: 'PARTIAL_FAILED', total_files: 2, processed_files: 2,
      succeeded_files: 1, failed_files: 1, duplicate_files: 0,
      items: [{ filename: 'a.csv', doc_type: 'BROKER_CONFIRMATION', status: 'EXTRACTED', document_id: 'd1' }],
      batch_id: 'b1', auto_reconcile: true, matching_mode: 'GROUPED', attempts: 1, max_attempts: 3,
      progress_pct: 100, error: null, created_at: '2026-12-28T00:00:00Z', started_at: null, completed_at: null,
    }]) as never)
    post.mockResolvedValue({ recovered: 1 } as never)

    show(<BulkJobsPage />, ['exceptions:read', 'documents:write', 'recon:run'])
    expect(await screen.findByText('Morning Pack')).toBeVisible()
    expect(screen.getByText('Grouped')).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: 'Recover stale' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith('/batches/jobs/recover-stale'))
  })

  it('clearly labels historical resolutions as supporting evidence only', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/intelligence/summary') {
        return {
          window_days: 90, total_trades: 10, total_exceptions: 2, overall_exception_rate_pct: 20, broker_count: 1,
          brokers: [{ broker: 'Alpha', total_trades: 10, matched: 8, exceptions: 2, exception_rate_pct: 20, open_cases: 1, high_priority_open: 1, settlement_blocked_count: 1, failed_reverifications: 0, avg_open_age_hours: 10, avg_resolution_hours: 4.5, median_resolution_hours: 4.5, recurring_categories: [{ category: 'MISMATCH', count: 2 }], recurring_fields: [{ field: 'price', count: 2 }] }],
          top_categories: [{ category: 'MISMATCH', count: 2 }],
          top_fields: [{ field: 'price', count: 2 }],
          supporting_evidence_only_note: 'Derived strictly from stored operational records.',
        } as never
      }
      if (url.includes('/similar-resolutions')) {
        return {
          target_result_id: 'r1', target_case_id: 'c1', supporting_evidence_only: true, automatic_proof: false,
          notice: 'Historical resolutions are supporting context only and never prove or auto-resolve the current trade.',
          items: [{ case_id: 'c0', result_id: 'r0', trade_ref: 'TRD-OLD', counterparty: 'Alpha', status: 'RESOLVED', mismatched_fields: ['price'], resolution_notes: 'Confirmed amendment', similarity_score: 5, match_reasons: ['same status (MISMATCH)'], reverification_state: 'RECONCILED' }],
        } as never
      }
      return [] as never
    })

    show(<HistoryPage />, ['reports:read', 'exceptions:read'])
    expect(await screen.findByText(/Supporting evidence only:/)).toBeVisible()
    expect(await screen.findByText('Alpha')).toBeVisible()
    await userEvent.type(screen.getByLabelText('Exception Case ID'), 'c1')
    await userEvent.click(screen.getByRole('button', { name: 'Find similar' }))
    expect(await screen.findByText('TRD-OLD')).toBeVisible()
    expect(screen.getByText(/never prove or auto-resolve/)).toBeVisible()
  })

  it('sends matching_mode GROUPED when toggled on Reconciliation', async () => {
    get.mockImplementation(async (url: string) => {
      if (url === '/documents') return page([{ id: 'd1', filename: 'file.csv', uploaded_at: '2026-12-28T00:00:00Z' }]) as never
      if (url === '/reconciliation/batches') return page([]) as never
      return [] as never
    })
    post.mockResolvedValue({ data: { id: 'b-new' } } as never)

    show(<Reconciliation />, ['recon:run', 'exceptions:read'])
    let checkboxes: HTMLElement[] = []
    await waitFor(() => {
      checkboxes = screen.getAllByRole('checkbox')
      expect(checkboxes).toHaveLength(2)
    })
    await userEvent.click(checkboxes[0])
    await userEvent.click(checkboxes[1])
    await userEvent.selectOptions(screen.getByLabelText('Matching mode'), 'GROUPED')
    await userEvent.click(screen.getByRole('button', { name: 'Run reconciliation' }))
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      '/reconciliation/batches',
      expect.objectContaining({ matching_mode: 'GROUPED' }),
      expect.anything(),
    ))
  })
})

describe('Role-tailored sidebar navigation', () => {
  const showRole = (active_role: string, permissions: string[]) => {
    const user = {
      id: 'u1', email: 'u@example.com', full_name: 'Role User', role: active_role,
      active_role, roles: [{ name: active_role, label: active_role }], permissions,
    }
    return render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <Toaster>
          <AuthContext.Provider value={{
            user, ready: true, selectionRequired: false,
            can: (p) => permissions.includes(p),
            signIn: vi.fn(), selectRole: vi.fn(), signOut: vi.fn(),
          }}>
            <MemoryRouter><Routes><Route element={<Layout />}><Route index element={<p>home</p>} /></Route></Routes></MemoryRouter>
          </AuthContext.Provider>
        </Toaster>
      </QueryClientProvider>,
    )
  }

  it('shows focused approval queue for SUPERVISOR', () => {
    showRole('SUPERVISOR', ['documents:read', 'exceptions:read', 'approvals:decide', 'reports:read', 'reports:export', 'knowledge:approve'])
    expect(screen.getByRole('link', { name: 'Approvals' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Settlement Validation' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Broker Comms' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Bulk Import Jobs' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Email Drafts' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'AI Investigation' })).toBeNull()
  })

  it('shows audit and read-only oversight for AUDITOR', () => {
    showRole('AUDITOR', ['documents:read', 'exceptions:read', 'audit:read', 'reports:read', 'reports:export'])
    expect(screen.getByRole('link', { name: 'Audit Logs' })).toBeVisible()
    expect(screen.getByRole('link', { name: 'Trade Passports' })).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Approvals' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Tickets' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Document Upload' })).toBeNull()
  })
})
