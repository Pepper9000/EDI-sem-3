import React, { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { FeedbackPage } from './FeedbackPage'

const sampleTasks = [
  { id: 1, name: 'Draft Literature Review', duration: 60, completed: false },
  { id: 2, name: 'Verify API Schema', duration: 30, completed: true },
]

const initialForm = {
  taskId: '',
  completion_status: '',
  difficulty_feedback: '',
  timing_feedback: '',
  energy_impact: '',
  on_time: '',
  rating: '',
  actual_duration: '',
}

function FeedbackHarness({ initialFeedback = [], onSubmitSpy = vi.fn() }) {
  const [tasks] = useState(sampleTasks)
  const [feedback, setFeedback] = useState(initialFeedback)
  const [feedbackForm, setFeedbackForm] = useState(initialForm)
  const [error, setError] = useState('')

  const handleFeedbackSubmit = (event) => {
    event.preventDefault()
    if (!feedbackForm.taskId || !feedbackForm.completion_status || !feedbackForm.difficulty_feedback || !feedbackForm.timing_feedback) {
      setError('Choose an answer for completion, difficulty, and timing.')
      return
    }
    setError('')
    const task = tasks.find((t) => String(t.id) === String(feedbackForm.taskId))
    onSubmitSpy(feedbackForm)
    setFeedback((prev) => [
      ...prev,
      {
        id: prev.length + 101,
        task_id: task.id,
        task_name: task.name,
        completion_status: feedbackForm.completion_status,
        difficulty_feedback: feedbackForm.difficulty_feedback,
        timing_feedback: feedbackForm.timing_feedback,
        rating: feedbackForm.rating ? Number(feedbackForm.rating) : null,
        actual_duration: feedbackForm.actual_duration ? Number(feedbackForm.actual_duration) : null,
        on_time: feedbackForm.on_time === 'yes' ? true : feedbackForm.on_time === 'no' ? false : null,
        energy_impact: feedbackForm.energy_impact || null,
        completed: feedbackForm.completion_status === 'completed',
        created_at: '2026-12-08T01:15:00+00:00',
      },
    ])
    setFeedbackForm(initialForm)
  }

  return (
    <FeedbackPage
      tasks={tasks}
      feedback={feedback}
      feedbackForm={feedbackForm}
      setFeedbackForm={setFeedbackForm}
      handleFeedbackSubmit={handleFeedbackSubmit}
      busy=""
      error={error}
    />
  )
}

describe('FeedbackPage', () => {
  it('handles chip toggling, validation, actual duration, Enter submission, and timestamped history updates', async () => {
    const user = userEvent.setup()
    const onSubmitSpy = vi.fn()
    render(<FeedbackHarness onSubmitSpy={onSubmitSpy} />)

    expect(screen.getByText('No feedback outcomes recorded yet.')).toBeInTheDocument()

    // Select a task and submit without required chips -> validation banner
    await user.selectOptions(screen.getByLabelText('Select Task'), '1')
    await user.click(screen.getByRole('button', { name: 'Save Task Check-In' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Choose an answer for completion, difficulty, and timing.')
    expect(onSubmitSpy).not.toHaveBeenCalled()

    // Toggle chip on/off and fill all required + optional fields
    const onTimeYes = screen.getByRole('button', { name: 'On time' })
    await user.click(onTimeYes)
    expect(onTimeYes).toHaveAttribute('aria-pressed', 'true')
    await user.click(onTimeYes)
    expect(onTimeYes).toHaveAttribute('aria-pressed', 'false')
    await user.click(onTimeYes)

    await user.click(screen.getByRole('button', { name: 'Completed' }))
    await user.click(screen.getByRole('button', { name: 'About right' }))
    await user.click(screen.getByRole('button', { name: 'Good time' }))
    await user.click(screen.getByRole('button', { name: '★ 4' }))
    await user.click(screen.getByRole('button', { name: 'More energized' }))

    const durationInput = screen.getByLabelText('Actual duration (minutes) (optional)')
    await user.type(durationInput, '52')
    await user.keyboard('{Enter}')

    expect(onSubmitSpy).toHaveBeenCalledWith({
      taskId: '1',
      completion_status: 'completed',
      on_time: 'yes',
      difficulty_feedback: 'about_right',
      timing_feedback: 'good_time',
      rating: '4',
      energy_impact: 'energized',
      actual_duration: '52',
    })

    expect(screen.getByRole('heading', { name: 'Logged Outcomes (1)' })).toBeInTheDocument()
    expect(screen.getByText('52 min')).toBeInTheDocument()
    expect(screen.getByText('4/5')).toBeInTheDocument()
    expect(screen.getByText('Impact: energized')).toBeInTheDocument()
    expect(screen.getByText(/^Recorded:/)).toBeInTheDocument()
  })

  it('keeps stable DOM card identity across new submissions even when text selection exists', async () => {
    const user = userEvent.setup()
    render(
      <FeedbackHarness
        initialFeedback={[
          {
            id: 10,
            task_id: 2,
            task_name: 'Verify API Schema',
            completion_status: 'completed',
            completed: true,
            rating: 5,
            actual_duration: 28,
            created_at: '2026-12-07T10:00:00+00:00',
          },
        ]}
      />,
    )

    const existingCardTitle = screen.getByText('Verify API Schema')
    const existingCardNode = existingCardTitle.closest('.feedback-entry-card')
    const range = document.createRange()
    range.selectNodeContents(existingCardTitle)
    const selection = window.getSelection()
    selection.removeAllRanges()
    selection.addRange(range)

    await user.selectOptions(screen.getByLabelText('Select Task'), '1')
    await user.click(screen.getByRole('button', { name: 'Completed' }))
    await user.click(screen.getByRole('button', { name: 'About right' }))
    await user.click(screen.getByRole('button', { name: 'Good time' }))
    await user.click(screen.getByRole('button', { name: 'Save Task Check-In' }))

    expect(screen.getByRole('heading', { name: 'Logged Outcomes (2)' })).toBeInTheDocument()
    expect(screen.getByText('Verify API Schema').closest('.feedback-entry-card')).toBe(existingCardNode)
  })
})
