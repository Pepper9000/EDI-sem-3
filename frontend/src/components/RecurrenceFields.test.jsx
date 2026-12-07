import React, { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'
import { RecurrenceFields } from './RecurrenceFields'

function RecurrenceHarness({ initialForm, disabled = false, locked = false, onSnapshot }) {
  const [form, setForm] = useState(initialForm)
  const handleSetForm = (updater) => {
    setForm((prev) => {
      const next = typeof updater === 'function' ? updater(prev) : updater
      onSnapshot?.(next)
      return next
    })
  }
  return <RecurrenceFields form={form} setForm={handleSetForm} disabled={disabled} locked={locked} />
}

const baseForm = {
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

describe('RecurrenceFields', () => {
  it('toggles recurrence options, weekly weekdays sorted, custom intervals, and end conditions', async () => {
    const user = userEvent.setup()
    let latestForm = baseForm

    render(
      <RecurrenceHarness
        initialForm={baseForm}
        onSnapshot={(next) => {
          latestForm = next
        }}
      />,
    )

    expect(screen.queryByLabelText('Repeat')).not.toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: 'Repeat task' }))
    expect(latestForm.repeat_enabled).toBe(true)

    const frequencySelect = screen.getByLabelText('Repeat')
    await user.selectOptions(frequencySelect, 'weekly')
    expect(screen.getByRole('group', { name: 'On these days' })).toBeInTheDocument()

    await user.click(screen.getByRole('checkbox', { name: 'Fri' }))
    await user.click(screen.getByRole('checkbox', { name: 'Mon' }))
    expect(latestForm.recurrence.weekdays).toEqual([0, 4])

    await user.selectOptions(frequencySelect, 'custom')
    expect(latestForm.recurrence.interval_value).toBe(2)
    expect(latestForm.recurrence.weekdays).toEqual([])
    const everyInput = screen.getByLabelText('Every')
    await user.clear(everyInput)
    await user.type(everyInput, '3')
    await user.selectOptions(screen.getByLabelText('Unit'), 'weeks')
    expect(latestForm.recurrence.interval_value).toBe(3)
    expect(latestForm.recurrence.interval_unit).toBe('weeks')

    const endsSelect = screen.getByLabelText('Ends')
    await user.selectOptions(endsSelect, 'date')
    const endDateInput = screen.getByLabelText('End date')
    expect(endDateInput).toBeRequired()
    await user.type(endDateInput, '2026-12-20')
    expect(latestForm.recurrence.end_date).toBe('2026-12-20')

    await user.selectOptions(endsSelect, 'count')
    const maxInput = screen.getByLabelText('Maximum occurrences')
    expect(maxInput).toBeRequired()
    await user.type(maxInput, '5')
    expect(latestForm.recurrence.end_condition).toBe('count')
    expect(latestForm.recurrence.max_occurrences).toBe(5)
    expect(latestForm.recurrence.end_date).toBe('')
  })

  it('disables toggle when locked and disables all controls when disabled', () => {
    const { rerender } = render(
      <RecurrenceHarness
        initialForm={{ ...baseForm, repeat_enabled: true }}
        locked={true}
      />,
    )

    expect(screen.getByRole('checkbox', { name: 'Repeat task' })).toBeDisabled()
    expect(screen.getByLabelText('Repeat')).not.toBeDisabled()

    rerender(
      <RecurrenceHarness
        initialForm={{ ...baseForm, repeat_enabled: true }}
        disabled={true}
      />,
    )

    expect(screen.getByRole('checkbox', { name: 'Repeat task' })).toBeDisabled()
    expect(screen.getByLabelText('Repeat')).toBeDisabled()
    expect(screen.getByLabelText('Ends')).toBeDisabled()
  })
})
