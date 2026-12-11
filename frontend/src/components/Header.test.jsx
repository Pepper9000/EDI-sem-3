import React from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Header } from './Header'

describe('Header', () => {
  it('renders logo overview button, title, eyebrow, and active date with Today suffix', () => {
    const onOpenOverview = vi.fn()
    render(
      <Header
        activePage="today"
        activeDate="2026-12-07"
        activeIsToday={true}
        statusMessage="Plan ready"
        error=""
        theme="light"
        themePreference="light"
        currentUser={{ username: 'alice' }}
        onOpenOverview={onOpenOverview}
      />,
    )

    expect(screen.getByText('DAILY OVERVIEW')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: "Today's Briefing" })).toBeInTheDocument()
    expect(screen.getByText('2026-12-07 (Today)')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Plan ready')
    expect(screen.getByRole('button', { name: 'DayPlan Narrative Overview' })).toBeInTheDocument()
  })

  it('shows error alert instead of status pill when error is present and omits Today suffix for future dates', () => {
    render(
      <Header
        activePage="settings"
        activeDate="2026-12-09"
        activeIsToday={false}
        statusMessage="Plan ready"
        error="Unable to save"
        theme="dark"
        themePreference="dark"
        currentUser={{ username: 'alice' }}
      />,
    )

    expect(screen.getByRole('heading', { name: 'Settings' })).toBeInTheDocument()
    expect(screen.getByText('2026-12-09')).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Unable to save')
  })

  it('operates upper-right Account menu (profile, settings, logout) and Kebab menu (settings, theme, motion) with Escape and outside-click dismissal', async () => {
    const user = userEvent.setup()
    const onNavigate = vi.fn()
    const onOpenOverview = vi.fn()
    const onLogout = vi.fn()
    const setThemePreference = vi.fn()
    const onToggleMotion = vi.fn()

    render(
      <div>
        <div data-testid="outside-area">Outside</div>
        <Header
          activePage="tasks"
          activeDate="2026-12-07"
          activeIsToday={true}
          theme="light"
          themePreference="light"
          setThemePreference={setThemePreference}
          motionReduced={false}
          onToggleMotion={onToggleMotion}
          onOpenOverview={onOpenOverview}
          onNavigate={onNavigate}
          currentUser={{ username: 'alice' }}
          onLogout={onLogout}
        />
      </div>,
    )

    // DayPlan logo returns to Narrative Overview
    await user.click(screen.getByRole('button', { name: 'DayPlan Narrative Overview' }))
    expect(onOpenOverview).toHaveBeenCalledTimes(1)

    // Account menu
    const accountTrigger = screen.getByRole('button', { name: 'Account menu for alice' })
    await user.click(accountTrigger)
    expect(accountTrigger).toHaveAttribute('aria-expanded', 'true')
    const accountMenu = screen.getByRole('menu', { name: 'Account menu' })
    expect(accountMenu).toHaveTextContent('alice')
    expect(accountMenu).toHaveTextContent('Standard Account')

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('menu', { name: 'Account menu' })).not.toBeInTheDocument()
    expect(accountTrigger).toHaveFocus()

    await user.click(accountTrigger)
    await user.click(screen.getByRole('menuitem', { name: 'Log out' }))
    expect(onLogout).toHaveBeenCalledTimes(1)

    // Kebab menu
    const kebabTrigger = screen.getByRole('button', { name: 'Workspace settings menu' })
    await user.click(kebabTrigger)
    expect(kebabTrigger).toHaveAttribute('aria-expanded', 'true')

    await user.click(screen.getByRole('menuitemradio', { name: 'Dark' }))
    expect(setThemePreference).toHaveBeenCalledWith('dark')

    await user.click(screen.getByRole('menuitemcheckbox', { name: /Full motion/i }))
    expect(onToggleMotion).toHaveBeenCalledTimes(1)

    // Outside click closes dropdown
    await user.click(screen.getByTestId('outside-area'))
    expect(screen.queryByRole('menu', { name: 'Workspace settings menu' })).not.toBeInTheDocument()

    // Reopen and navigate to Settings
    await user.click(kebabTrigger)
    await user.click(screen.getByRole('menuitem', { name: /Settings/i }))
    expect(onNavigate).toHaveBeenCalledWith('settings')
  })

  it('renders uploaded profile picture in header account trigger and dropdown when set, falling back to initials when removed', async () => {
    const user = userEvent.setup()
    const avatarUri = 'data:image/png;base64,iVBORw0KGgo='
    const { container, rerender } = render(
      <Header
        activePage="today"
        activeDate="2026-12-07"
        activeIsToday={true}
        theme="light"
        themePreference="light"
        currentUser={{ username: 'alice', profile_picture: avatarUri }}
      />,
    )

    const triggerImg = container.querySelector('.header-account-avatar img.account-avatar-img')
    expect(triggerImg).not.toBeNull()
    expect(triggerImg).toHaveAttribute('src', avatarUri)

    await user.click(screen.getByRole('button', { name: 'Account menu for alice' }))
    const dropdownImg = container.querySelector('.dropdown-account-avatar img.account-avatar-img')
    expect(dropdownImg).not.toBeNull()
    expect(dropdownImg).toHaveAttribute('src', avatarUri)

    rerender(
      <Header
        activePage="today"
        activeDate="2026-12-07"
        activeIsToday={true}
        theme="light"
        themePreference="light"
        currentUser={{ username: 'alice', profile_picture: null }}
      />,
    )

    expect(container.querySelector('.header-account-avatar img')).toBeNull()
    expect(container.querySelector('.header-account-avatar')).toHaveTextContent('A')
  })

  it('displays the authenticated user email as read-only in the Account menu and updates when switching accounts', async () => {
    const user = userEvent.setup()
    const { rerender } = render(
      <Header
        activePage="today"
        activeDate="2026-12-07"
        activeIsToday={true}
        theme="light"
        themePreference="light"
        currentUser={{ username: 'alice', email: 'alice@example.com' }}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Account menu for alice' }))
    const accountMenu = screen.getByRole('menu', { name: 'Account menu' })
    expect(accountMenu).toHaveTextContent('alice@example.com')
    expect(accountMenu.querySelector('input')).toBeNull()

    rerender(
      <Header
        activePage="today"
        activeDate="2026-12-07"
        activeIsToday={true}
        theme="light"
        themePreference="light"
        currentUser={{ username: 'bob', email: 'bob.work@example.org' }}
      />,
    )
    expect(screen.getByRole('menu', { name: 'Account menu' })).toHaveTextContent('bob.work@example.org')

    rerender(
      <Header
        activePage="today"
        activeDate="2026-12-07"
        activeIsToday={true}
        theme="light"
        themePreference="light"
        currentUser={{ username: 'legacy', email: null }}
      />,
    )
    expect(screen.getByRole('menu', { name: 'Account menu' })).toHaveTextContent('No email on account')
  })
})
