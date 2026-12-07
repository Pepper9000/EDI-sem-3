import crypto from 'node:crypto'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineConfig, devices } from '@playwright/test'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(__dirname, '..')
const backendDir = path.join(repoRoot, 'backend')

const BACKEND_PORT = 18001
const FRONTEND_PORT = 14173
const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`
const FRONTEND_URL = `http://127.0.0.1:${FRONTEND_PORT}`

if (!process.env.DAYPLAN_E2E_TEMP_DIR) {
  const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'dayplan-e2e-'))
  process.env.DAYPLAN_E2E_TEMP_DIR = tempDir
  process.env.DAYPLAN_E2E_DB_PATH = path.join(tempDir, 'dayplan_e2e.db')
  process.env.DAYPLAN_E2E_JWT_SECRET = `e2e-${crypto.randomBytes(32).toString('hex')}`
  process.on('exit', () => {
    try {
      fs.rmSync(tempDir, { recursive: true, force: true })
    } catch {
      // Best-effort safety cleanup if globalTeardown did not run (e.g. port conflict before setup).
    }
  })
}

process.env.DAYPLAN_E2E_BACKEND_URL = BACKEND_URL
process.env.DAYPLAN_E2E_FRONTEND_URL = FRONTEND_URL
process.env.NO_PROXY = '127.0.0.1,localhost'
process.env.no_proxy = '127.0.0.1,localhost'

const pythonExe = path.join(backendDir, 'venv', 'Scripts', 'python.exe')
const viteCmd = path.join(__dirname, 'node_modules', '.bin', 'vite.cmd')

export default defineConfig({
  testDir: './e2e',
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 35_000,
  expect: {
    timeout: 10_000,
  },
  reporter: [['list']],
  globalSetup: './e2e/global-setup.js',
  use: {
    baseURL: FRONTEND_URL,
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'retain-on-failure',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'] },
    },
  ],
  webServer: [
    {
      command: `"${pythonExe}" -m uvicorn main:app --host 127.0.0.1 --port ${BACKEND_PORT}`,
      cwd: backendDir,
      url: `${BACKEND_URL}/health`,
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        ...process.env,
        DAYPLAN_DB_PATH: process.env.DAYPLAN_E2E_DB_PATH,
        DAYPLAN_JWT_SECRET: process.env.DAYPLAN_E2E_JWT_SECRET,
        DAYPLAN_ALLOWED_ORIGINS: `${FRONTEND_URL},http://localhost:${FRONTEND_PORT}`,
      },
    },
    {
      command: `"${viteCmd}" --host 127.0.0.1 --port ${FRONTEND_PORT} --strictPort`,
      cwd: __dirname,
      url: FRONTEND_URL,
      reuseExistingServer: false,
      timeout: 30_000,
      env: {
        ...process.env,
        VITE_API_BASE_URL: BACKEND_URL,
      },
    },
  ],
})
