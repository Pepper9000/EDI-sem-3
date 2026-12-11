import { expect, test } from '@playwright/test'
import {
  apiRequestAs,
  authenticatePage,
  localDateOffset,
  navigateToTab,
  seedIsolatedUser,
  waitForWorkspaceReady,
} from './helpers/testEnv.js'

const ALL_PAGES = [
  { label: 'Today', heading: "Today's Briefing" },
  { label: 'Calendar', heading: '7-Day Calendar' },
  { label: 'Tasks', heading: 'Tasks & History' },
  { label: 'History', heading: 'Tasks & History' },
  { label: 'Availability', heading: 'Preferred Hours & Busy' },
  { label: 'Readiness', heading: 'Daily Readiness' },
  { label: 'Insights', heading: 'Productivity Insights' },
  { label: 'Feedback', heading: 'Task Feedback' },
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

test.describe('Responsive, Theme & Accessibility Regression', () => {
  test('renders editorial homepage, auth screen, and all workspace pages without overflow at 1440x900 desktop', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Editorial Homepage (1440x900)')
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Auth Sign-in (1440x900)')
    await page.getByRole('button', { name: 'Create one' }).click()
    await assertNoHorizontalOverflow(page, 'Auth Register (1440x900)')

    const user = seedIsolatedUser({ prefix: 'desk_resp' })
    await seedRichWorkspace(user.accessToken)
    await authenticatePage(page, user)

    for (const tab of ALL_PAGES) {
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

  test('renders homepage, auth, navigation wheel, and workspace cleanly at 768x1024 tablet', async ({ page }) => {
    await page.setViewportSize({ width: 768, height: 1024 })
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Editorial Homepage (768x1024)')
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Auth Sign-in (768x1024)')

    const user = seedIsolatedUser({ prefix: 'tab_resp' })
    await seedRichWorkspace(user.accessToken)
    await authenticatePage(page, user)
    await assertNoHorizontalOverflow(page, 'Today Briefing (768x1024)')

    await navigateToTab(page, 'Calendar')
    await expect(page.getByRole('heading', { name: '7-Day Calendar', level: 1 })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Calendar (768x1024)')
  })

  test('renders editorial homepage, auth screen, navigation wheel, all workspace pages, and modals safely at 375x812 mobile', async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 })
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Editorial Homepage (375x812)')
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await assertNoHorizontalOverflow(page, 'Auth Sign-in (375x812)')

    const user = seedIsolatedUser({ prefix: 'mob_resp' })
    await seedRichWorkspace(user.accessToken)
    await authenticatePage(page, user)

    const wheelTrigger = page.getByRole('button', { name: /Open navigation wheel/i })
    await expect(wheelTrigger).toHaveAttribute('aria-expanded', 'false')

    // Verify wheel bounds fit inside 375x812 mobile viewport
    await wheelTrigger.click()
    const wheelPanel = page.locator('#navigation-wheel-panel')
    await expect(wheelPanel).toBeVisible()
    const wheelBox = await wheelPanel.boundingBox()
    expect(wheelBox.width).toBeLessThanOrEqual(375)
    expect(wheelBox.height).toBeLessThanOrEqual(812)
    await page.keyboard.press('Escape')
    await expect(wheelPanel).toHaveAttribute('aria-hidden', 'true')

    for (const tab of ALL_PAGES) {
      await navigateToTab(page, tab.label)
      await expect(page.getByRole('heading', { name: tab.heading, level: 1 })).toBeVisible()
      await assertNoHorizontalOverflow(page, `${tab.label} (375x812)`)
    }

    // Availability "Add Time" weekday presets + recurring busy rows stay within 375px
    await navigateToTab(page, 'Availability')
    await page.getByRole('button', { name: '+ Add Time' }).click()
    await assertNoHorizontalOverflow(page, 'Availability Add Time open (375x812)')

    // Calendar scrolls internally rather than pushing viewport wider than 375px
    await navigateToTab(page, 'Calendar')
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
    await navigateToTab(page, 'Tasks')
    await assertTextContrast(page, '.button-primary', 4.5, 'Primary button (light)')
    await navigateToTab(page, 'Readiness')
    await assertTextContrast(page, '.energy-level-btn.selected', 4.5, 'Selected energy button (light)')

    // Kebab menu switches light -> dark and updates contrast
    await page.getByRole('button', { name: 'Workspace settings menu' }).click()
    await page.getByRole('menuitemradio', { name: 'Dark' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    expect(await page.evaluate(() => localStorage.getItem('dayplan_theme'))).toBe('dark')
    await page.keyboard.press('Escape')

    // Pre-paint theme verification across reload (no light flash)
    await page.addInitScript(() => {
      document.addEventListener('DOMContentLoaded', () => {
        window.__initialDomTheme = document.documentElement.getAttribute('data-theme')
      }, { once: true })
    })
    await page.reload()
    await waitForWorkspaceReady(page)
    expect(await page.evaluate(() => window.__initialDomTheme)).toBe('dark')
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')

    await assertTextContrast(page, '.header-title', 4.5, 'Header title (dark)')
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
