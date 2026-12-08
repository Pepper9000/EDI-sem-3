import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { TodayPage } from './TodayPage'

describe("TodayPage editorial Today's Briefing", () => {
  it('renders live KPI metrics, priority task rationale, timeline, readiness dial, and quick energy actions', async () => {
    const user = userEvent.setup()
    const onToggleTaskCompletion = vi.fn()
    const onQuickEnergySet = vi.fn()
    const onNavigate = vi.fn()

    const { container } = render(
      <TodayPage
        todayIso="2026-12-08"
        scheduleData={{
          schedule: [
            {
              type: 'task',
              task_id: 10,
              task: 'Synthesize Architecture Spec',
              start_time: '09:00',
              end_time: '10:30',
              duration: 90,
              difficulty: 5,
              importance: 5,
              explanation: 'Placed in peak biological readiness window.',
            },
            {
              type: 'break',
              start_time: '10:30',
              end_time: '10:45',
              duration: 15,
            },
          ],
        }}
        tasks={[
          {
            id: 10,
            name: 'Synthesize Architecture Spec',
            duration: 90,
            difficulty: 5,
            importance: 5,
            completed: false,
            notes: 'Keep section boundaries crisp.',
          },
          {
            id: 11,
            name: 'Archived Task',
            duration: 30,
            difficulty: 2,
            importance: 2,
            completed: true,
          },
        ]}
        readinessData={{
          has_checkin: true,
          readiness: {
            score: 82,
            level: 'high',
            summary: 'Readiness is high (82/100) from morning check-in.',
          },
        }}
        biologicalState={{ manual_energy: 4 }}
        settings={{ end_of_day: '21:30' }}
        currentUser={{ username: 'shlok' }}
        deadlineWarnings={[]}
        onToggleTaskCompletion={onToggleTaskCompletion}
        onQuickEnergySet={onQuickEnergySet}
        onNavigate={onNavigate}
        busy={false}
        error=""
      />,
    )

    expect(screen.getByRole('heading', { name: "Today's Briefing", level: 1 })).toBeInTheDocument()
    expect(screen.getByText('01')).toBeInTheDocument()
    expect(screen.getByText('1 completed across workspace')).toBeInTheDocument()
    expect(screen.getByText('1h 30m')).toBeInTheDocument()
    expect(screen.getByText('Cutoff 21:30')).toBeInTheDocument()
    expect(screen.getByText('Manual energy 4/5')).toBeInTheDocument()
    expect(screen.queryByText('shlok')).not.toBeInTheDocument()

    // Unique BriefingArtworkSVG is rendered and decorative
    const briefingArtwork = container.querySelector('svg.editorial-artwork-svg.briefing-artwork-svg')
    expect(briefingArtwork).toBeInTheDocument()
    expect(briefingArtwork).toHaveAttribute('aria-hidden', 'true')

    // Rationale details & task completion callback
    expect(screen.getAllByText('Placed in peak biological readiness window.').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByText('Keep section boundaries crisp.')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Mark Complete/i }))
    expect(onToggleTaskCompletion).toHaveBeenCalledWith(10, true)

    // Quick energy buttons trigger real callback and indicate selection
    expect(screen.getByRole('button', { name: '4/5' })).toHaveAttribute('aria-pressed', 'true')
    await user.click(screen.getByRole('button', { name: '5/5' }))
    expect(onQuickEnergySet).toHaveBeenCalledWith(5)

    // Quick navigation buttons
    await user.click(screen.getByRole('button', { name: 'View all tasks' }))
    expect(onNavigate).toHaveBeenCalledWith('tasks')
  })

  it('shows honest empty state and No Check-in fallback when workspace has no tasks or check-in', () => {
    render(
      <TodayPage
        todayIso="2026-12-08"
        scheduleData={{ schedule: [] }}
        tasks={[]}
        readinessData={{ has_checkin: false, readiness: null }}
        biologicalState={null}
        settings={{ end_of_day: '22:00' }}
        currentUser={{ username: 'guest' }}
        onToggleTaskCompletion={vi.fn()}
        onQuickEnergySet={vi.fn()}
        onNavigate={vi.fn()}
      />,
    )

    expect(screen.getByText('No Check-in')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Complete Daily Check-In' })).toBeInTheDocument()
    expect(screen.getByText(/No schedule placements found for today/)).toBeInTheDocument()
  })
})
