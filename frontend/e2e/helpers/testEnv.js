import { execFileSync } from 'node:child_process'
import crypto from 'node:crypto'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const __dirname = path.dirname(fileURLToPath(import.meta.url))
const repoRoot = path.resolve(__dirname, '..', '..', '..')
const backendDir = path.join(repoRoot, 'backend')
const pythonExe = path.join(backendDir, 'venv', 'Scripts', 'python.exe')

export const DEFAULT_TEST_PASSWORD = 'StrongTestPassword123!'

export function uniqueUsername(prefix = 'e2euser') {
  const cleanPrefix = prefix.replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 20) || 'user'
  const suffix = `${Date.now().toString(36)}_${crypto.randomUUID().slice(0, 6)}`
  return `${cleanPrefix}_${suffix}`
}

export function localDateOffset(daysOffset = 0) {
  const dt = new Date()
  dt.setDate(dt.getDate() + daysOffset)
  const y = dt.getFullYear()
  const m = String(dt.getMonth() + 1).padStart(2, '0')
  const d = String(dt.getDate()).padStart(2, '0')
  return `${y}-${m}-${d}`
}

export function seedIsolatedUser({
  prefix = 'e2e',
  password = DEFAULT_TEST_PASSWORD,
  accessExpireSeconds = 1800,
  refreshExpireSeconds = 7 * 86400,
} = {}) {
  const username = uniqueUsername(prefix)
  const dbPath = process.env.DAYPLAN_E2E_DB_PATH
  const jwtSecret = process.env.DAYPLAN_E2E_JWT_SECRET
  if (!dbPath || !jwtSecret) {
    throw new Error('Missing DAYPLAN_E2E_DB_PATH or DAYPLAN_E2E_JWT_SECRET in test worker.')
  }

  const pyScript = [
    'import json, sys',
    'from datetime import timedelta',
    'from services import auth, db',
    'username, password, access_secs, refresh_secs = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])',
    'db_path = db.get_default_db_path()',
    'db.init_db(db_path)',
    'hashed = auth.hash_password(password)',
    'uid = db.create_user(username=username, email=f"{username}@example.com", hashed_password=hashed, db_path=db_path)',
    'db.init_user_default_settings(uid, db_path=db_path)',
    'access = auth.create_access_token(user_id=uid, username=username, token_version=1, expires_delta=timedelta(seconds=access_secs))',
    'refresh = auth.create_refresh_token(user_id=uid, username=username, token_version=1, expires_delta=timedelta(seconds=refresh_secs))',
    'print(json.dumps({"userId": uid, "username": username, "password": password, "accessToken": access, "refreshToken": refresh}))',
  ].join('; ')

  const output = execFileSync(
    pythonExe,
    ['-c', pyScript, username, password, String(accessExpireSeconds), String(refreshExpireSeconds)],
    {
      cwd: backendDir,
      encoding: 'utf8',
      env: {
        ...process.env,
        DAYPLAN_DB_PATH: dbPath,
        DAYPLAN_JWT_SECRET: jwtSecret,
      },
    },
  )

  return JSON.parse(output.trim())
}

export async function waitForDashboardReady(page) {
  await page.getByRole('heading', { name: "Today's Briefing" }).waitFor()
  await page.getByRole('status').filter({ hasText: 'Your seven-day plan is ready.' }).waitFor()
}

export async function authenticatePage(page, session) {
  await page.goto('/')
  await page.evaluate(
    ([accessToken, refreshToken]) => {
      sessionStorage.setItem('dayplan_access_token', accessToken)
      sessionStorage.setItem('dayplan_refresh_token', refreshToken)
    },
    [session.accessToken, session.refreshToken],
  )
  await page.reload()
  await waitForDashboardReady(page)
}

export async function navigateToTab(page, label) {
  const sidebar = page.getByRole('complementary', { name: 'Main navigation' })
  await sidebar.getByRole('button', { name: label, exact: true }).click()
}

export async function apiRequestAs(accessToken, method, apiPath, body) {
  const backendUrl = process.env.DAYPLAN_E2E_BACKEND_URL || 'http://127.0.0.1:18001'
  const res = await fetch(`${backendUrl}${apiPath}`, {
    method,
    headers: {
      Accept: 'application/json',
      Authorization: `Bearer ${accessToken}`,
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  })
  const payload = await res.json().catch(() => null)
  if (!res.ok) {
    throw new Error(`API ${method} ${apiPath} failed (${res.status}): ${JSON.stringify(payload)}`)
  }
  return payload
}
