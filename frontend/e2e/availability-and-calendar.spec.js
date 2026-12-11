import { expect, test } from '@playwright/test'
import {
  apiRequestAs,
  authenticatePage,
  localDateOffset,
  navigateToTab,
  seedIsolatedUser,
} from './helpers/testEnv.js'

test.describe('Availability, Scheduling & Calendar Workflows', () => {
  test('keeps Preferred Hours title and form contents inside the panel on desktop and mobile', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'avail_layout' })
    await page.setViewportSize({ width: 1440, height: 900 })
    await authenticatePage(page, user)
    await navigateToTab(page, 'Time & Availability')
    await page.getByRole('button', { name: '+ Add Time' }).click()

    for (const viewport of [{ width: 1440, height: 900 }, { width: 375, height: 812 }]) {
      await page.setViewportSize(viewport)
      const panel = page.locator('.unified-add-time-panel')
      await expect(panel).toBeVisible()
      await panel.evaluate((element) => {
        element.querySelector('.panel-heading h2').textContent =
          'Add a preferred-hours window with a deliberately long title'
        element.querySelector('.type-meta strong').textContent =
          'Preferred hours window with an unusually long control label'
        element.querySelector('.type-meta span').textContent =
          'Soft preference text that is deliberately longer than the available width on narrow screens'
        element.querySelector('.mode-toggle-group .toggle-btn').textContent =
          'Weekly recurrence with a long descriptive label'
      })
      const geometry = await panel.evaluate((element) => {
        const bounds = element.getBoundingClientRect()
        const measured = [
          element.querySelector('.panel-heading h2'),
          element.querySelector('.unified-type-selector'),
          element.querySelector('.mode-toggle-group'),
          element.querySelector('.weekday-chips-grid'),
          element.querySelector('.unified-summary-pill'),
          ...element.querySelectorAll('button, input, select'),
        ].map((child) => {
          const rect = child.getBoundingClientRect()
          return { left: rect.left, right: rect.right }
        })
        return {
          panelLeft: bounds.left,
          panelRight: bounds.right,
          scrollWidth: element.scrollWidth,
          clientWidth: element.clientWidth,
          children: measured,
        }
      })
      expect(geometry.scrollWidth).toBeLessThanOrEqual(geometry.clientWidth + 1)
      for (const child of geometry.children) {
        expect(child.left).toBeGreaterThanOrEqual(geometry.panelLeft)
        expect(child.right).toBeLessThanOrEqual(geometry.panelRight)
      }
    }
  })

  test('creates and deletes availability windows and recurring busy block exceptions', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'avail' })
    const tomorrow = localDateOffset(1)
    await authenticatePage(page, user)
    await navigateToTab(page, 'Time & Availability')

    // 1. Add single-date Preferred Hours window
    await page.getByRole('button', { name: '+ Add Time' }).click()
    await page.getByRole('button', { name: /Preferred Hours Window/i }).click()
    await page.getByRole('button', { name: 'Single Date' }).click()
    await page.getByLabel('Calendar Date').fill(tomorrow)
    await page.getByLabel('Start Time').fill('09:00')
    await page.getByLabel('End Time').fill('12:00')
    await page.getByRole('button', { name: 'Save Preferred Hours' }).click()

    await expect(page.getByRole('heading', { name: 'Preferred Hours (1)' })).toBeVisible()
    await expect(page.locator('.window-pill-card').getByText(tomorrow)).toBeVisible()

    // 2. Add weekly recurring busy commitment across all 7 days
    await page.getByRole('button', { name: '+ Add Time' }).click()
    await page.getByRole('button', { name: /Busy Commitment/i }).click()
    await page.getByRole('button', { name: 'Weekly Recurring' }).click()
    await page.getByRole('button', { name: 'All 7 Days' }).click()
    await page.getByLabel('Start Time').fill('12:00')
    await page.getByLabel('End Time').fill('13:00')
    await page.getByRole('button', { name: 'Save Busy Block' }).click()

    await expect(page.getByRole('heading', { name: 'Busy Commitments (7)' })).toBeVisible()

    // 3. Delete single occurrence ("This Day") -> 6 remain
    page.once('dialog', (dialog) => dialog.accept())
    await page.locator('.busy-row-card').first().getByRole('button', { name: 'This Day' }).click()
    await expect(page.getByRole('heading', { name: 'Busy Commitments (6)' })).toBeVisible()

    // 4. Delete Preferred Hours window -> 0 remain
    await page.locator('.window-pill-card').first().getByRole('button', { name: 'Delete' }).click()
    await expect(page.getByRole('heading', { name: 'Preferred Hours (0)' })).toBeVisible()
  })

  test('renders 7-day calendar, validates Move modal, locks manual placement, and reflows automatic tasks', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'cal_reflow' })
    const tomorrow = localDateOffset(1)

    await apiRequestAs(user.accessToken, 'POST', '/availability', {
      date: tomorrow,
      start_time: '09:00',
      end_time: '12:00',
    })
    await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'Priority Alpha',
      difficulty: 3,
      duration: 45,
      importance: 5,
      deadline: tomorrow,
    })
    await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'Reflow Beta',
      difficulty: 2,
      duration: 45,
      importance: 3,
      deadline: tomorrow,
    })

    await authenticatePage(page, user)
    await navigateToTab(page, 'Calendar')

    // 7-day calendar grid invariant
    await expect(page.locator('.calendar-day-header')).toHaveCount(7)
    await expect(page.locator('.calendar-day-track')).toHaveCount(7)

    // Mark Busy 11:00-12:00 on tomorrow via Calendar modal
    await page.getByRole('button', { name: '+ Mark Busy' }).click()
    const busyModal = page.getByRole('dialog', { name: 'Mark Busy Block' })
    await busyModal.getByLabel('Date').fill(tomorrow)
    await busyModal.getByLabel('From').fill('11:00')
    await busyModal.getByLabel('To').fill('12:00')
    await busyModal.getByRole('button', { name: 'Mark busy block' }).click()
    await expect(busyModal).toBeHidden()

    await page.getByRole('button', { name: /Auto-align/i }).click()

    const alphaCard = page.locator('.calendar-task-block', { hasText: 'Priority Alpha' })
    const betaCard = page.locator('.calendar-task-block', { hasText: 'Reflow Beta' })
    await expect(alphaCard).toBeVisible()
    await expect(betaCard).toBeVisible()

    // Open Move modal on Reflow Beta and test cutoff & busy validation
    await betaCard.getByRole('button', { name: 'Move…' }).click()
    const moveDialog = page.getByRole('dialog', { name: /Move “Reflow Beta”/i })
    await expect(moveDialog).toBeVisible()

    await moveDialog.getByLabel('Target Date').selectOption(tomorrow)
    await moveDialog.getByLabel('Start Time (15-min snap)').fill('21:30')
    await moveDialog.getByRole('button', { name: 'Confirm Move' }).click()
    await expect(moveDialog.getByRole('alert')).toContainText('end-of-day cutoff')

    await moveDialog.getByLabel('Start Time (15-min snap)').fill('11:00')
    await moveDialog.getByRole('button', { name: 'Confirm Move' }).click()
    await expect(moveDialog.getByRole('alert')).toContainText('conflicts with a busy block')

    // Place Reflow Beta manually at 09:00 -> Priority Alpha reflows to 10:00
    await moveDialog.getByLabel('Start Time (15-min snap)').fill('09:00')
    await moveDialog.getByRole('button', { name: 'Confirm Move' }).click()
    await expect(moveDialog).toBeHidden()

    await expect(betaCard).toContainText('09:00–09:45')
    await expect(betaCard).toContainText('Manual')
    await expect(alphaCard).toContainText('10:00–10:45')
    await expect(alphaCard).toContainText('Auto')
  })

  test('supports calendar drag-and-drop with 15-minute snapping and drag-to-trash confirmation/cancel', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'cal_dnd' })
    const tomorrow = localDateOffset(1)

    await apiRequestAs(user.accessToken, 'POST', '/availability', {
      date: tomorrow,
      start_time: '09:00',
      end_time: '13:00',
    })
    await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'Draggable Task',
      difficulty: 3,
      duration: 60,
      importance: 4,
      deadline: tomorrow,
    })

    await authenticatePage(page, user)
    await navigateToTab(page, 'Calendar')

    const taskBlock = page.locator('.calendar-task-block', { hasText: 'Draggable Task' })
    await expect(taskBlock).toBeVisible()
    await expect(taskBlock).toContainText('10:00–11:00')

    // Drag onto tomorrow track (index 1) at y=195px from track top => 06:00 + 195m = 09:15
    const tomorrowTrack = page.locator('.calendar-day-track').nth(1)
    const trackBox = await tomorrowTrack.boundingBox()
    expect(trackBox).not.toBeNull()

    await taskBlock.dragTo(tomorrowTrack, {
      targetPosition: { x: Math.floor(trackBox.width / 2), y: 195 },
    })

    await expect(taskBlock).toContainText('09:15–10:15')
    await expect(taskBlock).toContainText('Manual')

    const trashBin = page.getByRole('region', { name: 'Calendar trash bin drop zone' })

    // Cancel deletion on trash drop -> task stays
    page.once('dialog', (dialog) => dialog.dismiss())
    await taskBlock.dragTo(trashBin)
    await expect(taskBlock).toBeVisible()

    // Confirm deletion on trash drop -> task removed
    page.once('dialog', (dialog) => dialog.accept())
    await taskBlock.dragTo(trashBin)
    await expect(taskBlock).toHaveCount(0)
  })

  test('schedules tasks with zero Preferred Hours windows across waking bounds and displays Start of Day line', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'flex_zero_pref' })
    const tomorrow = localDateOffset(1)

    await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'Zero Pref Task',
      difficulty: 3,
      duration: 60,
      importance: 4,
      deadline: tomorrow,
    })

    await authenticatePage(page, user)
    await navigateToTab(page, 'Calendar')

    await expect(page.locator('.calendar-start-line').first()).toContainText('Start 06:00')
    await expect(page.locator('.calendar-task-block', { hasText: 'Zero Pref Task' })).toBeVisible()
  })
})
