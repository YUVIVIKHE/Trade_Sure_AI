import { expect, test, type Page } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const fixture = (name: string) => fileURLToPath(new URL(`../../backend/tests/fixtures/${name}`, import.meta.url))
const PASSWORD = 'Sample-Passw0rd!'
const BROKER_REFS = ['TRD001', 'TRD002', 'TRD003', 'TRD004', 'TRD005', 'TRD006', 'TRD007', 'TRD008', 'TRD009', 'TRD009', 'TRD010', 'TRD012']

async function signIn(page: Page, role: string) {
  await page.goto('/')
  await page.getByLabel('Email').fill(`${role}@tradesure.example`)
  await page.getByLabel('Password').fill(PASSWORD)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByRole('navigation', { name: 'Main' })).toBeVisible()
}
const nav = (page: Page, name: string) => page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()
async function signOut(page: Page) {
  await page.getByRole('button', { name: 'Sign out' }).click()
  await expect(page.getByRole('button', { name: 'Sign in' })).toBeVisible()
}

test('scanned confirmation to approved exception and report', async ({ page }) => {
  const problems: string[] = []
  page.on('pageerror', (e) => problems.push(e.message))

  await signIn(page, 'operations')
  await nav(page, 'Document Upload')
  await page.getByLabel('Choose files').setInputFiles([fixture('inbound_broker_scanned.pdf'), fixture('outbound_bank.docx')])
  const history = page.locator('section', { hasText: 'Upload history' })
  await expect(history.locator('tbody').getByText('Extracted', { exact: true })).toHaveCount(2)

  // review the OCR result: everything flagged must be checked by a person
  await history.getByRole('link', { name: 'inbound_broker_scanned.pdf' }).click()
  const rows = page.locator('section', { hasText: 'Extracted records' }).locator('tbody tr')
  await expect(rows).toHaveCount(12)
  await page.screenshot({ path: 'e2e-results/extraction-review.png', fullPage: true })
  let reviewed = 0
  for (let i = 0; i < 12; i++) {
    const row = rows.nth(i)
    if (!(await row.getByText('Needs review').count())) continue
    await row.getByRole('button', { name: 'Review' }).click()
    const dialog = page.getByRole('dialog')
    await dialog.getByLabel('Trade ref').first().fill(BROKER_REFS[i])
    await dialog.getByLabel('Reason').fill('Checked against the scanned page')
    await dialog.getByRole('button', { name: 'Save as verified' }).click()
    await expect(dialog).toBeHidden()
    await expect(row.getByText('Needs review')).toHaveCount(0)
    reviewed++
  }
  expect(reviewed).toBeGreaterThan(0)

  await nav(page, 'Reconciliation')
  await page.getByRole('group', { name: /Inbound/ }).getByRole('checkbox').check()
  await page.getByRole('group', { name: /Outbound/ }).getByRole('checkbox').check()
  await page.getByLabel('Run name').fill('Acceptance run')
  await page.getByRole('button', { name: 'Run reconciliation' }).click()
  await expect(page.getByText('INR 14,31,300')).toBeVisible()
  await expect(page.getByText('13 items')).toBeVisible()
  await page.screenshot({ path: 'e2e-results/reconciliation.png', fullPage: true })

  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export Excel' }).click()
  expect((await download).suggestedFilename()).toMatch(/\.xlsx$/)

  // investigate TRD003: assign, ticket, email, approval
  await page.getByRole('link', { name: 'TRD003' }).click()
  await expect(page.getByText('Broker quantity differs by 50 shares.').first()).toBeVisible()
  await page.getByLabel('Assigned staff').selectOption({ label: 'Demo Operations' })
  await expect(page.getByText('Assigned to Demo Operations')).toBeVisible()
  await page.getByRole('button', { name: 'Create ticket' }).click()
  await expect(page.getByRole('link', { name: 'TKT-00001' })).toBeVisible()
  await page.getByRole('button', { name: 'New draft' }).click()
  const message = page.getByLabel('Message')
  await expect(message).toHaveValue(/our record 200; your confirmation 250/)
  await message.fill((await message.inputValue()) + '\nPlease reply today.')
  await page.getByRole('button', { name: 'Save draft' }).click()
  await expect(page.getByText('Draft saved')).toBeVisible()
  await page.getByRole('button', { name: 'Request approval' }).click()
  await page.getByRole('dialog').getByLabel('Reason and evidence').fill('Order slip confirms broker quantity')
  await page.getByRole('button', { name: 'Send for approval' }).click()
  await expect(page.getByText('Waiting for an approver.')).toBeVisible()
  await page.screenshot({ path: 'e2e-results/exception.png', fullPage: true })

  await signOut(page)
  await signIn(page, 'approver')
  await nav(page, 'Approvals')
  await page.getByRole('button', { name: 'Approve', exact: true }).click()
  await page.getByRole('dialog').getByLabel('Comment').fill('Evidence checked')
  await page.getByRole('dialog').getByRole('button', { name: 'Approve', exact: true }).click()
  await expect(page.getByText('Nothing here.')).toBeVisible()

  await signOut(page)
  await signIn(page, 'auditor')
  await expect(page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Document Upload' })).toHaveCount(0)
  await nav(page, 'Audit Logs')
  await expect(page.getByText('approval.approved')).toBeVisible()
  await nav(page, 'Dashboard')
  await expect(page.getByText('INR 14,31,300')).toBeVisible()
  await page.screenshot({ path: 'e2e-results/dashboard.png', fullPage: true })

  // every screen renders without a runtime error
  for (const name of ['Documents', 'Reconciliation', 'Trade Records', 'Exceptions', 'AI Investigation', 'Tickets', 'Email Drafts', 'Approvals', 'Reports', 'Settings']) {
    await nav(page, name)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    await expect(page.getByRole('alert')).toHaveCount(0)
  }
  expect(problems).toEqual([])
})

test('administrator screens and a phone-sized layout', async ({ page }) => {
  await signIn(page, 'admin')
  await nav(page, 'Broker Management')
  await page.getByRole('button', { name: 'Add broker' }).click()
  await page.getByRole('dialog').getByLabel('Name').fill('Second Broker')
  await page.getByRole('button', { name: 'Save' }).click()
  await expect(page.getByRole('cell', { name: 'Second Broker' })).toBeVisible()
  await nav(page, 'User Management')
  await page.getByRole('button', { name: 'Add user' }).click()
  const dialog = page.getByRole('dialog')
  await dialog.getByLabel('Full name').fill('New Person')
  await dialog.getByLabel('Email').fill('new.person@tradesure.example')
  await dialog.getByLabel('Temporary password').fill(PASSWORD)
  await dialog.getByRole('button', { name: 'Create' }).click()
  await expect(page.getByRole('cell', { name: 'New Person' })).toBeVisible()
  await page.reload() // the session survives a reload through the refresh cookie
  await expect(page.getByRole('heading', { name: 'User Management' })).toBeVisible()

  await page.setViewportSize({ width: 390, height: 800 })
  await page.getByRole('button', { name: 'Menu' }).click()
  await nav(page, 'Dashboard')
  await expect(page.getByRole('heading', { name: 'Dashboard' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.screenshot({ path: 'e2e-results/phone.png' })
})

test('an administrator clears the data', async ({ page }) => {
  await signIn(page, 'admin')
  await nav(page, 'Settings')
  await page.getByRole('button', { name: 'Clear all data…' }).click()
  const confirm = page.getByRole('button', { name: 'Delete everything' })
  await expect(confirm).toBeDisabled()
  await page.getByLabel('Type RESET to confirm').fill('RESET')
  await confirm.click()
  await expect(page.getByText('All data cleared')).toBeVisible()
  await nav(page, 'Documents')
  await expect(page.getByText('No documents yet.')).toBeVisible()
  await nav(page, 'Dashboard')
  await expect(page.getByText('No reconciliation yet', { exact: true })).toBeVisible()
})
