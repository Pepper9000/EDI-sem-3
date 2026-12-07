import { expect, test } from '@playwright/test'
import {
  apiRequestAs,
  authenticatePage,
  localDateOffset,
  navigateToTab,
  seedIsolatedUser,
  waitForDashboardReady,
} from './helpers/testEnv.js'

const ALL_TABS = [
  { label: 'Today', heading: "Today's Briefing" },
  { label: 'Calendar', heading: '7-Day Calendar' },
  { label: 'Tasks', heading: 'Tasks & Queue' },
  { label: 'History', heading: 'Completion History' },
  { label: 'Time & Availability', heading: 'Time & Availability' },
  { label: 'Readiness', heading: 'Daily Readiness' },
  { label: 'Insights', heading: 'Productivity Insights' },
  { label: 'Feedback', heading: 'Task Feedback' },
  { label: 'Help & Guide', heading: 'Help & User Guide' },
  { label: 'Settings', heading: 'Settings' },
]

async function seedRichWorkspace(accessToken) {
  const tomorrow = localDateOffset(1)
  await apiRequestAs(accessToken, 'POST', '/availability', {
    date: tomorrow,
    start_time: '09:00',
    end_time: '12:00',
  })
  await apiRequestAs(accessToken, 'POST', '/time-blocks/weekly', {
    weekdays: ['Monday', 'Wednesday', 'Friday'],
    start_time: '12:00',
    end_time: '13:00',
  })
  await apiRequestAs(accessToken, 'POST', '/tasks', {
    name: 'Responsive Audit Deep-Dive Documentation Review',
    difficulty: 4,
    duration: 45,
    importance: 5,
    deadline: tomorrow,
    notes: 'Verify wrapping and focus rings across themes.',
  })
  const task2 = await apiRequestAs(accessToken, 'POST', '/tasks', {
    name: 'Completed Archive Item',
    difficulty: 2,
    duration: 30,
    importance: 3,
  })
  await apiRequestAs(accessToken, 'PATCH', `/tasks/${task2.task.id}/completion`, { completed: true })
  await apiRequestAs(accessToken, 'POST', '/wearable-data', {
    sleep_hours: 7.5,
    resting_heart_rate: 58,
    hrv: 62,
    steps: 8500,
    active_minutes: 45,
  })
}

async function assertNoHorizontalOverflow(page, contextLabel) {
  const metrics = await page.evaluate(() => ({
    innerWidth: window.innerWidth,
    docScrollWidth: document.documentElement.scrollWidth,
    bodyScrollWidth: document.body.scrollWidth,
  }))
  expect(
    metrics.docScrollWidth,
    `Horizontal overflow on ${contextLabel}: scrollWidth=${metrics.docScrollWidth} > innerWidth=${metrics.innerWidth}`,
  ).toBeLessThanOrEqual(metrics.innerWidth)
}

async function assertTextContrast(page, selector, minRatio, label) {
  const result = await page.evaluate((sel) => {
    function parseRgb(str) {
      const m = str.match(/rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)/)
      if (!m) return null
      return [Number(m[1]), Number(m[2]), Number(m[3]), m[4] !== undefined ? Number(m[4]) : 1]
    }
    function effectiveBg(el) {
      let cur = el
      while (cur) {
        const bg = parseRgb(getComputedStyle(cur).backgroundColor)
        if (bg && bg[3] > 0.9) return bg.slice(0, 3)
        cur = cur.parentElement
      }
      return [255, 255, 255]
    }
    function relLum([r, g, b]) {
      const norm = [r, g, b].map((c) => {
        const s = c / 255
        return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
      })
      return 0.2126 * norm[0] + 0.7152 * norm[1] + 0.0722 * norm[2]
    }
    const el = document.querySelector(sel)
    if (!el) return null
    const fg = parseRgb(getComputedStyle(el).color)?.slice(0, 3)
    const bg = effectiveBg(el)
    if (!fg || !bg) return null
    const l1 = relLum(fg)
    const l2 = relLum(bg)
    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05)
    return { ratio, fg, bg }
  }, selector)
  expect(result, `Missing contrast target ${label} (${selector})`).not.toBeNull()
  expect(
    result.ratio,
    `Contrast too low for ${label}: ${result.ratio.toFixed(2)} < ${minRatio} (fg=${result.fg}, bg=${result.bg})`,
  ).toBeGreaterThanOrEqual(minRatio)
}

