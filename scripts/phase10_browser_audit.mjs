// Supplemental Windows-compatible audit against an ALREADY RUNNING isolated development stack.
// Does not reset data, start services, send email, or invoke external AI.
// Run: PHASE10_PASSWORD=<seeded synthetic password> node scripts/phase10_browser_audit.mjs
import { chromium, request } from '../frontend/node_modules/playwright-core/index.mjs'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import { resolve } from 'node:path'
import assert from 'node:assert/strict'

const web = process.env.PHASE10_WEB_URL ?? 'http://127.0.0.1:5173'
const api = process.env.PHASE10_API_URL ?? 'http://127.0.0.1:8000'
const password = process.env.PHASE10_PASSWORD
for (const base of [web, api]) assert.equal(new URL(base).hostname, '127.0.0.1', 'Audit requires loopback URLs')
assert.ok(password, 'Set PHASE10_PASSWORD for the isolated seeded database')
const output = process.env.PHASE10_OUTPUT_DIR
  ? pathToFileURL(resolve(process.env.PHASE10_OUTPUT_DIR) + '/') : new URL('../.data/phase10/', import.meta.url)
const evidence = process.env.PHASE10_EVIDENCE_DIR
  ? pathToFileURL(resolve(process.env.PHASE10_EVIDENCE_DIR) + '/') : new URL('../docs/phase-reports/phase10-evidence/', import.meta.url)
await mkdir(output, { recursive: true })
await mkdir(evidence, { recursive: true })
const checks = []
async function check(name, action) {
  try { await action(); checks.push({ name, status: 'PASS' }) }
  catch (error) { checks.push({ name, status: 'FAIL', error: String(error.message).slice(0, 700) }) }
}
const http = await request.newContext({ baseURL: api })
const session = await http.post('/api/v1/auth/login', { data: { email: 'admin@tradesure.example', password } })
assert.equal(session.status(), 200, 'Synthetic administrator login')
const headers = { Authorization: `Bearer ${(await session.json()).access_token}` }
async function post(path, data) {
  const response = await http.post(`/api/v1${path}`, { headers, data })
  assert.ok(response.ok(), `${path}: HTTP ${response.status()}`)
  return response.json()
}
const documents = []
for (const [name, kind] of [['inbound_broker.xlsx', 'BROKER_CONFIRMATION'], ['outbound_bank.xlsx', 'BANK_RECORD']]) {
  const buffer = await readFile(new URL(`../backend/tests/fixtures/${name}`, import.meta.url))
  const response = await http.post('/api/v1/documents/upload', {
    headers, multipart: { doc_type: kind, file: { name, mimeType: 'application/octet-stream', buffer } },
  })
  const body = await response.json()
  if (response.status() === 409) documents.push(body.error.details.document_id)
  else { assert.equal(response.status(), 201); assert.equal(body.status, 'EXTRACTED'); documents.push(body.id) }
}
const batch = await post('/reconciliation/batches', { name: 'Phase 10 browser audit', inbound_document_ids: documents.slice(0, 1), outbound_document_ids: documents.slice(1) })
const cases = await (await http.get('/api/v1/exceptions', { headers, params: { batch_id: batch.id } })).json()
const ticket = await post('/tickets', { case_id: cases.items[0].id })
await post('/ai/generate-email', { case_id: cases.items[0].id })
await post('/approvals', { case_id: cases.items[1].id, kind: 'ACCEPT_EXCEPTION', reason: 'Synthetic audit characterization only' })

