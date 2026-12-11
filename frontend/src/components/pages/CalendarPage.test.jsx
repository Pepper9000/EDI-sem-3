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

function CalendarHarness({
  handleExplicitReschedule = vi.fn().mockResolvedValue(true),
  customHorizonDays = horizonDays,
  customTimeBlocks = [],
  customUnscheduled = unscheduled,
  customTasks = [],
  customBoundaryConflicts = [],
}) {
  const [selectedTaskDetails, setSelectedTaskDetails] = useState(null)
  const openTaskDetails = vi.fn((item, dateStr) => {
    setSelectedTaskDetails({ ...item, date: dateStr })
  })

  return (
    <CalendarPage
      horizonDays={customHorizonDays}
      availability={[{ id: 1, date: '2026-12-08', start_time: '08:00', end_time: '18:00' }]}
      timeBlocks={customTimeBlocks}
      settings={{ start_of_day: '06:00', end_of_day: '22:00' }}
      tasks={customTasks}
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
      unscheduledTasksList={customUnscheduled}
      gridStartHour={6}
      gridEndHour={23}
      startOfDayMinutes={6 * 60}
      startOfDayTop={0}
      cutoffMinutes={22 * 60}
      cutoffTop={(22 - 6) * 60}
      boundaryConflicts={customBoundaryConflicts}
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
    expect(screen.getByRole('region', { name: 'Move preview' })).toHaveTextContent('09:00–10:00 (60 mins)')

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
    fireEvent.change(timeInput, { target: { value: '05:30' } })
    await user.click(screen.getByRole('button', { name: 'Confirm Move' }))
    expect(screen.getByRole('alert')).toHaveTextContent(/start of day/i)

    fireEvent.change(timeInput, { target: { value: '21:30' } })
    await user.click(screen.getByRole('button', { name: 'Confirm Move' }))
    expect(screen.getByRole('alert')).toHaveTextContent(/end-of-day cutoff/i)

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
    expect(moveTrigger).toHaveFocus()
  })

  it('moves the selected split section independently and sends its source identity', async () => {
    const user = userEvent.setup()
    const handleExplicitReschedule = vi.fn().mockResolvedValue(true)
    const selectedSection = {
      ...horizonDays[0].schedule[0],
      task: 'Long study task (Part 2)',
      date: horizonDays[0].date,
      start_time: '10:45',
      end_time: '12:15',
      duration: 90,
      total_duration: 180,
      session_index: 2,
      session_count: 2,
    }
    const customHorizonDays = [
      { ...horizonDays[0], schedule: [selectedSection] },
      ...horizonDays.slice(1),
    ]
    render(<CalendarHarness customHorizonDays={customHorizonDays} handleExplicitReschedule={handleExplicitReschedule} />)

    await user.click(screen.getByTitle('Move this task (accessible non-drag action)'))
    await user.selectOptions(screen.getByLabelText('Move'), 'section')
    fireEvent.change(screen.getByLabelText('Start Time (15-min snap)'), { target: { value: '13:00' } })
    await user.click(screen.getByRole('button', { name: 'Confirm Move' }))

    expect(handleExplicitReschedule).toHaveBeenCalledWith(expect.any(Object), expect.objectContaining({
      taskId: 11,
      date: horizonDays[0].date,
      start_time: '13:00',
      move_scope: 'section',
      section_index: 2,
      source_date: horizonDays[0].date,
      source_start_time: '10:45',
    }))
  })

  it('includes required recovery gaps when checking a whole-task move against cutoff', async () => {
    const user = userEvent.setup()
    const selectedSection = {
      ...horizonDays[0].schedule[0],
      task: 'Long study task (Part 1)',
      date: horizonDays[0].date,
      duration: 90,
      total_duration: 180,
      session_index: 1,
      session_count: 2,
    }
    render(<CalendarHarness customHorizonDays={[
      { ...horizonDays[0], schedule: [selectedSection] },
      ...horizonDays.slice(1),
    ]} />)
    await user.click(screen.getByTitle('Move this task (accessible non-drag action)'))
    fireEvent.change(screen.getByLabelText('Start Time (15-min snap)'), { target: { value: '19:00' } })
    await user.click(screen.getByRole('button', { name: 'Confirm Move' }))
    expect(screen.getByRole('alert')).toHaveTextContent('ends at 22:15')
  })

  it('previews work segments and breaks and keeps the dialog open when a move is rejected', async () => {
    const user = userEvent.setup()
    const handleExplicitReschedule = vi.fn().mockResolvedValue({
      success: false,
      error: 'The proposed slot conflicts with another placement.',
    })
    const first = {
      ...horizonDays[0].schedule[0],
      task: 'Long study task (Part 1)',
      original_task_name: 'Long study task',
      date: horizonDays[0].date,
      start_time: '09:00',
      end_time: '10:30',
      duration: 90,
      total_duration: 180,
      session_index: 1,
      session_count: 2,
    }
    const second = {
      ...first,
      task: 'Long study task (Part 2)',
      start_time: '10:45',
      end_time: '12:15',
      session_index: 2,
    }
    render(<CalendarHarness customHorizonDays={[
      { ...horizonDays[0], schedule: [first, second] },
      ...horizonDays.slice(1),
    ]} handleExplicitReschedule={handleExplicitReschedule} />)

    await user.click(screen.getAllByTitle('Move this task (accessible non-drag action)')[0])
    const preview = screen.getByRole('region', { name: 'Move preview' })
    expect(preview).toHaveTextContent('Part 1')
    expect(preview).toHaveTextContent('09:00–10:30 (90 mins)')
    expect(preview).toHaveTextContent('Recovery break')
    expect(preview).toHaveTextContent('10:30–10:45 (15 mins)')
    expect(preview).toHaveTextContent('Part 2')
    expect(preview).toHaveTextContent('10:45–12:15 (90 mins)')

    await user.click(screen.getByRole('button', { name: 'Confirm Move' }))
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('conflicts with another placement')
  })

  it('shows updated chronological labels in a partial-move preview', async () => {
    const user = userEvent.setup()
    const first = {
      ...horizonDays[0].schedule[0],
      task: 'Long study task (Part 1)',
      original_task_name: 'Long study task',
      date: horizonDays[0].date,
      start_time: '09:00',
      end_time: '10:30',
      duration: 90,
      total_duration: 180,
      session_index: 1,
      display_session_index: 2,
      session_count: 2,
    }
    const second = {
      ...first,
      task: 'Long study task (Part 2)',
      start_time: '10:45',
      end_time: '12:15',
      session_index: 2,
      display_session_index: 1,
    }
    render(<CalendarHarness customHorizonDays={[
      { ...horizonDays[0], schedule: [first, second] },
      ...horizonDays.slice(1),
    ]} />)

    await user.click(screen.getAllByTitle('Move this task (accessible non-drag action)')[0])
    await user.selectOptions(screen.getByLabelText('Move'), 'section')
    fireEvent.change(screen.getByLabelText('Start Time (15-min snap)'), { target: { value: '08:00' } })
    const preview = screen.getByRole('region', { name: 'Move preview' })
    expect(preview).toHaveTextContent('Part 1')
    expect(preview).toHaveTextContent('08:00–09:30 (90 mins)')
    expect(preview).toHaveTextContent('Part 2')
    expect(preview).toHaveTextContent('10:45–12:15 (90 mins)')
  })

  it('offers moving one scheduled slice and reports the task remainder', async () => {
    const user = userEvent.setup()
    const selectedSection = {
      ...horizonDays[0].schedule[0],
      task: 'Partially scheduled task',
      date: horizonDays[0].date,
      start_time: '09:00',
      end_time: '10:00',
      duration: 60,
      total_duration: 180,
      session_index: 1,
      session_count: 1,
    }
    render(<CalendarHarness customHorizonDays={[
      { ...horizonDays[0], schedule: [selectedSection] },
      ...horizonDays.slice(1),
    ]} />)

    await user.click(screen.getByTitle('Move this task (accessible non-drag action)'))
    await user.selectOptions(screen.getByLabelText('Move'), 'section')
    const preview = screen.getByRole('region', { name: 'Move preview' })
    expect(preview).toHaveTextContent('Part 1')
    expect(preview).toHaveTextContent('120 mins of task work remain unscheduled')
  })

  it('renders M12 Start line, Preferred Hours label, and boundary conflicts banner cleanly', () => {
    render(
      <CalendarHarness
        customBoundaryConflicts={[
          { task_id: 11, task: 'Early Call', date: '2026-12-08', start_time: '05:30', end_time: '06:00' },
        ]}
      />,
    )

    expect(screen.getAllByText('Start 06:00').length).toBeGreaterThanOrEqual(1)
    expect(screen.getAllByText('Preferred 08:00–18:00').length).toBeGreaterThanOrEqual(1)
    expect(screen.getByRole('status')).toHaveTextContent(/Boundary conflicts \(1\): Early Call/i)
  })

  it('renders Google Calendar events with titles and enforces read-only UI for imported Google Tasks', async () => {
    const user = userEvent.setup()
    const googleHorizon = [
      {
        ...horizonDays[0],
        schedule: [
          {
            type: 'task',
            task_id: -7,
            task: 'Fixed Google Review',
            start_time: '13:00',
            end_time: '13:45',
            duration: 45,
            source: 'google_tasks',
            read_only: true,
            time_precision: 'fixed_time',
            placement_source: 'google_fixed',
            is_edi_fallback: false,
            explanation: 'Fixed time imported from Google (read-only).',
          },
          {
            type: 'task',
            task_id: -9,
            task: 'Prepare Agenda Notes',
            start_time: '14:00',
            end_time: '14:30',
            duration: 30,
            deadline: '2026-12-09',
            source: 'google_tasks',
            read_only: true,
            time_precision: 'date_only',
            placement_source: 'edi_fallback',
            is_edi_fallback: true,
            explanation: 'EDI-assigned fallback slot for Google Task.',
          },
        ],
      },
      ...horizonDays.slice(1),
    ]
    const googleBlocks = [
      {
        date: '2026-12-08',
        start_time: '10:30',
        end_time: '11:30',
        type: 'busy',
        source: 'google_calendar',
        title: 'Product Architecture Meeting',
        event_type: 'appointment',
      },
    ]
    const googleUnscheduled = [
      {
        task_id: -8,
        task: 'Tax Filing Reminder',
        deadline: '2026-12-10',
        source: 'google_tasks',
        read_only: true,
        time_precision: 'date_only',
        reason: 'Date-only due date — Google Tasks API does not provide scheduled start/end times.',
      },
    ]

    render(
      <CalendarHarness
        customHorizonDays={googleHorizon}
        customTimeBlocks={googleBlocks}
        customUnscheduled={googleUnscheduled}
      />,
    )

    expect(screen.getByText(/Google · Product Architecture Meeting \(10:30–11:30\)/i)).toBeInTheDocument()

    const fixedCard = screen.getByRole('button', { name: /Fixed Google Review, 13:00 to 13:45, open details/i })
    expect(fixedCard).toHaveAttribute('draggable', 'false')
    expect(fixedCard).toHaveTextContent('Google Fixed · Read-only')

    const fallbackCard = screen.getByRole('button', { name: /Prepare Agenda Notes, 14:00 to 14:30, open details/i })
    expect(fallbackCard).toHaveAttribute('draggable', 'false')
    expect(fallbackCard).toHaveTextContent('EDI Fallback · Read-only')
    expect(screen.queryByRole('button', { name: 'Move…' })).not.toBeInTheDocument()

    const unschedCard = screen.getByRole('button', { name: /Tax Filing Reminder, unscheduled, open details/i })
    expect(unschedCard).toHaveAttribute('draggable', 'false')
    expect(unschedCard).toHaveTextContent('Date-only due')
    expect(unschedCard).toHaveTextContent(/Google Tasks API does not provide scheduled start\/end times/i)
    expect(screen.queryByRole('button', { name: 'Move to…' })).not.toBeInTheDocument()

    await user.click(fallbackCard)
    const details = screen.getByRole('region', { name: 'Task details' })
    expect(details).toHaveTextContent('Google Tasks (Read-only)')
    expect(details).toHaveTextContent('EDI-assigned fallback (not set in Google)')
    expect(details).toHaveTextContent(/never written to Google Calendar/i)
    expect(screen.queryByRole('button', { name: 'Edit Details…' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Move Task' })).not.toBeInTheDocument()
  })
})
