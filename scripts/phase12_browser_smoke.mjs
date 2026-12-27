// Supplemental browser smoke against an already-running loopback Phase 12 test stack.
// It reads only synthetic test accounts and writes screenshots/evidence to the chosen local folder.
import { chromium } from '../frontend/node_modules/playwright/index.mjs'
import { mkdir, writeFile } from 'node:fs/promises'
import { resolve } from 'node:path'
import assert from 'node:assert/strict'

const web = process.env.PHASE12_WEB_URL ?? 'http://127.0.0.1:4175'
const email = process.env.PHASE12_BROWSER_EMAIL
const password = process.env.PHASE12_BROWSER_PASSWORD
const evidence = resolve(process.env.PHASE12_EVIDENCE_DIR ?? 'docs/phase-reports/phase12-evidence')
assert.equal(new URL(web).hostname, '127.0.0.1', 'Use a loopback browser target')
assert.ok(email && password, 'Supply a synthetic test account in the process environment')
await mkdir(evidence, { recursive: true })
const browser = await chromium.launch({ headless: true })
const errors = []
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } })
page.on('pageerror', (error) => errors.push(error.message))
try {
  await page.goto(web)
  await page.getByLabel('Email').fill(email)
  await page.getByLabel('Password').fill(password)
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('heading', { name: 'Choose your workspace' }).waitFor()
  await page.screenshot({ path: resolve(evidence, 'role-selection-desktop.png'), fullPage: true })
  await page.getByRole('button', { name: /Administrator/ }).click()
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor()
  await page.getByText('Admin work queue').waitFor()
  await page.locator('aside[aria-label="Live workflow activity"]').waitFor()
  await page.screenshot({ path: resolve(evidence, 'dashboard-desktop.png'), fullPage: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.reload()
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor()
  await page.getByRole('button', { name: /Live activity/ }).click()
  const width = await page.evaluate(() => document.documentElement.scrollWidth)
  assert.ok(width <= 391, `Mobile horizontal overflow: ${width}px`)
  await page.screenshot({ path: resolve(evidence, 'dashboard-mobile.png'), fullPage: true })
  assert.deepEqual(errors, [], `Browser runtime errors: ${errors.join('; ')}`)
  const result = { status: 'PASS', checks: ['login', 'authorized workspace choice', 'dashboard work queue', 'live activity panel', 'mobile panel expansion', 'no mobile horizontal overflow'], errors, screenshots: ['role-selection-desktop.png', 'dashboard-desktop.png', 'dashboard-mobile.png'] }
  await writeFile(resolve(evidence, 'browser-smoke.json'), JSON.stringify(result, null, 2) + '\n')
  process.stdout.write(JSON.stringify(result) + '\n')
} finally {
  await browser.close()
}
