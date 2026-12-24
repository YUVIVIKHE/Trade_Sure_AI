import { defineConfig } from '@playwright/test'
import { fileURLToPath } from 'node:url'

const backend = fileURLToPath(new URL('../backend', import.meta.url))
const env = {
  ENVIRONMENT: 'development',
  DATABASE_URL: process.env.E2E_DATABASE_URL ?? 'postgresql+psycopg://tradesure@127.0.0.1:55432/tradesure_e2e',
  REDIS_URL: process.env.E2E_REDIS_URL ?? 'redis://127.0.0.1:56379/5',
  SECRET_KEY: 'e2e-only-secret-key-0123456789-abcdefgh',
  COOKIE_SECURE: 'false',
  STORAGE_PATH: './.data/e2e-storage',
  DEMO_PASSWORD: 'Sample-Passw0rd!',
  LOGIN_RATE_LIMIT_PER_MINUTE: '100',
  OPENAI_API_KEY: '',
  AI_PROVIDER: 'openai',
  GEMINI_API_KEY: '',
  SMTP_HOST: '',
}
const python = '.venv/bin'

export default defineConfig({
  testDir: './e2e',
  timeout: 180_000,
  expect: { timeout: 60_000 },
  workers: 1,
  use: { baseURL: 'http://127.0.0.1:4173', trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  webServer: [
    {
      // a clean database, then the API and a real background worker
      command: `sh -c '${python}/python -m e2e_reset && ${python}/alembic upgrade head && ${python}/python -m app.cli seed-demo && (${python}/celery -A app.workers.celery_app worker --concurrency 2 -l warning & exec ${python}/uvicorn app.main:app --port 8011)'`,
      cwd: backend,
      env,
      url: 'http://127.0.0.1:8011/health/ready',
      timeout: 120_000,
      reuseExistingServer: false,
      gracefulShutdown: { signal: 'SIGTERM', timeout: 5000 },
    },
    {
      command: 'npm run build && npx vite preview --host 127.0.0.1 --port 4173 --strictPort',
      env: { API_URL: 'http://127.0.0.1:8011' },
      url: 'http://127.0.0.1:4173',
      timeout: 120_000,
      reuseExistingServer: false,
    },
  ],
})
