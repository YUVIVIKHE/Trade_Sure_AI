// Real local browser workflow using only the isolated phase10_1_e2e database.
import { chromium } from '../frontend/node_modules/playwright/index.mjs'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import assert from 'node:assert/strict'

const web = process.env.PHASE13_WEB_URL ?? 'http://127.0.0.1:5174'
const email = process.env.PHASE13_BROWSER_EMAIL ?? 'operations@tradesure.example'
const password = process.env.PHASE13_BROWSER_PASSWORD
const out = resolve('docs/screens/phase13_1')
const root = process.cwd()
const broker = resolve(root, '.data/phase13_1-fixtures/broker-reviewed.csv')
const oms = resolve(root, '.data/phase13_1-fixtures/oms-reviewed.csv')
assert.equal(new URL(web).hostname, '127.0.0.1', 'Browser must target loopback only')
assert.ok(password, 'Set a synthetic demo password in this process')
await mkdir(out, { recursive: true })

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
const events = []
page.on('pageerror', (e) => errors.push(e.message))
page.on('response', (r) => { if (r.status() >= 500) errors.push(`${r.status()} ${r.url()}`) })

try {
  await page.goto(web)
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('heading', { name: 'Choose your workspace' }).waitFor()
  await page.screenshot({ path: resolve(out, 'role-selection-1440.png'), fullPage: true })
  await page.getByRole('button', { name: /Trade Operations Analyst/ }).click()
  await page.getByRole('navigation', { name: 'Main' }).waitFor()

  const nav = (name) => page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name, exact: true }).click()
  await nav('Document Upload')
  const brokerName = 'broker-reviewed.csv'
  const omsName = 'oms-reviewed.csv'
  if (!(await page.getByRole('row').filter({ hasText: brokerName }).count())) {
    await page.getByRole('radio', { name: /Broker confirmation/ }).check()
    await page.getByLabel('Choose files').setInputFiles(broker)
    await page.getByText(brokerName, { exact: true }).first().waitFor()
  }
  if (!(await page.getByRole('row').filter({ hasText: omsName }).count())) {
    await page.getByRole('radio', { name: /Bank trade record/ }).check()
    await page.getByLabel('Choose files').setInputFiles(oms)
    await page.getByText(omsName, { exact: true }).first().waitFor()
  }
  await page.getByText(brokerName, { exact: true }).first().waitFor()
  await page.getByText(omsName, { exact: true }).first().waitFor()
  await page.screenshot({ path: resolve(out, 'documents-extracted-1440.png'), fullPage: true })

  const reviewDocument = async (filename, expectedPrice) => {
    await page.getByRole('link', { name: filename, exact: true }).last().click()
    const tradeRow = page.getByRole('row').filter({ hasText: 'TSP13-200B' })
    await tradeRow.getByRole('button', { name: 'Review' }).click()
    const dialog = page.getByRole('dialog')
    assert.equal(await dialog.getByLabel('Quantity').inputValue(), '200')
    assert.match(await dialog.getByLabel('Price').inputValue(), new RegExp(`^${expectedPrice}`))
    await dialog.getByLabel('Reason').fill('Verified synthetic extraction against the attached source row.')
    await dialog.getByRole('button', { name: 'Save as verified' }).click()
    await dialog.waitFor({ state: 'detached' })
    await tradeRow.getByText('Valid', { exact: true }).waitFor()
    await page.goBack()
    await page.getByRole('heading', { name: 'Document Upload' }).waitFor()
  }
  await reviewDocument(brokerName, '1505')
  await reviewDocument(omsName, '1500')
  await page.screenshot({ path: resolve(out, 'documents-reviewed-1440.png'), fullPage: true })

  await nav('Reconciliation')
  if (!(await page.getByRole('link', { name: 'TSP13-200B' }).count())) {
    await page.getByLabel('Run name').fill('Phase 13.1 fictional INR 1,000 case')
    const pickers = page.locator('fieldset')
    await pickers.nth(0).getByText(brokerName, { exact: true }).click()
    await pickers.nth(1).getByText(omsName, { exact: true }).click()
    await page.getByRole('button', { name: 'Run reconciliation' }).click()
  }
  await page.getByRole('link', { name: 'TSP13-200B' }).waitFor({ timeout: 30_000 })
  const resultRow = page.getByRole('row').filter({ hasText: 'TSP13-200B' }).first()
  await resultRow.waitFor()
  const resultText = (await resultRow.innerText()).replace(/\s+/g, ' ')
  assert.match(resultText, /1,000/, `Visible result row omitted INR 1,000 exposure: ${resultText}`)
  await page.screenshot({ path: resolve(out, 'deterministic-discrepancy-1440.png'), fullPage: true })

  await nav('Exceptions')
  await page.getByRole('link', { name: 'TSP13-200B' }).first().click()
  await page.getByRole('heading', { name: 'Seven-agent investigation' }).waitFor()
  await page.screenshot({ path: resolve(out, 'investigation-overview-1440.png'), fullPage: true })
  const startInvestigation = page.getByRole('button', { name: 'Start investigation' })
  if (await startInvestigation.count()) await startInvestigation.click()
  await page.getByText('LOCAL RULES', { exact: false }).first().waitFor({ timeout: 30_000 })
  await page.getByText('Resolution recommendation', { exact: true }).waitFor()
  await page.getByText('INR 1,000', { exact: false }).first().waitFor()
  const aiCard = page.locator('section').filter({ has: page.getByRole('heading', { name: 'Seven-agent investigation' }) }).first()
  await aiCard.waitFor()
  await page.screenshot({ path: resolve(out, 'agent-results-1440.png'), fullPage: true })
  await page.screenshot({ path: resolve(out, 'agent-evidence-1440.png'), fullPage: true })

  const activity = page.locator('aside[aria-label="Live workflow activity"]')
  await activity.waitFor()
  await activity.getByText(/INVESTIGATION_STARTED|investigation started/i).first().waitFor({ timeout: 10_000 }).catch(() => {})
  const activityText = await activity.innerText()
  events.push(activityText)
  assert.match(activityText, /AGENT_TOOL_CALLED|read-only tool|investigation/i)
  await page.screenshot({ path: resolve(out, 'live-activity-1440.png'), fullPage: true })

  assert.match(await aiCard.innerText(), /LOCAL_RULES|Local rules/i)
  assert.match(await aiCard.innerText(), /policy|missing/i)
  await page.screenshot({ path: resolve(out, 'missing-policy-evidence-1440.png'), fullPage: true })
  await page.reload()
  await page.getByRole('heading', { name: 'Seven-agent investigation' }).waitFor()
  await page.screenshot({ path: resolve(out, 'investigation-history-1440.png'), fullPage: true })

  await page.setViewportSize({ width: 1024, height: 800 })
  await page.reload()
  await page.getByRole('heading', { name: 'Seven-agent investigation' }).waitFor()
  await page.screenshot({ path: resolve(out, 'investigation-laptop-1024.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.reload()
  await page.getByRole('heading', { name: 'Seven-agent investigation' }).waitFor()
  const width = await page.evaluate(() => document.documentElement.scrollWidth)
  assert.ok(width <= 391, `Mobile horizontal overflow: ${width}px`)
  await page.screenshot({ path: resolve(out, 'investigation-mobile-390.png'), fullPage: true })
  assert.deepEqual(errors, [], `Browser errors: ${errors.join('; ')}`)

  const result = { status: 'PASS', web, trade_ref: 'TSP13-200B', quantity: '200', oms_price: '1500',
    broker_price: '1505', expected_exposure: 'INR 1000', errors, live_activity_observed: true,
    visible_reconciliation_row: resultText,
    screenshots: ['role-selection-1440.png', 'documents-extracted-1440.png', 'documents-reviewed-1440.png',
      'deterministic-discrepancy-1440.png', 'investigation-overview-1440.png',
      'agent-results-1440.png', 'agent-evidence-1440.png', 'live-activity-1440.png',
      'missing-policy-evidence-1440.png', 'investigation-history-1440.png',
      'investigation-laptop-1024.png', 'investigation-mobile-390.png'] }
  await writeFile(resolve(out, 'browser-results.json'), JSON.stringify(result, null, 2) + '\n')
  console.log(JSON.stringify(result))
} finally {
  await browser.close()
}
