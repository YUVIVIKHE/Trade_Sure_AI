// Local, fictional Phase 14 knowledge-center browser verification.
import { chromium } from '../frontend/node_modules/playwright/index.mjs'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import assert from 'node:assert/strict'

const web = process.env.PHASE14_WEB_URL ?? 'http://127.0.0.1:5174'
const email = process.env.PHASE14_BROWSER_EMAIL ?? 'admin@tradesure.example'
const password = process.env.PHASE14_BROWSER_PASSWORD
const out = resolve('docs/screens/phase14')
assert.equal(new URL(web).hostname, '127.0.0.1', 'Browser target must be loopback')
assert.ok(password, 'Set the existing synthetic demo account password in this process')
await mkdir(out, { recursive: true })

const browser = await chromium.launch({ headless: true })
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
const errors = []
const responses = []
page.on('pageerror', (error) => errors.push(error.message))
page.on('response', (response) => {
  if (response.url().includes('/api/v1/knowledge')) responses.push({ status: response.status(), url: response.url() })
  if (response.status() >= 500) errors.push(`${response.status()} ${response.url()}`)
})
try {
  await page.goto(web)
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('heading', { name: 'Choose your workspace' }).waitFor()
  await page.getByRole('button', { name: /Administrator/ }).click()
  await page.getByRole('navigation', { name: 'Main' }).waitFor()
  await page.goto(`${web}/knowledge`)
  await page.getByRole('heading', { name: 'Knowledge Center' }).waitFor()
  await page.getByText('Retrieval provider').waitFor()
  await page.waitForTimeout(1500)
  await page.screenshot({ path: resolve(out, 'knowledge-center-1440.png'), fullPage: true })
  const search = page.getByLabel('Search policy and operational guidance')
  await search.fill('execution price discrepancy corrected confirmation')
  await page.getByText('Fictional execution price discrepancy review', { exact: true }).waitFor()
  await page.getByRole('alert').filter({ hasText: 'Conflicting approved sources' }).waitFor()
  await page.screenshot({ path: resolve(out, 'knowledge-search-conflict-1440.png'), fullPage: true })
  await page.getByRole('button', { name: 'Fictional execution price discrepancy review' }).first().click()
  await page.getByText('Version history', { exact: true }).waitFor()
  await page.screenshot({ path: resolve(out, 'knowledge-source-detail-1440.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.screenshot({ path: resolve(out, 'knowledge-search-mobile-390.png'), fullPage: true })
  assert.deepEqual(errors, [])
  await writeFile(resolve(out, 'browser-results.json'), JSON.stringify({
    status: 'PASS', page: 'knowledge-center', mode: 'KEYWORD_FALLBACK', responses,
    conflict_warning: true, source_detail: true, mobile_width: 390,
    browser_errors: errors,
  }, null, 2))
} finally {
  await browser.close()
}
