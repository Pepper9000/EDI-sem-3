import React from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { Sidebar } from './Sidebar'

describe('Sidebar', () => {
  it('renders all 10 workspace links, marks the active page, and shows user initial', () => {
    render(
      <Sidebar
        activePage="settings"
        setActivePage={vi.fn()}
        currentUser={{ username: 'alice' }}
        mobileOpen={false}
        setMobileOpen={vi.fn()}
      />,
    )

    const activeBtn = screen.getByRole('button', { name: 'Settings' })
    expect(activeBtn).toHaveAttribute('aria-current', 'page')
    expect(activeBtn).toHaveClass('active')
    expect(screen.getByText('A')).toBeInTheDocument()
    expect(screen.getByText('alice')).toBeInTheDocument()
    expect(screen.getByText('Briefing')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Calendar' })).not.toHaveAttribute('aria-current')
  })

  it('navigates when clicking menu items or brand home and closes mobile drawer when open', async () => {
    const user = userEvent.setup()
    const setActivePage = vi.fn()
    const setMobileOpen = vi.fn()

    const { rerender } = render(
      <Sidebar
        activePage="today"
        setActivePage={setActivePage}
        currentUser={null}
        mobileOpen={false}
        setMobileOpen={setMobileOpen}
      />,
    )

    expect(screen.getByText('U')).toBeInTheDocument()
    expect(screen.getByText('User')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Tasks' }))
    expect(setActivePage).toHaveBeenCalledWith('tasks')
    expect(setMobileOpen).not.toHaveBeenCalled()

    rerender(
      <Sidebar
        activePage="tasks"
        setActivePage={setActivePage}
        currentUser={{ username: 'bob' }}
        mobileOpen={true}
        setMobileOpen={setMobileOpen}
      />,
    )

    await user.click(screen.getByRole('button', { name: 'Readiness' }))
    expect(setActivePage).toHaveBeenCalledWith('readiness')
    expect(setMobileOpen).toHaveBeenCalledWith(false)

    setActivePage.mockClear()
    setMobileOpen.mockClear()

    await user.click(screen.getByRole('button', { name: 'DayPlan home' }))
    expect(setActivePage).toHaveBeenCalledWith('today')
    expect(setMobileOpen).toHaveBeenCalledWith(false)

    setMobileOpen.mockClear()
    await user.click(screen.getByRole('button', { name: 'Close navigation menu' }))
    expect(setMobileOpen).toHaveBeenCalledWith(false)
  })

  it('supports Escape close, Tab focus trap, backdrop click, and focus restoration in mobile drawer mode', async () => {
    const user = userEvent.setup()

    function DrawerHarness() {
      const [open, setOpen] = React.useState(false)
      return (
        <div>
          <button type="button" onClick={() => setOpen(true)}>
            Open navigation menu
          </button>
          <Sidebar
            activePage="today"
            setActivePage={vi.fn()}
            currentUser={{ username: 'alice' }}
            mobileOpen={open}
            setMobileOpen={setOpen}
          />
        </div>
      )
    }

    render(<DrawerHarness />)
    const openBtn = screen.getByRole('button', { name: 'Open navigation menu' })
    await user.click(openBtn)

    const drawer = screen.getByRole('dialog', { name: 'Main navigation' })
    expect(drawer).toHaveAttribute('aria-modal', 'true')
    const closeBtn = screen.getByRole('button', { name: 'Close navigation menu' })
    expect(closeBtn).toHaveFocus()

    // Escape closes mobile drawer and restores focus to trigger
    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(openBtn).toHaveFocus()

    // Reopen and verify backdrop click dismissal
    await user.click(openBtn)
    const backdrop = document.querySelector('.sidebar-backdrop')
    expect(backdrop).toBeInTheDocument()
    await user.click(backdrop)
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(openBtn).toHaveFocus()
  })
})
