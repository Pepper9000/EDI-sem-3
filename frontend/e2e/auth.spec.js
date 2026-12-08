import { expect, test } from '@playwright/test'
import {
  DEFAULT_TEST_PASSWORD,
  apiRequestAs,
  navigateToTab,
  seedIsolatedUser,
  uniqueUsername,
} from './helpers/testEnv.js'

test.describe('Authentication & Multi-Tenant Isolation', () => {
  test('validates registration password length, registers user, persists session across reload, and logs out', async ({ page }) => {
    const username = uniqueUsername('reg')
    await page.goto('/')
    await page.getByRole('button', { name: 'Enter Workspace' }).click()

    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    await page.getByRole('button', { name: 'Create one' }).click()
    await expect(page.getByRole('heading', { name: 'Create an Account' })).toBeVisible()

    await page.getByLabel('Username').fill(username)
    await page.getByLabel('Email (optional)').fill(`${username}@example.com`)
    await page.getByLabel('Password').fill('tooshort123')
    await page.getByRole('button', { name: 'Create Account' }).click()

    await expect(page.getByRole('alert')).toHaveText('Password must be at least 12 characters long.')

    await page.getByLabel('Password').fill(DEFAULT_TEST_PASSWORD)
    await page.getByRole('button', { name: 'Create Account' }).click()

    await expect(page.getByRole('heading', { name: "Today's Briefing" })).toBeVisible()
    await expect(page.locator('.header-account-name').getByText(username, { exact: true })).toBeVisible()

    await page.reload()
    await expect(page.getByRole('heading', { name: "Today's Briefing" })).toBeVisible()
    await expect(page.locator('.header-account-name').getByText(username, { exact: true })).toBeVisible()

    await page.getByRole('button', { name: `Account menu for ${username}` }).click()
    await page.getByRole('menuitem', { name: 'Log out' }).click()

    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    const storedTokens = await page.evaluate(() => ({
      access: sessionStorage.getItem('dayplan_access_token'),
      refresh: sessionStorage.getItem('dayplan_refresh_token'),
    }))
    expect(storedTokens.access).toBeNull()
    expect(storedTokens.refresh).toBeNull()

    await page.reload()
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
  })

  test('rejects invalid login credentials and signs in valid user', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'login' })
    await page.goto('/')
    await page.getByRole('button', { name: 'Enter Workspace' }).click()

    await page.getByLabel('Username').fill(user.username)
    await page.getByLabel('Password').fill('WrongPassword999!')
    await page.getByRole('button', { name: 'Sign In' }).click()
    await expect(page.getByRole('alert')).toContainText('Invalid username or password')

    await page.getByLabel('Password').fill(user.password)
    await page.getByRole('button', { name: 'Sign In' }).click()

    await expect(page.getByRole('heading', { name: "Today's Briefing" })).toBeVisible()
    await expect(page.locator('.header-account-name').getByText(user.username, { exact: true })).toBeVisible()

    await page.reload()
    await expect(page.getByRole('heading', { name: "Today's Briefing" })).toBeVisible()
  })

  test('refreshes expired access token transparently and signs out when refresh token is expired', async ({ page }) => {
    const validRefreshUser = seedIsolatedUser({
      prefix: 'refresh_ok',
      accessExpireSeconds: -30,
      refreshExpireSeconds: 3600,
    })

    await page.goto('/')
    await page.evaluate(
      ([access, refresh]) => {
        sessionStorage.setItem('dayplan_access_token', access)
        sessionStorage.setItem('dayplan_refresh_token', refresh)
      },
      [validRefreshUser.accessToken, validRefreshUser.refreshToken],
    )

    // Refreshing / keeps Narrative Overview visible while silently refreshing tokens
    await page.reload()
    await expect(page.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeVisible()
    await page.getByRole('button', { name: 'Enter Workspace' }).click()
    await expect(page.getByRole('heading', { name: "Today's Briefing" })).toBeVisible()
    await expect(page.locator('.header-account-name').getByText(validRefreshUser.username, { exact: true })).toBeVisible()

    const refreshedAccess = await page.evaluate(() => sessionStorage.getItem('dayplan_access_token'))
    expect(refreshedAccess).toBeTruthy()
    expect(refreshedAccess).not.toBe(validRefreshUser.accessToken)

    // Now simulate an expired refresh token alongside an expired access token inside /today
    const expiredSessionUser = seedIsolatedUser({
      prefix: 'refresh_exp',
      accessExpireSeconds: -30,
      refreshExpireSeconds: -30,
    })

    await page.evaluate(
      ([access, refresh]) => {
        sessionStorage.setItem('dayplan_access_token', access)
        sessionStorage.setItem('dayplan_refresh_token', refresh)
      },
      [expiredSessionUser.accessToken, expiredSessionUser.refreshToken],
    )

    await page.reload()
    await expect(page.getByRole('heading', { name: 'Sign in to DayPlan' })).toBeVisible()
    const tokensAfterExpiry = await page.evaluate(() => ({
      access: sessionStorage.getItem('dayplan_access_token'),
      refresh: sessionStorage.getItem('dayplan_refresh_token'),
    }))
    expect(tokensAfterExpiry.access).toBeNull()
    expect(tokensAfterExpiry.refresh).toBeNull()
  })

  test('isolates User A and User B tasks in separate browser contexts', async ({ browser }) => {
    const userA = seedIsolatedUser({ prefix: 'iso_a' })
    const userB = seedIsolatedUser({ prefix: 'iso_b' })

    await apiRequestAs(userA.accessToken, 'POST', '/tasks', {
      name: 'User A Confidential Task',
      difficulty: 3,
      duration: 45,
      importance: 4,
    })

    const contextA = await browser.newContext()
    const contextB = await browser.newContext()
    const pageA = await contextA.newPage()
    const pageB = await contextB.newPage()

    try {
      await pageA.goto('/')
      await pageA.evaluate(
        ([a, r]) => {
          sessionStorage.setItem('dayplan_access_token', a)
          sessionStorage.setItem('dayplan_refresh_token', r)
        },
        [userA.accessToken, userA.refreshToken],
      )
      await pageA.goto('/today')

      await pageB.goto('/')
      await pageB.evaluate(
        ([a, r]) => {
          sessionStorage.setItem('dayplan_access_token', a)
          sessionStorage.setItem('dayplan_refresh_token', r)
        },
        [userB.accessToken, userB.refreshToken],
      )
      await pageB.goto('/today')

      await navigateToTab(pageA, 'Tasks')
      await expect(pageA.getByText('User A Confidential Task')).toBeVisible()

      await navigateToTab(pageB, 'Tasks')
      await expect(pageB.getByText('No active tasks in your queue.')).toBeVisible()
      await expect(pageB.getByText('User A Confidential Task')).toHaveCount(0)

      await pageB.getByLabel('Task name').fill('User B Private Task')
      await pageB.getByRole('button', { name: '+ Add Task' }).click()
      await expect(pageB.getByText('User B Private Task')).toBeVisible()

      await pageA.reload()
      await navigateToTab(pageA, 'Tasks')
      await expect(pageA.getByText('User A Confidential Task')).toBeVisible()
      await expect(pageA.getByText('User B Private Task')).toHaveCount(0)
    } finally {
      await contextA.close()
      await contextB.close()
    }
  })
})
