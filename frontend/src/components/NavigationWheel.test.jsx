import React from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { NavigationWheel } from './NavigationWheel'
import { WHEEL_DESTINATIONS } from '../utils/navigation'

describe('NavigationWheel', () => {
  it('stays hidden by default, reveals on trigger click with only one prominent destination label, and closes on Escape', async () => {
    const user = userEvent.setup()
    render(
      <NavigationWheel
        activePage="tasks"
        onSelectPage={vi.fn()}
      />,
    )

    const trigger = screen.getByRole('button', { name: /Open navigation wheel \(current: 03 Tasks\)/i })
    expect(trigger).toHaveAttribute('aria-expanded', 'false')

    const panel = document.getElementById('navigation-wheel-panel')
    expect(panel).toHaveAttribute('aria-hidden', 'true')

    await user.click(trigger)
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    expect(panel).toHaveAttribute('aria-hidden', 'false')

    // Only one prominent destination label is shown (03 / TASKS)
    const prominentCta = screen.getByRole('button', { name: 'Open 03 Tasks' })
    expect(prominentCta).toHaveFocus()
    expect(screen.getByText('TASKS')).toBeInTheDocument()
    expect(screen.queryByText('CALENDAR')).not.toBeInTheDocument()
    expect(screen.queryByText('READINESS')).not.toBeInTheDocument()

    // Numbered markers 01..07 exist without full text labels
    expect(WHEEL_DESTINATIONS).toHaveLength(7)
    for (const item of WHEEL_DESTINATIONS) {
      expect(screen.getByRole('button', { name: `Select ${item.code} ${item.label}` })).toBeInTheDocument()
    }

    // Escape closes and restores focus to trigger
    await user.keyboard('{Escape}')
    expect(panel).toHaveAttribute('aria-hidden', 'true')
    expect(trigger).toHaveFocus()
  })

  it('supports controlled mouse-wheel rotation (one destination per gesture) and keyboard arrows + Enter', async () => {
    const user = userEvent.setup()
    const onSelectPage = vi.fn()
    render(
      <NavigationWheel
        activePage="today"
        onSelectPage={onSelectPage}
      />,
    )

    const trigger = screen.getByRole('button', { name: /Open navigation wheel/i })
    await user.click(trigger)

    const panel = document.getElementById('navigation-wheel-panel')
    let now = 1000
    const nowSpy = vi.spyOn(performance, 'now').mockImplementation(() => now)

    try {
      // Rapid burst of wheel events within 220ms cooldown only advances once
      fireEvent.wheel(panel, { deltaY: 80 })
      fireEvent.wheel(panel, { deltaY: 80 })
      fireEvent.wheel(panel, { deltaY: 80 })
      expect(screen.getByRole('button', { name: 'Open 02 Calendar' })).toBeInTheDocument()

      // After cooldown, next gesture advances one step to 03 Tasks
      now = 1300
      fireEvent.wheel(panel, { deltaY: 90 })
      expect(screen.getByRole('button', { name: 'Open 03 Tasks' })).toBeInTheDocument()

      // Scroll up returns to 02 Calendar
      now = 1600
      fireEvent.wheel(panel, { deltaY: -90 })
      expect(screen.getByRole('button', { name: 'Open 02 Calendar' })).toBeInTheDocument()
    } finally {
      nowSpy.mockRestore()
    }

    // Keyboard ArrowDown -> 03 Tasks, ArrowUp -> 02 Calendar, Enter -> navigates & closes
    await user.keyboard('{ArrowDown}')
    expect(screen.getByRole('button', { name: 'Open 03 Tasks' })).toBeInTheDocument()
    await user.keyboard('{Enter}')
    expect(onSelectPage).toHaveBeenCalledWith('tasks')
    expect(panel).toHaveAttribute('aria-hidden', 'true')
  })

  it('supports mobile stepper buttons, marker snap selection, touch swipe, and outside tap dismissal', async () => {
    const user = userEvent.setup()
    const onSelectPage = vi.fn()
    render(
      <NavigationWheel
        activePage="today"
        onSelectPage={onSelectPage}
      />,
    )

    await user.click(screen.getByRole('button', { name: /Open navigation wheel/i }))
    await user.click(screen.getByRole('button', { name: 'Next destination' }))
    expect(screen.getByRole('button', { name: 'Open 02 Calendar' })).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Previous destination' }))
    expect(screen.getByRole('button', { name: 'Open 01 Today' })).toBeInTheDocument()

    // Touch swipe up advances destination
    const panel = document.getElementById('navigation-wheel-panel')
    fireEvent.touchStart(panel, { touches: [{ clientY: 240 }] })
    fireEvent.touchMove(panel, { touches: [{ clientY: 180 }] })
    fireEvent.touchEnd(panel)
    expect(screen.getByRole('button', { name: 'Open 02 Calendar' })).toBeInTheDocument()

    // Clicking marker 05 snaps Readiness into prominent label, then clicking prominent label navigates
    await user.click(screen.getByRole('button', { name: 'Select 05 Readiness' }))
    const openReadiness = screen.getByRole('button', { name: 'Open 05 Readiness' })
    await user.click(openReadiness)
    expect(onSelectPage).toHaveBeenCalledWith('readiness')

    // Reopen and tap backdrop to dismiss
    await user.click(screen.getByRole('button', { name: /Open navigation wheel/i }))
    const backdrop = document.querySelector('.nav-wheel-backdrop')
    expect(backdrop).toBeInTheDocument()
    await user.click(backdrop)
    expect(panel).toHaveAttribute('aria-hidden', 'true')
  })
})
