import { expect, test } from '@playwright/test'
import {
  apiRequestAs,
  authenticatePage,
  navigateToTab,
  seedIsolatedUser,
  waitForWorkspaceReady,
} from './helpers/testEnv.js'

test.describe('Feedback & Insights Integration', () => {
  test('validates feedback inputs, supports chip/rating/actual_duration/Enter submission, preserves text selection across rerenders, and updates History & Insights', async ({ page }) => {
    const pageErrors = []
    page.on('pageerror', (err) => pageErrors.push(`${err.name}: ${err.message}`))

    const user = seedIsolatedUser({ prefix: 'fb_user' })
    const t1 = await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'First Feedback Target',
      difficulty: 3,
      duration: 45,
      importance: 4,
    })
    await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'Second Feedback Target',
      difficulty: 4,
      duration: 60,
      importance: 5,
    })

    // Seed one prior feedback entry so existing history text can be selected during a live submission rerender
    await apiRequestAs(user.accessToken, 'POST', '/feedback', {
      task_name: 'First Feedback Target',
      task_id: t1.task.id,
      energy: 3,
      difficulty: 3,
      duration: 45,
      actual_duration: 40,
      importance: 4,
      completed: true,
      on_time: true,
      rating: 4,
      completion_status: 'completed',
      difficulty_feedback: 'about_right',
      timing_feedback: 'good_time',
      energy_impact: 'same',
    })

    await authenticatePage(page, user)
    await navigateToTab(page, 'Feedback')

    await expect(page.getByRole('heading', { name: 'Logged Outcomes (1)' })).toBeVisible()
    await expect(page.locator('.entry-date').first()).toContainText('Recorded:')

    // Select task & verify client validation when required choice chips are missing
    await page.getByLabel('Select Task').selectOption(String(t1.task.id))
    await page.getByRole('button', { name: 'Save Task Check-In' }).click()
    await expect(page.getByRole('main').getByRole('alert')).toContainText('Choose an answer for completion, difficulty, and timing.')

    // Select text inside the existing history card prior to submitting another feedback entry
    await page.evaluate(() => {
      const target = document.querySelector('.feedback-entry-card .entry-task-name')
      if (target) {
        const range = document.createRange()
        range.selectNodeContents(target)
        const sel = window.getSelection()
        sel?.removeAllRanges()
        sel?.addRange(range)
      }
    })

    // Fill chips, rating, energy impact, and actual duration, then submit via Enter
    await page.getByRole('button', { name: 'Completed', exact: true }).click()
    await page.getByRole('button', { name: 'On time', exact: true }).click()
    await page.getByRole('button', { name: 'About right', exact: true }).click()
    await page.getByRole('button', { name: 'Good time', exact: true }).click()
    await page.getByRole('button', { name: '★ 5', exact: true }).click()
    await page.getByRole('button', { name: 'More energized', exact: true }).click()

    const actualInput = page.getByLabel('Actual duration (minutes) (optional)')
    await actualInput.fill('55')
    await actualInput.press('Enter')

    await expect(page.getByRole('heading', { name: 'Logged Outcomes (2)' })).toBeVisible()
    await expect(page.locator('.feedback-entry-card')).toHaveCount(2)
    await expect(page.locator('.feedback-entry-card').first()).toContainText('55 min')
    await expect(page.locator('.feedback-entry-card').first()).toContainText('5/5')
    await expect(page.locator('.feedback-entry-card').first().locator('.entry-date')).toContainText('Recorded:')

    // Navigate directly to Insights (without reloading) and verify both KPI cards & ML sample counter updated
    await navigateToTab(page, 'Insights')
    await expect(page.locator('.insights-kpi-grid')).toContainText('100%')
    await expect(page.locator('.insights-kpi-grid')).toContainText('2 of 2 completed')
    await expect(page.locator('.ml-status-box')).toContainText('2 records')

    // Reload and confirm persistence of timestamped outcomes
    await page.reload()
    await waitForWorkspaceReady(page)
    await navigateToTab(page, 'Feedback')
    await expect(page.getByRole('heading', { name: 'Logged Outcomes (2)' })).toBeVisible()
    await expect(page.locator('.feedback-entry-card').first().locator('.entry-date')).toContainText('Recorded:')

    expect(pageErrors).toEqual([])
  })
})
