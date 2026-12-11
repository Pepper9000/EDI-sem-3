import path from 'node:path'
import zlib from 'node:zlib'
import { expect, test } from '@playwright/test'
import {
  apiRequestAs,
  authenticatePage,
  localDateOffset,
  navigateToTab,
  seedIsolatedUser,
  waitForDashboardReady,
  waitForWorkspaceReady,
} from './helpers/testEnv.js'

function createTestPngBuffer(width = 4, height = 4, rgb = [200, 67, 33]) {
  const crcTable = new Uint32Array(256)
  for (let n = 0; n < 256; n += 1) {
    let c = n
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    }
    crcTable[n] = c >>> 0
  }
  const crc32 = (buf) => {
    let c = 0xffffffff
    for (let i = 0; i < buf.length; i += 1) {
      c = crcTable[(c ^ buf[i]) & 0xff] ^ (c >>> 8)
    }
    return (c ^ 0xffffffff) >>> 0
  }
  const chunk = (type, data) => {
    const tag = Buffer.from(type, 'ascii')
    const len = Buffer.alloc(4)
    len.writeUInt32BE(data.length, 0)
    const crcBuf = Buffer.alloc(4)
    crcBuf.writeUInt32BE(crc32(Buffer.concat([tag, data])), 0)
    return Buffer.concat([len, tag, data, crcBuf])
  }
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(width, 0)
  ihdr.writeUInt32BE(height, 4)
  ihdr[8] = 8
  ihdr[9] = 2
  const rows = []
  for (let y = 0; y < height; y += 1) {
    rows.push(0)
    for (let x = 0; x < width; x += 1) {
      rows.push(rgb[0], rgb[1], rgb[2])
    }
  }
  const idat = zlib.deflateSync(Buffer.from(rows))
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk('IHDR', ihdr),
    chunk('IDAT', idat),
    chunk('IEND', Buffer.alloc(0)),
  ])
}

