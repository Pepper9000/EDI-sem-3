import React from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Header } from './Header'

describe('Header', () => {
  it('renders the title, eyebrow, and active date with Today suffix when activeIsToday is true', () => {
    render(
      <Header
        activePage="today"
        activeDate="2026-12-07"
        activeIsToday={true}
        onOpenMobileNav={vi.fn()}
        statusMessage="Plan ready"
        error=""
        theme="light"
        onToggleTheme={vi.fn()}
      />,
    )

    expect(screen.getByText('DAILY OVERVIEW')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: "Today's Briefing" })).toBeInTheDocument()
    expect(screen.getByText('2026-12-07 (Today)')).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent('Plan ready')
  })

  it('shows error alert instead of status pill when error is present and omits Today suffix for future dates', () => {
    render(
      <Header
        activePage="settings"
        activeDate="2026-12-09"
        activeIsToday={false}
        onOpenMobileNav={vi.fn()}
        statusMessage="Plan ready"
        error="Unable to save"
        theme="dark"
        onToggleTheme={vi.fn()}
      />,
    )

    expect(screen.getByRole('heading', { name: 'Settings' })).toBeInTheDocument()
    expect(screen.getByText('2026-12-09')).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Unable to save')
  })

  it('invokes mobile menu and theme toggle callbacks on user clicks', async () => {
    const user = userEvent.setup()
    const onOpenMobileNav = vi.fn()
    const onToggleTheme = vi.fn()

    const { rerender } = render(
      <Header
        activePage="unknown"
        activeDate="2026-12-07"
        activeIsToday={false}
        onOpenMobileNav={onOpenMobileNav}
        theme="light"
        onToggleTheme={onToggleTheme}
      />,
    )

    expect(screen.getByRole('heading', { name: 'DayPlan' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Open navigation menu' }))
    expect(onOpenMobileNav).toHaveBeenCalledTimes(1)

    const darkBtn = screen.getByRole('button', { name: 'Switch to dark mode' })
    await user.click(darkBtn)
    expect(onToggleTheme).toHaveBeenCalledTimes(1)

    rerender(
      <Header
        activePage="tasks"
        activeDate="2026-12-07"
        activeIsToday={true}
        onOpenMobileNav={onOpenMobileNav}
        theme="dark"
      />,
    )
    expect(screen.queryByRole('button', { name: /Switch to .* mode/i })).not.toBeInTheDocument()
  })
})
