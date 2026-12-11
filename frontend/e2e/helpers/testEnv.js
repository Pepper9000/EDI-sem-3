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

export async function waitForWorkspaceReady(page) {
  await page.locator('.page-header').waitFor()
  await page.getByRole('status').filter({ hasText: 'Your seven-day plan is ready.' }).waitFor({ state: 'attached' })
}

export async function waitForDashboardReady(page) {
  await page.getByRole('heading', { name: "Today's Briefing" }).waitFor()
  await page.getByRole('status').filter({ hasText: 'Your seven-day plan is ready.' }).waitFor({ state: 'attached' })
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
  await page.goto('/today')
  await waitForDashboardReady(page)
}

const WHEEL_PAGE_MAP = {
  Today: { code: '01', label: 'Today' },
  Calendar: { code: '02', label: 'Calendar' },
  Tasks: { code: '03', label: 'Tasks' },
  Availability: { code: '04', label: 'Preferred Hours' },
  'Time & Availability': { code: '04', label: 'Preferred Hours' },
  'Preferred Hours': { code: '04', label: 'Preferred Hours' },
  Readiness: { code: '05', label: 'Readiness' },
  Feedback: { code: '06', label: 'Feedback' },
  Insights: { code: '07', label: 'Insights' },
}

export async function navigateViaWheel(page, label) {
  const target = WHEEL_PAGE_MAP[label]
  if (!target) {
    throw new Error(`Unknown wheel destination: ${label}`)
  }
  const trigger = page.getByRole('button', { name: /Open navigation wheel/i })
  await trigger.click()
  const wheel = page.locator('#navigation-wheel-panel')
  await wheel.waitFor({ state: 'visible' })

  const openBtnName = `Open ${target.code} ${target.label}`
  const openBtn = wheel.getByRole('button', { name: openBtnName })
  if ((await openBtn.count()) === 0) {
    await wheel.getByRole('button', { name: `Select ${target.code} ${target.label}` }).click()
  }
  await wheel.getByRole('button', { name: openBtnName }).click()
}

export async function navigateToTab(page, label) {
  if (label === 'Settings') {
    await page.getByRole('button', { name: 'Workspace settings menu' }).click()
    const menu = page.getByRole('menu', { name: 'Workspace settings menu' })
    await menu.getByRole('menuitem', { name: /Settings/i }).click()
    return
  }

  if (label === 'History') {
    await navigateViaWheel(page, 'Tasks')
    await page.getByRole('tab', { name: /History/i }).click()
    return
  }

  await navigateViaWheel(page, label)
  if (label === 'Tasks') {
    const activeTab = page.getByRole('tab', { name: /Active Tasks/i })
    if ((await activeTab.getAttribute('aria-selected')) !== 'true') {
      await activeTab.click()
    }
  }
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