const browser = await chromium.launch({ headless: true })
const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } })
const page = await context.newPage()
page.setDefaultTimeout(12_000)
const pageErrors = []
page.on('pageerror', (error) => pageErrors.push(error.message))
async function login(role) {
  await context.clearCookies()
  await page.goto(web)
  await page.getByLabel('Email', { exact: true }).fill(`${role}@tradesure.example`)
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await page.getByRole('heading', { level: 1, name: 'Dashboard', exact: true }).waitFor()
}
try {
  await check('UI login and dashboard', () => login('admin'))
  await check('Clean trade: UI upload, classification, reconciliation and result', async () => {
    await page.goto(web + '/upload')
    const header = 'Trade Ref,Trade Date,Settlement Date,Side,Stock,ISIN,Quantity,Price,Currency,Trade Value,Counterparty\n'
    const row = 'P10-UI-CLEAN,2026-12-23,2026-12-24,BUY,Synthetic,INE009A01021,200,1500,INR,300000,Fictional Broker\n'
    const suffix = Date.now()
    const files = [['broker', 'Trade confirmation'], ['bank', 'Bank trade record']].map(([side, heading]) => ({
      name: `phase10-${side}-${suffix}.csv`, mimeType: 'text/csv', buffer: Buffer.from(`${heading} ${suffix}\n${header}${row}`),
    }))
    await page.getByLabel('Choose files').setInputFiles(files)
    const history = page.locator('section', { hasText: 'Upload history' })
    for (const file of files) {
      const row = history.locator('tbody tr').filter({ hasText: file.name })
      await row.getByText('Extracted', { exact: true }).waitFor()
    }
    await page.getByRole('navigation', { name: 'Main', exact: true }).getByRole('link', { name: 'Reconciliation', exact: true }).click()
    await page.getByRole('heading', { level: 1, name: 'Reconciliation', exact: true }).waitFor()
    for (const file of files) await page.getByRole('checkbox', { name: new RegExp(file.name.replaceAll('.', '\\.')) }).check()
    await page.getByLabel('Run name', { exact: true }).fill(`Phase10 clean UI ${suffix}`)
    await page.getByRole('button', { name: 'Run reconciliation', exact: true }).click()
    await page.getByText('Completed', { exact: true }).waitFor()
    await page.locator('tbody').getByText('P10-UI-CLEAN', { exact: true }).waitFor()
    await page.locator('tbody').getByText('Matched', { exact: true }).waitFor()
  })
  const routes = [
    ['Dashboard', '/'], ['Document Upload', '/upload'], ['Documents', '/documents'],
    ['Document details', `/documents/${documents[0]}`], ['Trade Records', '/trades'],
    ['Reconciliation', '/reconciliation'], ['Exceptions', '/exceptions'],
    ['Exception details', `/exceptions/${cases.items[0].id}`], ['AI Investigation', '/ai'],
    ['Tickets', '/tickets'], ['Ticket details', `/tickets/${ticket.id}`], ['Email Drafts', '/emails'],
    ['Approvals', '/approvals'], ['Reports', '/reports'], ['Audit Logs', '/audit'],
    ['Broker Management', '/brokers'], ['User Management', '/users'], ['Settings', '/settings'],
  ]
  for (const [layout, width, height] of [['desktop', 1440, 1000], ['laptop', 1280, 800], ['mobile', 390, 844]]) {
    await page.setViewportSize({ width, height })
    for (const [name, path] of routes) {
      await check(`${layout}: ${name} loads after direct navigation / refresh`, async () => {
        await page.goto(web + path)
        await page.locator('h1').waitFor()
        await page.waitForLoadState('networkidle')
        assert.equal(await page.getByRole('alert').count(), 0, 'Unexpected page error alert')
        const dimensions = await page.evaluate(() => ({ document: document.documentElement.scrollWidth, viewport: innerWidth,
          elements: [...document.querySelectorAll('main *')].filter((element) => element.getBoundingClientRect().right > innerWidth + 1)
            .slice(0, 5).map((element) => ({ tag: element.tagName, class: element.className, width: element.getBoundingClientRect().width })) }))
        assert.ok(dimensions.document <= dimensions.viewport + 1, `Page overflows viewport horizontally: ${JSON.stringify(dimensions)}`)
      })
    }
    await page.goto(web + '/')
    await page.locator('h1').waitFor()
    await page.waitForLoadState('networkidle')
    await page.screenshot({ path: new URL(`dashboard-${layout}.png`, evidence).pathname.replace(/^\/(?=[A-Za-z]:)/, ''), fullPage: true })
    if (layout === 'mobile') await check('Mobile menu navigation', async () => {
      await page.getByRole('button', { name: 'Menu', exact: true }).click()
      await page.getByRole('navigation', { name: 'Main', exact: true }).getByRole('link', { name: 'Documents', exact: true }).click()
      await page.getByRole('heading', { level: 1, name: 'Documents', exact: true }).waitFor()
    })
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await check('Report CSV download', async () => {
    await page.goto(web + '/reports')
    const downloaded = page.waitForEvent('download')
    await page.getByRole('button', { name: 'Export CSV', exact: true }).first().click()
    assert.match((await downloaded).suggestedFilename(), /\.csv$/)
  })
  for (const role of ['operations', 'approver', 'auditor']) {
    await check(`${role}: login`, () => login(role))
    await check(`${role}: direct admin URL denied`, async () => {
      await page.goto(web + '/users')
      await page.getByRole('alert').filter({ hasText: 'You do not have access' }).waitFor()
    })
    await check(`${role}: refresh restores authorized document access`, async () => {
      await page.goto(web + '/documents')
      await page.getByRole('heading', { level: 1, name: 'Documents', exact: true }).waitFor()
      await page.reload()
      await page.getByRole('heading', { level: 1, name: 'Documents', exact: true }).waitFor()
    })
    if (role === 'auditor') await check('Auditor upload URL denied', async () => {
      await page.goto(web + '/upload')
      await page.getByRole('alert').filter({ hasText: 'You do not have access' }).waitFor()
    })
  }
  await check('No browser JavaScript errors', async () => assert.deepEqual(pageErrors, []))
} finally {
  await browser.close()
  await http.dispose()
  const summary = { passed: checks.filter((c) => c.status === 'PASS').length, failed: checks.filter((c) => c.status === 'FAIL').length, checks }
  await writeFile(new URL('browser-audit.json', output), JSON.stringify(summary, null, 2))
  console.log(JSON.stringify(summary, null, 2))
  if (summary.failed) process.exitCode = 1
}
