import { expect, test } from '@playwright/test'
import {
  apiRequestAs,
  authenticatePage,
  localDateOffset,
  navigateToTab,
  seedIsolatedUser,
  waitForWorkspaceReady,
} from './helpers/testEnv.js'

function formatLocalDateTime(dt) {
  const pad = (n) => String(n).padStart(2, '0')
  return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`
}

test.describe('Readiness, Wearable Snapshots & Settings', () => {
  test('records manual energy rating, logs sleep interval, and displays readiness score', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'ready' })
    await authenticatePage(page, user)
    await navigateToTab(page, 'Readiness')

    await page.getByRole('button', { name: /4\s*High/i }).click()
    await expect(page.getByText('Currently recorded:')).toContainText('Level 4/5')
    await expect(page.locator('.biological-breakdown-panel')).toContainText('4/5')

    // Use a completed 8h sleep interval ending earlier today (safe at any local hour)
    const now = new Date()
    const wake = new Date(now.getFullYear(), now.getMonth(), now.getDate(), 0, 1, 0)
    if (wake > now) {
      wake.setTime(now.getTime() - 60_000)
    }
    const sleep = new Date(wake.getTime() - 8 * 3600 * 1000)

    await page.getByLabel('Check-in Date').fill(localDateOffset(0))
    await page.getByLabel('Fell Asleep').fill(formatLocalDateTime(sleep))
    await page.getByLabel('Woke Up').fill(formatLocalDateTime(wake))
    await expect(page.getByText('8h 0m duration')).toBeVisible()

    await page.getByRole('button', { name: 'Save Daily Readiness Check-In' }).click()

    await expect(page.locator('.readiness-breakdown-panel')).toContainText('High Capacity')
    await expect(page.locator('.readiness-breakdown-panel')).toContainText('100%')
  })

  test('saves, persists across reload, updates, and clears Manual Wearable Snapshot and refreshes biological breakdown', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'wearable' })
    await authenticatePage(page, user)
    await navigateToTab(page, 'Settings')

    const snapshotSection = page.getByRole('region', { name: 'Manual Wearable Snapshot' })
    await expect(snapshotSection.getByText('No snapshot')).toBeVisible()

    await snapshotSection.getByRole('button', { name: 'Load sample values' }).click()
    await snapshotSection.getByRole('button', { name: 'Save snapshot' }).click()
    await expect(snapshotSection.getByText('Snapshot saved')).toBeVisible()

    // Reload on /settings and confirm persistence directly on route
    await page.reload()
    await waitForWorkspaceReady(page)
    await expect(snapshotSection.getByText('Snapshot saved')).toBeVisible()
    await expect(snapshotSection.getByLabel('Sleep hours (0–24)')).toHaveValue('7.5')
    await expect(snapshotSection.getByLabel('Steps')).toHaveValue('8500')

    // Confirm Readiness biological breakdown reflects saved snapshot
    await navigateToTab(page, 'Readiness')
    const bioPanel = page.locator('.biological-breakdown-panel')
    await expect(bioPanel.getByText('Snapshot saved')).toBeVisible()
    await expect(bioPanel).toContainText('7.5h sleep · 58 bpm · HRV 62')

    // Update snapshot with low-recovery metrics
    await bioPanel.getByRole('button', { name: 'Edit Manual Wearable Snapshot' }).click()
    await snapshotSection.getByLabel('Sleep hours (0–24)').fill('5')
    await snapshotSection.getByLabel('Resting heart rate (bpm)').fill('72')
    await snapshotSection.getByLabel('HRV (ms)').fill('25')
    await snapshotSection.getByLabel('Steps').fill('2000')
    await snapshotSection.getByRole('button', { name: 'Update snapshot' }).click()
    await expect(snapshotSection).toContainText('Heuristic wearable energy estimate: 1/5')

    await navigateToTab(page, 'Readiness')
    await expect(bioPanel).toContainText('5h sleep · 72 bpm · HRV 25')

    // Clear snapshot and confirm fallback
    await bioPanel.getByRole('button', { name: 'Edit Manual Wearable Snapshot' }).click()
    await snapshotSection.getByRole('button', { name: 'Clear snapshot' }).click()
    await expect(snapshotSection.getByText('No snapshot')).toBeVisible()

    await navigateToTab(page, 'Readiness')
    await expect(bioPanel.getByText('No snapshot')).toBeVisible()
    await expect(bioPanel.getByText('Fallback to manual energy')).toBeVisible()
  })

  test('persists scheduling preferences and light/dark/system themes and wipes sensitive state on logout', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'settings' })
    await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'Sensitive User Task',
      difficulty: 3,
      duration: 30,
      importance: 3,
    })

    await authenticatePage(page, user)
    await navigateToTab(page, 'Settings')

    // Persist scheduling settings
    await page.getByLabel('Start of day').fill('06:30')
    await page.getByLabel('Planning cutoff').fill('20:30')
    await page.getByLabel('Continuous work (minutes)').fill('75')
    await page.getByLabel('Recovery break (minutes)').fill('10')
    await page.getByRole('button', { name: 'Save scheduling settings' }).click()
    await expect(page.getByRole('status')).toContainText('Scheduling settings saved.')

    // Switch to dark theme and verify persistence across reload
    await page.getByLabel('Theme preference').selectOption('dark')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

    await page.reload()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await waitForWorkspaceReady(page)
    await expect(page.getByLabel('Start of day')).toHaveValue('06:30')
    await expect(page.getByLabel('Planning cutoff')).toHaveValue('20:30')
    await expect(page.getByLabel('Continuous work (minutes)')).toHaveValue('75')
    await expect(page.getByLabel('Recovery break (minutes)')).toHaveValue('10')

    // Test system theme tracking OS color scheme
    await page.emulateMedia({ colorScheme: 'dark' })
    await page.getByLabel('Theme preference').selectOption('system')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

    await page.emulateMedia({ colorScheme: 'light' })
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')

    // Logout clears sensitive client state
    await page.getByRole('button', { name: 'Sign out' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await expect(page.getByText('Sensitive User Task')).toHaveCount(0)

    const tokens = await page.evaluate(() => ({
      access: sessionStorage.getItem('dayplan_access_token'),
      refresh: sessionStorage.getItem('dayplan_refresh_token'),
    }))
    expect(tokens.access).toBeNull()
    expect(tokens.refresh).toBeNull()
  })

  test('renders Google Calendar Settings section, handles real callback error redirect, and toggles connected/disconnected states cleanly', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'gcal_ui' })
    const userEmail = `${user.username}@example.com`
    await authenticatePage(page, user)
    await navigateToTab(page, 'Settings')

    const gcalSection = page.getByRole('region', { name: 'Google Calendar' })
    await expect(gcalSection.getByText('Not connected').first()).toBeVisible()
    await expect(gcalSection.getByRole('button', { name: 'Connect Google Calendar' })).toBeVisible()

    // Callback error query safely displays message in Settings without JWT in URL
    await page.goto('/settings?google_calendar=error&reason=email_mismatch')
    await waitForWorkspaceReady(page)
    await expect(gcalSection.getByRole('alert')).toContainText(/does not match your DayPlan account email/i)
    await expect(page).toHaveURL(/\/settings$/)

    // Simulate connected state returned by status API + Sync Now + Disconnect action
    let isConnected = true
    let busyCount = 1
    let tasksCount = 0
    let lastSyncedAt = null
    const fullScopes = [
      'openid',
      'https://www.googleapis.com/auth/userinfo.email',
      'https://www.googleapis.com/auth/calendar.events.readonly',
      'https://www.googleapis.com/auth/tasks.readonly',
    ]
    await page.route('**/auth/google-calendar/status', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          configured: true,
          connected: isConnected,
          google_email: isConnected ? userEmail : null,
          scopes: isConnected ? fullScopes : [],
          needs_reauth: false,
          requires_scope_upgrade: false,
          last_synced_at: lastSyncedAt,
          last_sync_status: lastSyncedAt ? 'ok' : null,
          last_sync_error: null,
          busy_interval_count: isConnected ? busyCount : 0,
          imported_tasks_count: isConnected ? tasksCount : 0,
        }),
      })
    })
    await page.route('**/auth/google-calendar/sync', async (route) => {
      busyCount = 2
      tasksCount = 3
      lastSyncedAt = '2026-12-08T14:30:00Z'
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          configured: true,
          connected: true,
          google_email: userEmail,
          scopes: fullScopes,
          needs_reauth: false,
          requires_scope_upgrade: false,
          last_synced_at: lastSyncedAt,
          last_sync_status: 'ok',
          last_sync_error: null,
          busy_interval_count: busyCount,
          imported_tasks_count: tasksCount,
          synced: true,
          skipped: false,
          synced_intervals_count: busyCount,
          synced_tasks_count: tasksCount,
        }),
      })
    })
    await page.route('**/auth/google-calendar', async (route) => {
      if (route.request().method() === 'DELETE') {
        isConnected = false
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            configured: true,
            connected: false,
            google_email: null,
            scopes: [],
            needs_reauth: false,
            requires_scope_upgrade: false,
            busy_interval_count: 0,
            imported_tasks_count: 0,
          }),
        })
        return
      }
      await route.continue()
    })

    await page.goto('/settings?google_calendar=connected')
    await waitForWorkspaceReady(page)
    await expect(gcalSection.getByText(userEmail)).toBeVisible()
    await expect(gcalSection.getByRole('status')).toContainText('Google Calendar connected cleanly.')

    await gcalSection.getByRole('button', { name: 'Sync Now' }).click()
    await expect(gcalSection.getByText(/2 busy slots.*3 Google tasks/i)).toBeVisible()
    await expect(gcalSection.getByRole('status')).toContainText(/Synced 2 busy events and 3 Google tasks/i)

    await gcalSection.getByRole('button', { name: 'Disconnect' }).click()
    await expect(gcalSection.getByRole('button', { name: 'Connect Google Calendar' })).toBeVisible()
  })
})