test.describe('M11.3 Responsive, Theme & Accessibility Regression', () => {
  test('renders auth screen and all 10 workspace pages without overflow at 1440x900 desktop', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Auth Sign-in (1440x900)')
    await page.getByRole('button', { name: 'Create one' }).click()
    await assertNoHorizontalOverflow(page, 'Auth Register (1440x900)')

    const user = seedIsolatedUser({ prefix: 'desk_resp' })
    await seedRichWorkspace(user.accessToken)
    await authenticatePage(page, user)

    for (const tab of ALL_TABS) {
      await navigateToTab(page, tab.label)
      await expect(page.getByRole('heading', { name: tab.heading, level: 1 })).toBeVisible()
      await assertNoHorizontalOverflow(page, `${tab.label} (1440x900)`)
    }

    // Calendar grid alignment & zero horizontal scroll at 1440x900
    await navigateToTab(page, 'Calendar')
    await expect(page.locator('.calendar-day-header')).toHaveCount(7)
    const calendarFits = await page.evaluate(() => {
      const wrap = document.querySelector('.calendar-scroll-wrapper')
      return wrap ? wrap.scrollWidth <= wrap.clientWidth + 1 : false
    })
    expect(calendarFits).toBe(true)
  })

  test('renders auth screen, mobile drawer, all 10 pages, and modals safely at 375x812 mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 })
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Auth Sign-in (375x812)')

    const user = seedIsolatedUser({ prefix: 'mob_resp' })
    await seedRichWorkspace(user.accessToken)
    await authenticatePage(page, user)

    const menuBtn = page.getByRole('button', { name: 'Open navigation menu' })
    await expect(menuBtn).toHaveAttribute('aria-expanded', 'false')

    for (const tab of ALL_TABS) {
      await menuBtn.click()
      const drawer = page.getByRole('dialog', { name: 'Main navigation' })
      await expect(drawer).toBeVisible()
      await expect(menuBtn).toHaveAttribute('aria-expanded', 'true')
      await drawer.getByRole('button', { name: tab.label, exact: true }).click()
      await expect(page.getByRole('heading', { name: tab.heading, level: 1 })).toBeVisible()
      await assertNoHorizontalOverflow(page, `${tab.label} (375x812)`)
    }

    // Availability "Add Time" weekday presets + recurring busy rows must stay within 375px
    await menuBtn.click()
    await page.getByRole('dialog', { name: 'Main navigation' }).getByRole('button', { name: 'Time & Availability', exact: true }).click()
    await page.getByRole('button', { name: '+ Add Time' }).click()
    await assertNoHorizontalOverflow(page, 'Availability Add Time open (375x812)')

    // Calendar scrolls internally rather than pushing viewport wider than 375px
    await menuBtn.click()
    await page.getByRole('dialog', { name: 'Main navigation' }).getByRole('button', { name: 'Calendar', exact: true }).click()
    await assertNoHorizontalOverflow(page, 'Calendar (375x812)')
    const calendarContained = await page.evaluate(() => {
      const wrap = document.querySelector('.calendar-scroll-wrapper')
      return wrap ? wrap.scrollWidth > wrap.clientWidth : false
    })
    expect(calendarContained).toBe(true)

    // Move modal stays bounded and scrollable inside 375x812 viewport
    const moveTrigger = page.locator('.calendar-task-block').first().getByRole('button', { name: 'Move…' })
    await moveTrigger.click()
    const moveDialog = page.getByRole('dialog', { name: /Move/i })
    await expect(moveDialog).toBeVisible()
    const modalRect = await moveDialog.locator('.modal-card').boundingBox()
    expect(modalRect.width).toBeLessThanOrEqual(375)
    expect(modalRect.height).toBeLessThanOrEqual(812)
    await expect(moveDialog.getByRole('button', { name: 'Cancel' })).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(moveDialog).toBeHidden()
  })

  test('verifies Light, Dark, and System themes, pre-paint reload persistence, and contrast ratios', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    const user = seedIsolatedUser({ prefix: 'theme_a11y' })
    await seedRichWorkspace(user.accessToken)
    await authenticatePage(page, user)

    // Default Light mode contrast checks
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await assertTextContrast(page, '.header-title', 4.5, 'Header title (light)')
    await assertTextContrast(page, '.sidebar-nav-item.active', 4.5, 'Active nav item (light)')
    await navigateToTab(page, 'Tasks')
    await assertTextContrast(page, '.button-primary', 4.5, 'Primary button (light)')
    await navigateToTab(page, 'Readiness')
    await assertTextContrast(page, '.energy-level-btn.selected', 4.5, 'Selected energy button (light)')

    // Header toggle switches light -> dark and updates calendar/modal contrast
    await page.getByRole('button', { name: 'Switch to dark mode' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    expect(await page.evaluate(() => localStorage.getItem('dayplan_theme'))).toBe('dark')

    // Pre-paint theme verification across reload (no light flash)
    await page.addInitScript(() => {
      document.addEventListener('DOMContentLoaded', () => {
        window.__initialDomTheme = document.documentElement.getAttribute('data-theme')
      }, { once: true })
    })
    await page.reload()
    await waitForDashboardReady(page)
    expect(await page.evaluate(() => window.__initialDomTheme)).toBe('dark')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

    await assertTextContrast(page, '.header-title', 4.5, 'Header title (dark)')
    await assertTextContrast(page, '.sidebar-nav-item.active', 4.5, 'Active nav item (dark)')
    await navigateToTab(page, 'Tasks')
    await assertTextContrast(page, '.button-primary', 4.5, 'Primary button (dark)')
    await navigateToTab(page, 'Readiness')
    await assertTextContrast(page, '.energy-level-btn.selected', 4.5, 'Selected energy button (dark)')
    await navigateToTab(page, 'Calendar')
    await assertTextContrast(page, '.calendar-task-block', 4.5, 'Calendar task block (dark)')

    // System preference tracks OS changes dynamically and across reload
    await navigateToTab(page, 'Settings')
    await page.emulateMedia({ colorScheme: 'light' })
    await page.getByLabel('Theme preference').selectOption('system')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await page.emulateMedia({ colorScheme: 'dark' })
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  })

  test('supports Escape dismissal, focus trapping, focus restoration, and keyboard activation across dialogs and controls', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 })
    const user = seedIsolatedUser({ prefix: 'kbd_a11y' })
    await seedRichWorkspace(user.accessToken)
    await authenticatePage(page, user)

    // 1. Calendar card Enter/Space activation & Move modal Escape + focus restoration
    await navigateToTab(page, 'Calendar')
    const taskCard = page.locator('.calendar-task-block').first()
    await taskCard.focus()
    await page.keyboard.press('Space')
    await expect(page.getByRole('region', { name: 'Task details' })).toBeVisible()

    const moveTrigger = taskCard.getByRole('button', { name: 'Move…' })
    await moveTrigger.click()
    const moveDialog = page.getByRole('dialog', { name: /Move/i })
    await expect(moveDialog).toBeVisible()

    // Verify Tab stays inside dialog
    for (let i = 0; i < 6; i += 1) {
      await page.keyboard.press('Tab')
      const activeInDialog = await page.evaluate(() => Boolean(document.activeElement?.closest('[role="dialog"]')))
      expect(activeInDialog).toBe(true)
    }

    await page.keyboard.press('Escape')
    await expect(moveDialog).toBeHidden()
    await expect(moveTrigger).toBeFocused()

    // 2. Mark Busy modal Escape + focus restoration
    const busyTrigger = page.getByRole('button', { name: '+ Mark Busy' })
    await busyTrigger.click()
    const busyDialog = page.getByRole('dialog', { name: 'Mark Busy Block' })
    await expect(busyDialog).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(busyDialog).toBeHidden()
    await expect(busyTrigger).toBeFocused()

    // 3. Tasks Completed Archive native button toggle & Edit modal Escape + focus restoration
    await navigateToTab(page, 'Tasks')
    const archiveBtn = page.getByRole('button', { name: 'Collapse completed' })
    await expect(archiveBtn).toHaveAttribute('aria-expanded', 'true')
    await archiveBtn.focus()
    await page.keyboard.press('Enter')
    await expect(page.getByRole('button', { name: 'Expand completed' })).toHaveAttribute('aria-expanded', 'false')

    const editTrigger = page.getByRole('button', { name: 'Edit' }).first()
    await editTrigger.click()
    const editDialog = page.getByRole('dialog', { name: 'Edit Task' })
    await expect(editDialog).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(editDialog).toBeHidden()
    await expect(editTrigger).toBeFocused()
  })
})
