import React, { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { CalendarPage } from './CalendarPage'

const horizonDays = [
  {
    date: '2026-12-08',
    day_name: 'Tuesday',
    short_date: 'Dec 8',
    is_today: true,
    schedule: [
      {
        type: 'task',
        task_id: 11,
        task: 'Write A11y Tests',
        start_time: '09:00',
        end_time: '10:00',
        duration: 60,
        difficulty: 3,
        importance: 4,
        is_manual: false,
      },
    ],
  },
  { date: '2026-12-09', day_name: 'Wednesday', short_date: 'Dec 9', is_today: false, schedule: [] },
  { date: '2026-12-10', day_name: 'Thursday', short_date: 'Dec 10', is_today: false, schedule: [] },
  { date: '2026-12-11', day_name: 'Friday', short_date: 'Dec 11', is_today: false, schedule: [] },
  { date: '2026-12-12', day_name: 'Saturday', short_date: 'Dec 12', is_today: false, schedule: [] },
  { date: '2026-12-13', day_name: 'Sunday', short_date: 'Dec 13', is_today: false, schedule: [] },
  { date: '2026-12-14', day_name: 'Monday', short_date: 'Dec 14', is_today: false, schedule: [] },
]

const unscheduled = [
  {
    task_id: 22,
    task: 'Backlog Cleanup',
    duration: 45,
    difficulty: 2,
    importance: 3,
    reason: 'No capacity remaining',
  },
]

function CalendarHarness({ handleExplicitReschedule = vi.fn().mockResolvedValue(true) }) {
  const [selectedTaskDetails, setSelectedTaskDetails] = useState(null)
  const openTaskDetails = vi.fn((item, dateStr) => {
    setSelectedTaskDetails({ ...item, date: dateStr })
  })

  return (
    <CalendarPage
      horizonDays={horizonDays}
      availability={[{ id: 1, date: '2026-12-08', start_time: '08:00', end_time: '18:00' }]}
      timeBlocks={[]}
      settings={{ end_of_day: '22:00' }}
      tasks={[]}
      deadlineWarnings={[]}
      selectedTaskDetails={selectedTaskDetails}
      setSelectedTaskDetails={setSelectedTaskDetails}
      openTaskDetails={openTaskDetails}
      rescheduleForm={{ date: '2026-12-08', start_time: '09:00' }}
      setRescheduleForm={vi.fn()}
      handleExplicitReschedule={handleExplicitReschedule}
      handleToggleTaskCompletion={vi.fn()}
      onOpenBusyModal={vi.fn()}
      handleSchedule={vi.fn()}
      unscheduledTasksList={unscheduled}
      cutoffMinutes={22 * 60}
      cutoffTop={(22 - 6) * 60}
      busy=""
    />
  )
}

describe('CalendarPage accessibility & Move modal', () => {
  it('activates calendar and unscheduled cards via Enter/Space without leaking nested Move button keys', async () => {
    const user = userEvent.setup()
    render(<CalendarHarness />)

    const scheduledCard = screen.getByRole('button', { name: /Write A11y Tests, 09:00 to 10:00, open details/i })
    scheduledCard.focus()

    // Space activates details and prevents default page-scroll
    const notDefaultPrevented = fireEvent.keyDown(scheduledCard, { key: ' ', bubbles: true, cancelable: true })
    expect(notDefaultPrevented).toBe(false)
    expect(screen.getByRole('region', { name: 'Task details' })).toBeInTheDocument()

    // Close details and test Enter on unscheduled card
    await user.click(screen.getByRole('button', { name: 'Close details' }))
    expect(screen.queryByRole('region', { name: 'Task details' })).not.toBeInTheDocument()

    const unscheduledCard = screen.getByRole('button', { name: /Backlog Cleanup, unscheduled, open details/i })
    unscheduledCard.focus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('region', { name: 'Task details' })).toHaveTextContent('Backlog Cleanup')

    // Pressing Enter on nested Move… button must NOT also trigger parent card details
    await user.click(screen.getByRole('button', { name: 'Close details' }))
    const quickMoveBtn = screen.getByRole('button', { name: 'Move…' })
    fireEvent.keyDown(quickMoveBtn, { key: 'Enter', bubbles: true })
    expect(screen.queryByRole('region', { name: 'Task details' })).not.toBeInTheDocument()
  })

  it('opens Move dialog, validates cutoff, closes on Escape, and restores focus to Move trigger', async () => {
    const user = userEvent.setup()
    render(<CalendarHarness />)

    const moveTrigger = screen.getByRole('button', { name: 'Move…' })
    await user.click(moveTrigger)

    const dialog = screen.getByRole('dialog', { name: /Move “Write A11y Tests”/i })
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(screen.getByRole('button', { name: 'Close move dialog' })).toHaveFocus()

    const timeInput = screen.getByLabelText('Start Time (15-min snap)')
    fireEvent.change(timeInput, { target: { value: '21:30' } })
    await user.click(screen.getByRole('button', { name: 'Confirm Move' }))
    expect(screen.getByRole('alert')).toHaveTextContent(/end-of-day cutoff/i)

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(moveTrigger).toHaveFocus()
  })
})
