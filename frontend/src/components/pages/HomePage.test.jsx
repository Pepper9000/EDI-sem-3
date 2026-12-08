import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { HomePage } from './HomePage'

describe('HomePage editorial narrative landing', () => {
  it('renders all four editorial chapters, interactive energy curve, and reflow simulator', async () => {
    const user = userEvent.setup()
    const onEnterWorkspace = vi.fn()
    const onToggleTheme = vi.fn()
    const onToggleMotion = vi.fn()

    const { container } = render(
      <HomePage
        theme="light"
        onToggleTheme={onToggleTheme}
        motionReduced={false}
        onToggleMotion={onToggleMotion}
        isAuthenticated={false}
        onEnterWorkspace={onEnterWorkspace}
      />,
    )

    expect(screen.getByRole('heading', { name: 'DAY PLAN', level: 1 })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: '01 TIME' })).toHaveAttribute('href', '#chapter-01')
    expect(screen.getByRole('link', { name: '02 ENERGY' })).toHaveAttribute('href', '#chapter-02')
    expect(screen.getByRole('link', { name: '03 REFLOW' })).toHaveAttribute('href', '#chapter-03')
    expect(screen.getByRole('link', { name: '04 CONTROL' })).toHaveAttribute('href', '#chapter-04')

    // Simulated energy defaults to 4/5 High (75 / 100 · HIGH CAPACITY)
    expect(screen.getByText('75 / 100 · HIGH CAPACITY')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '5/5 Peak' }))
    expect(screen.getByText('94 / 100 · PEAK FOCUS')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: '2/5 Low' }))
    expect(screen.getByText('38 / 100 · RECOVERY MODE')).toBeInTheDocument()

    // Simulate schedule reflow toggles timeline slot alignment
    expect(screen.getByText('ALIGNED TO PEAK WINDOWS')).toBeInTheDocument()
    expect(screen.getByText('09:00 — 10:30')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Simulate Schedule Reflow/i }))
    expect(screen.getByText('REFLOWED AROUND 09:00 MEETING')).toBeInTheDocument()
    expect(screen.getByText('15:00 — 16:30')).toBeInTheDocument()

    // Header theme, motion, and workspace entry callbacks fire cleanly
    await user.click(screen.getByRole('button', { name: 'Motion: On' }))
    expect(onToggleMotion).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Switch to dark mode' }))
    expect(onToggleTheme).toHaveBeenCalledTimes(1)

    await user.click(screen.getByRole('button', { name: 'Enter Workspace' }))
    await user.click(screen.getByRole('button', { name: /Open Today's Briefing/i }))
    expect(onEnterWorkspace).toHaveBeenCalledTimes(2)

    // Decorative homepage SVG stays non-interactive
    const artwork = container.querySelector('svg.editorial-artwork-svg.homepage-artwork-svg')
    expect(artwork).toHaveAttribute('aria-hidden', 'true')
  })

  it('shows Enter Workspace when already authenticated and handles hover line', () => {
    render(
      <HomePage
        theme="dark"
        motionReduced={true}
        isAuthenticated={true}
        onEnterWorkspace={vi.fn()}
        onToggleMotion={vi.fn()}
        onToggleTheme={vi.fn()}
      />,
    )

    expect(screen.getByRole('button', { name: 'Enter Workspace' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Motion: Reduced' })).toHaveAttribute('aria-pressed', 'true')

    const energySvg = screen.getByLabelText('24-hour circadian energy curve')
    fireEvent.mouseMove(energySvg, { clientX: 120 })
    fireEvent.mouseLeave(energySvg)
  })
})