test.describe('Editorial Reflow V2 — Overview, Navigation Wheel, Tasks/History & Header Menus', () => {
  test('renders Narrative Overview at /, verifies favicon loading, navigates Enter Workspace -> Today Briefing, and returns via DayPlan logo', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')

    // 1. Narrative Overview is default route with 4 chapters
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await expect(page.getByText('CHAPTER 01 / 04 · TIME')).toBeVisible()
    await expect(page.getByText('CHAPTER 02 / 04 · ENERGY')).toBeVisible()
    await expect(page.getByText('CHAPTER 03 / 04 · REFLOW')).toBeVisible()
    await expect(page.getByText('CHAPTER 04 / 04 · CONTROL')).toBeVisible()

    // Verify new DayPlan favicons & logo assets load cleanly
    for (const assetPath of ['/favicon.ico', '/favicon-32x32.png', '/favicon-16x16.png', '/dayplan-logo.png']) {
      const res = await page.request.get(assetPath)
      expect(res.status(), `${assetPath} should return 200`).toBe(200)
      const body = await res.body()
      expect(body.length, `${assetPath} should be non-empty`).toBeGreaterThan(100)
    }

    // 2. Interactive energy & reflow narrative controls
    await page.getByRole('button', { name: '5/5 Peak' }).click()
    await expect(page.getByText('94 / 100 · PEAK FOCUS')).toBeVisible()
    await page.getByRole('button', { name: /Simulate Schedule Reflow/i }).click()
    await expect(page.getByText('REFLOWED AROUND 09:00 MEETING')).toBeVisible()

    // 3. Motion toggle persists .reduced-motion across reload
    await page.getByRole('button', { name: 'Motion: On' }).click()
    await expect(page.locator('html')).toHaveClass(/reduced-motion/)
    await page.reload()
    await expect(page.locator('html')).toHaveClass(/reduced-motion/)
    await page.getByRole('button', { name: 'Motion: Reduced' }).click()
    await expect(page.locator('html')).not.toHaveClass(/reduced-motion/)

    // 4. Enter Workspace -> Auth -> back to Overview
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await page.getByRole('button', { name: /Editorial Overview/i }).click()
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()

    // 5. Authenticate and verify Today's Briefing + DayPlan logo returns to Overview
    const user = seedIsolatedUser({ prefix: 'v2_brief' })
    const today = localDateOffset(0)
    await apiRequestAs(user.accessToken, 'POST', '/availability', {
      date: today,
      start_time: '08:00',
      end_time: '21:00',
    })
    await apiRequestAs(user.accessToken, 'POST', '/readiness', {
      energy: 4,
      sleep_hours: 7.5,
      date: today,
    })
    await apiRequestAs(user.accessToken, 'POST', '/tasks', {
      name: 'Finalize Editorial Architecture Notes',
      difficulty: 4,
      duration: 60,
      importance: 5,
      deadline: localDateOffset(1),
    })

    await authenticatePage(page, user)
    await waitForDashboardReady(page)

    if (process.env.REDESIGN_SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(process.env.REDESIGN_SCREENSHOT_DIR, 'v2_today_desktop.png') })
    }

    await expect(page.getByRole('heading', { name: "Today's Briefing", level: 1 })).toBeVisible()
    await expect(page.locator('.focus-task-title')).toHaveText('Finalize Editorial Architecture Notes')
    // No permanent sidebar exists in the workspace
    await expect(page.locator('#main-navigation-sidebar')).toHaveCount(0)
    // No redundant account strip inside Today's Briefing
    await expect(page.locator('.today-profile-strip')).toHaveCount(0)

    // Clicking DayPlan logo returns to Narrative Overview at /, and refreshing / stays on Narrative Overview
    await page.getByRole('button', { name: 'DayPlan Narrative Overview' }).click()
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await expect(page).toHaveURL(/\/$/)

    await page.reload()
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await expect(page).toHaveURL(/\/$/)

    // Enter Workspace takes authenticated user directly to Today's Briefing without login
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: "Today's Briefing", level: 1 })).toBeVisible()
    await expect(page).toHaveURL(/\/today$/)
  })

  test('displays Narrative Overview on / for both unauthenticated and authenticated users without auto-redirect and preserves direct workspace routes', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })

    // 1. Unauthenticated open & refresh of / displays Narrative Overview
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await page.reload()
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()

    // Unauthenticated Enter Workspace directs through login, then lands on Today's Briefing
    const user = seedIsolatedUser({ prefix: 'landing_v2' })
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await page.getByLabel('Username').fill(user.username)
    await page.getByLabel('Password').fill(user.password)
    await page.getByRole('button', { name: 'Sign In' }).click()
    await waitForDashboardReady(page)
    await expect(page).toHaveURL(/\/today$/)

    // 2. Authenticated open & refresh of / keeps Narrative Overview visible (no auto-redirect)
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await expect(page).toHaveURL(/\/$/)

    await page.reload()
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await expect(page).toHaveURL(/\/$/)
    // Wait briefly to confirm session restoration does not auto-redirect away from /
    await page.waitForTimeout(300)
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()

    // Authenticated Enter Workspace takes user directly to Today's Briefing
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: "Today's Briefing", level: 1 })).toBeVisible()
    await expect(page).toHaveURL(/\/today$/)

    // 3. Direct navigation to authenticated workspace routes (/tasks, /history) works directly
    await page.goto('/tasks')
    await expect(page.getByRole('heading', { name: 'Tasks & History', level: 1 })).toBeVisible()
    await expect(page.getByRole('tab', { name: /Active Tasks/i })).toHaveAttribute('aria-selected', 'true')

    await page.goto('/history')
    await expect(page.getByRole('heading', { name: 'Tasks & History', level: 1 })).toBeVisible()
    await expect(page.getByRole('tab', { name: /History/i })).toHaveAttribute('aria-selected', 'true')
  })

  test('operates rotating navigation wheel (hover proximity, mouse wheel scroll, keyboard, mobile touch), Tasks/History tabs, Kebab and Account menus', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    const user = seedIsolatedUser({ prefix: 'v2_wheel' })
    await authenticatePage(page, user)

    const wheelPanel = page.locator('#navigation-wheel-panel')
    await expect(wheelPanel).toHaveAttribute('aria-hidden', 'true')

    // 1. Cursor proximity at left edge reveals wheel
    await page.mouse.move(10, 420)
    await expect(wheelPanel).toHaveAttribute('aria-hidden', 'false')

    // Only one prominent label is rendered at a time
    await expect(wheelPanel.locator('.wheel-selected-label')).toHaveText('TODAY')
    await expect(wheelPanel.getByText('CALENDAR')).toHaveCount(0)

    // 2. Mouse-wheel scroll rotates smoothly one item at a time
    await page.mouse.move(260, 420)
    await page.mouse.wheel(0, 120)
    await expect(wheelPanel.locator('.wheel-selected-label')).toHaveText('CALENDAR')
    await page.waitForTimeout(260)
    await page.mouse.wheel(0, 120)
    await expect(wheelPanel.locator('.wheel-selected-label')).toHaveText('TASKS')

    if (process.env.REDESIGN_SCREENSHOT_DIR) {
      await page.waitForTimeout(360)
      await page.screenshot({ path: path.join(process.env.REDESIGN_SCREENSHOT_DIR, 'v2_wheel_desktop.png') })
    }

    // Leaving wheel area closes hover-opened wheel
    await page.mouse.move(700, 420)
    await expect(wheelPanel).toHaveAttribute('aria-hidden', 'true')

    // 3. Keyboard navigation via trigger button: ArrowDown, Enter, Escape focus restoration
    const wheelTrigger = page.getByRole('button', { name: /Open navigation wheel/i })
    await wheelTrigger.click()
    await expect(wheelPanel).toHaveAttribute('aria-hidden', 'false')
    await page.keyboard.press('ArrowDown')
    await expect(wheelPanel.locator('.wheel-selected-label')).toHaveText('CALENDAR')
    await page.keyboard.press('ArrowDown')
    await expect(wheelPanel.locator('.wheel-selected-label')).toHaveText('TASKS')
    await page.keyboard.press('Escape')
    await expect(wheelPanel).toHaveAttribute('aria-hidden', 'true')
    await expect(wheelTrigger).toBeFocused()

    // Reopen and navigate to Tasks via Enter
    await wheelTrigger.click()
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Enter')
    await expect(page.getByRole('heading', { name: 'Tasks & History', level: 1 })).toBeVisible()

    // 4. Tasks | History switching preserves unsaved task form draft
    await page.getByLabel('Task name').fill('Unsaved Editorial Draft')
    await page.getByRole('tab', { name: /History/i }).click()
    await expect(page.getByRole('heading', { name: /Completed Tasks & Execution Log/i })).toBeVisible()
    await page.getByRole('tab', { name: /Active Tasks/i }).click()
    await expect(page.getByLabel('Task name')).toHaveValue('Unsaved Editorial Draft')
    if (process.env.REDESIGN_SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(process.env.REDESIGN_SCREENSHOT_DIR, 'v2_tasks_desktop.png') })
    }

    // 5. Kebab menu: Theme, Motion, Settings
    await page.getByRole('button', { name: 'Workspace settings menu' }).click()
    if (process.env.REDESIGN_SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(process.env.REDESIGN_SCREENSHOT_DIR, 'v2_kebab_desktop.png') })
    }
    await page.getByRole('menuitemradio', { name: 'Dark' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await page.getByRole('menuitemcheckbox', { name: /Full motion/i }).click()
    await expect(page.locator('html')).toHaveClass(/reduced-motion/)
    await page.getByRole('menuitem', { name: /Settings/i }).click()
    await expect(page.getByRole('heading', { name: 'Settings', level: 1 })).toBeVisible()

    // Restore light + motion for mobile verification
    await page.getByRole('button', { name: 'Workspace settings menu' }).click()
    await page.getByRole('menuitemradio', { name: 'Light' }).click()
    await page.getByRole('menuitemcheckbox', { name: /Reduced motion/i }).click()
    await page.keyboard.press('Escape')

    // 6. Mobile viewport wheel navigation with tap trigger & previous/next controls
    await page.setViewportSize({ width: 375, height: 812 })
    if (process.env.REDESIGN_SCREENSHOT_DIR) {
      await page.screenshot({ path: path.join(process.env.REDESIGN_SCREENSHOT_DIR, 'v2_settings_mobile.png') })
    }
    await wheelTrigger.click()
    await expect(wheelPanel).toHaveAttribute('aria-hidden', 'false')
    await wheelPanel.getByRole('button', { name: 'Next destination' }).click()
    await expect(wheelPanel.locator('.wheel-selected-label')).toHaveText('CALENDAR')
    if (process.env.REDESIGN_SCREENSHOT_DIR) {
      await page.waitForTimeout(360)
      await page.screenshot({ path: path.join(process.env.REDESIGN_SCREENSHOT_DIR, 'v2_wheel_mobile.png') })
    }
    await wheelPanel.getByRole('button', { name: 'Open 02 Calendar' }).click()
    await expect(page.getByRole('heading', { name: '7-Day Calendar', level: 1 })).toBeVisible()

    // 7. Upper-right Account menu displays user email & Log out
    await page.getByRole('button', { name: `Account menu for ${user.username}` }).click()
    await expect(page.getByRole('menu', { name: 'Account menu' })).toContainText(`${user.username}@example.com`)
    await page.getByRole('menuitem', { name: 'Log out' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
  })

  test('preserves Editorial light/dark theme tokens and progressive scroll reveals', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()

    await page.locator('#chapter-03').scrollIntoViewIfNeeded()
    await expect(page.locator('#chapter-03')).toHaveClass(/is-revealed/)
    await page.locator('#chapter-04').scrollIntoViewIfNeeded()
    await expect(page.locator('#chapter-04')).toHaveClass(/is-revealed/)
    await page.evaluate(() => window.scrollTo(0, 0))

    await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
    await expect
      .poll(() => page.evaluate(() => getComputedStyle(document.body).backgroundColor))
      .toBe('rgb(247, 244, 238)')

    await page.getByRole('button', { name: 'Switch to dark mode' }).click()
    await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
    await expect
      .poll(() => page.evaluate(() => getComputedStyle(document.body).backgroundColor))
      .toBe('rgb(20, 19, 17)')

    if (process.env.REDESIGN_SCREENSHOT_DIR) {
      const outDir = process.env.REDESIGN_SCREENSHOT_DIR
      await page.screenshot({ path: path.join(outDir, 'v2_homepage_dark.png'), fullPage: true })
      await page.getByRole('button', { name: 'Switch to light mode' }).click()
      await expect(page.locator('html')).toHaveAttribute('data-theme', 'light')
      await page.screenshot({ path: path.join(outDir, 'v2_homepage_light.png'), fullPage: true })
    }
  })

  test('V3 polish: removes paper crumpling, uses pointer-transparent cursor aura, and highlights buttons without tilt', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto('/')

    // 1. Paper crumpling layer is gone; cursor aura is present and pointer-transparent
    await expect(page.locator('.paper-texture-layer')).toHaveCount(0)
    const aura = page.locator('.cursor-aura-layer')
    await expect(aura).toHaveCount(1)
    expect(await aura.evaluate((el) => getComputedStyle(el).pointerEvents)).toBe('none')

    // Moving pointer updates CSS aura variables without blocking CTA clicks
    await page.mouse.move(420, 320)
    await expect
      .poll(() => aura.evaluate((el) => el.style.getPropertyValue('--aura-x')))
      .toBe('420px')

    // 2. Hovering buttons shows non-rotated highlight transform (zero skew/rotate)
    const ctaBtn = page.getByRole('button', { name: 'Enter Workspace' })
    await ctaBtn.hover()
    await page.waitForTimeout(220)
    const hoverMatrix = await ctaBtn.evaluate((el) => getComputedStyle(el).transform)
    if (hoverMatrix !== 'none') {
      const match = hoverMatrix.match(/^matrix\(([^)]+)\)$/)
      expect(match).not.toBeNull()
      const [, b, c] = match[1].split(',').map((v) => parseFloat(v.trim()))
      expect(Math.abs(b)).toBeLessThan(0.001)
      expect(Math.abs(c)).toBeLessThan(0.001)
    }

    // Reduced motion hides cursor aura
    await page.getByRole('button', { name: 'Motion: On' }).click()
    await expect(page.locator('html')).toHaveClass(/reduced-motion/)
    await expect(page.locator('.cursor-aura-layer')).toHaveCount(0)
    await page.getByRole('button', { name: 'Motion: Reduced' }).click()
  })

  test('V3 profile picture: uploads, previews, saves, persists across reload and re-login, replaces, removes, and isolates across users', async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 })
    const userA = seedIsolatedUser({ prefix: 'v3_avatar_a' })
    const userB = seedIsolatedUser({ prefix: 'v3_avatar_b' })
    await authenticatePage(page, userA)
    await navigateToTab(page, 'Settings')

    const headerAvatarImg = page.locator('.header-account-avatar img.account-avatar-img')
    await expect(headerAvatarImg).toHaveCount(0)

    const pngOne = createTestPngBuffer(8, 6, [200, 67, 33])
    const fileInput = page.getByLabel('Choose profile picture file')
    await fileInput.setInputFiles({
      name: 'avatar-one.png',
      mimeType: 'image/png',
      buffer: pngOne,
    })

    await expect(page.getByAltText('Selected profile picture preview')).toBeVisible()
    await page.getByRole('button', { name: 'Save picture' }).click()
    await expect(headerAvatarImg).toBeVisible()
    const savedSrcOne = await headerAvatarImg.getAttribute('src')
    expect(savedSrcOne).toMatch(/^data:image\//)

    // Persists after page reload on /settings
    await page.reload()
    await waitForWorkspaceReady(page)
    await expect(headerAvatarImg).toBeVisible()
    expect(await headerAvatarImg.getAttribute('src')).toBe(savedSrcOne)

    // Persists after logout + login
    await page.getByRole('button', { name: `Account menu for ${userA.username}` }).click()
    await page.getByRole('menuitem', { name: 'Log out' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()

    await page.getByLabel('Username').fill(userA.username)
    await page.getByLabel('Password').fill(userA.password)
    await page.getByRole('button', { name: 'Sign In' }).click()
    await waitForDashboardReady(page)
    await expect(headerAvatarImg).toBeVisible()

    // Navigate to Settings and replace with second PNG
    await navigateToTab(page, 'Settings')
    const pngTwo = createTestPngBuffer(6, 8, [13, 128, 124])
    await page.getByLabel('Choose profile picture file').setInputFiles({
      name: 'avatar-two.png',
      mimeType: 'image/png',
      buffer: pngTwo,
    })
    await page.getByRole('button', { name: 'Save picture' }).click()
    await expect
      .poll(() => headerAvatarImg.getAttribute('src'))
      .not.toBe(savedSrcOne)

    // Verify User B isolation via API/context check & remove picture restores initials
    const userBMe = await apiRequestAs(userB.accessToken, 'GET', '/auth/me')
    expect(userBMe.profile_picture).toBeNull()

    await page.getByRole('button', { name: 'Remove picture' }).click()
    await expect(headerAvatarImg).toHaveCount(0)
    await expect(page.locator('.header-account-avatar')).toHaveText(userA.username.charAt(0).toUpperCase())
  })
})
