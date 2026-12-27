// Cross-platform Playwright backend launcher. Requires real PostgreSQL, Redis and Tesseract.
import { spawn, spawnSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

const backend = fileURLToPath(new URL('../backend/', import.meta.url))
const python = process.env.E2E_PYTHON ?? resolve(backend, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
if (!existsSync(python)) throw new Error('Backend Python environment missing; install dependencies or set E2E_PYTHON')
const children = new Set()
let stopping = false
function start(args) {
  const child = spawn(python, args, { cwd: backend, env: process.env, stdio: 'inherit', windowsHide: true })
  children.add(child)
  child.once('exit', () => children.delete(child))
  return child
}
function completed(child) {
  return new Promise((resolve, reject) => {
    child.once('error', reject)
    child.once('exit', (code, signal) => code === 0 ? resolve() : reject(new Error(`Backend process failed: exit=${code}, signal=${signal}`)))
  })
}
function stop(code) {
  if (stopping) return
  stopping = true
  for (const child of children) {
    if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(child.pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true })
    else child.kill('SIGTERM')
  }
  process.exit(code)
}
process.on('SIGINT', () => stop(0))
process.on('SIGTERM', () => stop(0))
try {
  // Reset validates both isolated targets and pings Redis BEFORE modifying the database.
  await completed(start(['-m', 'e2e_reset']))
  await completed(start(['-m', 'alembic', 'upgrade', 'head']))
  await completed(start(['-m', 'app.cli', 'seed-demo']))
  const workerArgs = ['-m', 'celery', '-A', 'app.workers.celery_app', 'worker', '--concurrency', '2', '-l', 'warning']
  if (process.platform === 'win32') {
    // Celery upstream does not support Windows. This real solo worker is a local test
    // fallback only; use Linux/WSL2/Docker for the supported prefork configuration.
    console.warn('Native Windows Celery solo mode is experimental; Linux/WSL2/Docker remains the supported stack.')
    workerArgs.push('--pool', 'solo')
  }
  const worker = start(workerArgs)
  const api = start(['-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', '8011'])
  worker.once('error', () => stop(1))
  api.once('error', () => stop(1))
  worker.once('exit', (code) => stop(code || 1))
  api.once('exit', (code) => stop(code || 1))
} catch (error) {
  console.error(error.message)
  stop(1)
}
