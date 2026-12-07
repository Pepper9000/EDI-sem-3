import { expect, test } from '@playwright/test'
import {
  authenticatePage,
  localDateOffset,
  navigateToTab,
  seedIsolatedUser,
} from './helpers/testEnv.js'

test.describe('Tasks & Recurrence Workflows', () => {
  test('creates, validates notes limit, edits, completes, reopens, and deletes a task', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'tasks' })
    await authenticatePage(page, user)
    await navigateToTab(page, 'Tasks')

    await expect(page.getByText('No active tasks in your queue.')).toBeVisible()

    // Check 500-char notes counter and client maxLength enforcement
    const longNote = 'n'.repeat(505)
    await page.getByLabel('Task name').fill('Draft Architecture Spec')
    const durationInput = page.getByLabel('Duration (mins)')
    await durationInput.fill('45')
    await page.getByLabel('Deadline (optional)').fill(localDateOffset(1))
    await page.getByPlaceholder('Context, links, or instructions (max 500 characters)...').fill(longNote)
    await expect(page.getByText('500 / 500')).toBeVisible()

    await page.getByRole('button', { name: '+ Add Task' }).click()
    await expect(page.getByRole('heading', { name: 'Tasks Awaiting Execution (1)' })).toBeVisible()
    await expect(page.getByText('Draft Architecture Spec')).toBeVisible()

    await page.reload()
    await navigateToTab(page, 'Tasks')
    await expect(page.getByText('Draft Architecture Spec')).toBeVisible()

    // Edit task
    await page.getByRole('button', { name: 'Edit' }).click()
    const editDialog = page.getByRole('dialog', { name: 'Edit Task' })
    await expect(editDialog).toBeVisible()
    await editDialog.getByLabel('Task name').fill('Final Architecture Spec')
    await editDialog.getByLabel(/Duration/i).fill('60')
    await editDialog.getByRole('button', { name: 'Save changes' }).click()

    await expect(editDialog).toBeHidden()
    await expect(page.getByText('Final Architecture Spec')).toBeVisible()
    await expect(page.getByText('1h', { exact: true }).first()).toBeVisible()

    // Complete -> verify in Completed archive & History -> Reopen
    await page.getByRole('checkbox', { name: 'Mark "Final Architecture Spec" completed' }).click()
    await expect(page.getByRole('heading', { name: 'Completed Tasks (1)' })).toBeVisible()

    await navigateToTab(page, 'History')
    await expect(page.getByText('Final Architecture Spec')).toBeVisible()

    await navigateToTab(page, 'Tasks')
    await page.getByRole('button', { name: 'Reopen' }).click()
    await expect(page.getByRole('heading', { name: 'Tasks Awaiting Execution (1)' })).toBeVisible()

    // Delete: cancel then confirm
    page.once('dialog', (dialog) => dialog.dismiss())
    await page.getByRole('button', { name: 'Delete' }).click()
    await expect(page.getByText('Final Architecture Spec')).toBeVisible()

    page.once('dialog', (dialog) => dialog.accept())
    await page.getByRole('button', { name: 'Delete' }).click()
    await expect(page.getByText('No active tasks in your queue.')).toBeVisible()
  })

  test('creates daily and weekly recurring tasks and handles occurrence vs future-series edit and delete', async ({ page }) => {
    const user = seedIsolatedUser({ prefix: 'recur' })
    await authenticatePage(page, user)
    await navigateToTab(page, 'Tasks')

    // 1. Daily count-limited series (3 occurrences across horizon)
    await page.getByLabel('Task name').fill('Daily Review')
    await page.getByLabel('Duration (mins)').fill('30')
    await page.getByRole('checkbox', { name: 'Repeat task' }).check()
    await page.getByLabel('Ends').selectOption('count')
    await page.getByLabel('Maximum occurrences').fill('3')
    await page.getByRole('button', { name: '+ Add Task' }).click()

    await expect(page.getByRole('heading', { name: 'Tasks Awaiting Execution (3)' })).toBeVisible()
    await expect(page.getByText('Daily Review', { exact: true })).toHaveCount(3)

    // Cancel recurrence edit scope dialog -> leaves series untouched
    await page.getByRole('button', { name: 'Edit' }).first().click()
    const scopeDialog = page.getByRole('dialog', { name: /Choose what to edit/i })
    await expect(scopeDialog).toBeVisible()
    await scopeDialog.getByRole('button', { name: 'Cancel' }).click()
    await expect(scopeDialog).toBeHidden()
    await expect(page.getByText('Daily Review', { exact: true })).toHaveCount(3)

    // Edit single occurrence only
    await page.getByRole('button', { name: 'Edit' }).first().click()
    await scopeDialog.getByRole('button', { name: 'Edit this occurrence' }).click()
    const editDialog = page.getByRole('dialog', { name: 'Edit Task' })
    await editDialog.getByLabel('Task name').fill('Daily Review Exception')
    await editDialog.getByRole('button', { name: 'Save changes' }).click()
    await expect(editDialog).toBeHidden()

    await expect(page.getByText('Daily Review Exception', { exact: true })).toHaveCount(1)
    await expect(page.getByText('Daily Review', { exact: true })).toHaveCount(2)

    // Edit this and future series
    await page.getByRole('button', { name: 'Edit' }).nth(1).click()
    await scopeDialog.getByRole('button', { name: 'Edit this and future' }).click()
    await editDialog.getByLabel('Task name').fill('Daily Series Updated')
    await editDialog.getByRole('button', { name: 'Save series changes' }).click()
    await expect(editDialog).toBeHidden()
    await expect(page.getByText('Daily Series Updated')).toHaveCount(3)

    // 2. Weekly recurrence creation with selected weekdays
    await page.getByLabel('Task name').fill('Weekly Sync Prep')
    await page.getByLabel('Duration (mins)').fill('30')
    await page.getByRole('checkbox', { name: 'Repeat task' }).check()
    await page.getByRole('combobox', { name: /Repeat/ }).selectOption('weekly')
    await page.getByRole('checkbox', { name: 'Mon' }).check()
    await page.getByRole('checkbox', { name: 'Wed' }).check()
    await page.getByRole('checkbox', { name: 'Fri' }).check()
    await page.getByRole('button', { name: '+ Add Task' }).click()

    await expect(page.getByText('Weekly Sync Prep').first()).toBeVisible()

    // 3. Delete single occurrence vs future series
    await page.getByRole('button', { name: 'Delete' }).first().click()
    const deleteScopeDialog = page.getByRole('dialog', { name: /Choose what to delete/i })
    await expect(deleteScopeDialog).toBeVisible()
    await deleteScopeDialog.getByRole('button', { name: 'Cancel' }).click()
    await expect(page.getByText('Daily Series Updated')).toHaveCount(3)

    await page.getByRole('button', { name: 'Delete' }).first().click()
    await deleteScopeDialog.getByRole('button', { name: 'Delete this occurrence' }).click()
    await expect(page.getByText('Daily Series Updated')).toHaveCount(2)

    await page.getByRole('button', { name: 'Delete' }).first().click()
    await deleteScopeDialog.getByRole('button', { name: 'Delete this and future' }).click()
    await expect(page.getByText('Daily Series Updated')).toHaveCount(0)
    await expect(page.getByText('Weekly Sync Prep').first()).toBeVisible()
  })
})
