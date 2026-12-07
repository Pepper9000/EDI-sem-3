import React, { useState } from 'react'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { TasksPage } from './TasksPage'

const defaultTaskForm = {
  name: '',
  difficulty: 3,
  duration: 60,
  importance: 3,
  deadline: '',
  notes: '',
  repeat_enabled: false,
  recurrence: {
    frequency: 'daily',
    interval_value: 1,
    interval_unit: 'days',
    weekdays: [],
    end_condition: 'never',
    end_date: null,
    max_occurrences: null,
  },
}

function TasksHarness({
  initialForm = defaultTaskForm,
  tasks = [],
  onSubmit = vi.fn((e) => e.preventDefault()),
  onToggle = vi.fn(),
  onEdit = vi.fn(),
  onDelete = vi.fn(),
  busy = '',
  error = '',
}) {
  const [taskForm, setTaskForm] = useState(initialForm)
  return (
    <TasksPage
      tasks={tasks}
      taskForm={taskForm}
      setTaskForm={setTaskForm}
      handleTaskSubmit={onSubmit}
      handleToggleTaskCompletion={onToggle}
      handleOpenEdit={onEdit}
      handleTaskDelete={onDelete}
      busy={busy}
      error={error}
    />
  )
}

describe('TasksPage', () => {
  it('renders empty queue, error banner, and handles task form inputs and notes warning boundary', async () => {
    const user = userEvent.setup()
    const onSubmit = vi.fn((e) => e.preventDefault())

    render(
      <TasksHarness
        initialForm={{ ...defaultTaskForm, notes: 'a'.repeat(490) }}
        onSubmit={onSubmit}
        error="Validation failed"
      />,
    )

    expect(screen.getByRole('alert')).toHaveTextContent('Validation failed')
    expect(screen.getByText('No active tasks in your queue.')).toBeInTheDocument()

    const counter = screen.getByText('490 / 500')
    expect(counter).toHaveClass('char-counter-warn')

    await user.type(screen.getByPlaceholderText('e.g. Analyze user interview findings'), 'Write test suite')
    const durationInput = screen.getByLabelText('Duration (mins)')
    await user.clear(durationInput)
    await user.type(durationInput, '45')
    fireEvent.change(screen.getByLabelText(/Difficulty/i), { target: { value: '5' } })
    expect(screen.getByText('5/5')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: '+ Add Task' }))
    expect(onSubmit).toHaveBeenCalledTimes(1)
  })

  it('disables submit when notes exceed 500 chars', () => {
    render(
      <TasksHarness
        initialForm={{ ...defaultTaskForm, name: 'Long note task', notes: 'x'.repeat(501) }}
      />,
    )

    expect(screen.getByText('501 / 500')).toHaveClass('char-counter-warn')
    expect(screen.getByRole('button', { name: '+ Add Task' })).toBeDisabled()
  })

  it('renders active and completed tasks, triggers edit/delete/completion/reopen callbacks, and toggles archive', async () => {
    const user = userEvent.setup()
    const onToggle = vi.fn()
    const onEdit = vi.fn()
    const onDelete = vi.fn()

    const tasks = [
      {
        id: 1,
        name: 'Daily standup prep',
        duration: 30,
        difficulty: 2,
        importance: 4,
        deadline: '2026-12-08',
        notes: 'Check blockers first',
        series_id: 9,
        occurrence_date: '2026-12-07',
        completed: false,
      },
      {
        id: 2,
        name: 'Old report',
        duration: 60,
        difficulty: 3,
        importance: 3,
        completed: true,
        completed_at: '2026-12-07T09:00:00Z',
      },
    ]

    render(
      <TasksHarness
        tasks={tasks}
        onToggle={onToggle}
        onEdit={onEdit}
        onDelete={onDelete}
      />,
    )

    expect(screen.getByText('Tasks Awaiting Execution (1)')).toBeInTheDocument()
    expect(screen.getByText('Completed Tasks (1)')).toBeInTheDocument()
    expect(screen.getByText('Check blockers first')).toBeInTheDocument()
    expect(screen.getByText('2026-12-07')).toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: 'Mark "Daily standup prep" completed' }))
    expect(onToggle).toHaveBeenCalledWith(1, true)

    await user.click(screen.getByRole('button', { name: 'Edit' }))
    expect(onEdit).toHaveBeenCalledWith(tasks[0])

    await user.click(screen.getAllByRole('button', { name: 'Delete' })[0])
    expect(onDelete).toHaveBeenCalledWith(tasks[0])

    await user.click(screen.getByRole('button', { name: 'Reopen' }))
    expect(onToggle).toHaveBeenCalledWith(2, false)

    await user.click(screen.getByRole('button', { name: 'Collapse completed' }))
    expect(screen.queryByText('Old report')).not.toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Expand completed' }))
    expect(screen.getByText('Old report')).toBeInTheDocument()
  })
})
