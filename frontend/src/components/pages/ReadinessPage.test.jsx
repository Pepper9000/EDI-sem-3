import React, { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { energyForHour } from '../../utils/helpers'
import { ReadinessPage } from './ReadinessPage'

function ReadinessHarness({
  initialForm = {
    date: '2026-12-07',
    energy: 3,
    sleep_hours: '',
    sleep_quality: 4,
    sleep_start: '2026-12-06T23:00',
    sleep_end: '2026-12-07T07:00',
  },
  biologicalState = {
    current_energy: 3,
    manual_energy: 3,
    circadian_energy: 5,
    wearable_energy: 3,
    effective_energy: 4,
  },
  wearableData = null,
  readinessData = null,
  onEnergySet = vi.fn(),
  onReadinessSubmit = vi.fn((e) => e.preventDefault()),
  onNavigate = vi.fn(),
  busy = '',
  error = '',
}) {
  const [readinessForm, setReadinessForm] = useState(initialForm)
  return (
    <ReadinessPage
      currentHour={10}
      biologicalState={biologicalState}
      wearableData={wearableData}
      readinessData={readinessData}
      readinessForm={readinessForm}
      setReadinessForm={setReadinessForm}
      handleEnergySet={onEnergySet}
      handleReadinessSubmit={onReadinessSubmit}
      energyForHour={energyForHour}
      onNavigate={onNavigate}
      busy={busy}
      error={error}
    />
  )
}

describe('ReadinessPage', () => {
  it('renders trust banner, triggers energy selection, and computes sleep duration display', async () => {
    const user = userEvent.setup()
    const onEnergySet = vi.fn()
    const onReadinessSubmit = vi.fn((e) => e.preventDefault())

    render(
      <ReadinessHarness
        onEnergySet={onEnergySet}
        onReadinessSubmit={onReadinessSubmit}
      />,
    )

    expect(
      screen.getAllByText(/Wearable energy is a heuristic estimate, not a clinically validated measurement/i),
    ).toHaveLength(2)
    expect(screen.getByText('Currently recorded:')).toHaveTextContent('Level 3/5')
    expect(screen.getByText('8h 0m duration')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: /4\s*High/i }))
    expect(onEnergySet).toHaveBeenCalledWith(4)

    const wakeInput = screen.getByLabelText('Woke Up')
    await user.clear(wakeInput)
    await user.type(wakeInput, '2026-12-06T22:00')
    expect(screen.getByText('Invalid interval (end before start)')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Save Daily Readiness Check-In' }))
    expect(onReadinessSubmit).toHaveBeenCalledTimes(1)
  })

  it('displays readiness score breakdown and biological energy breakdown for empty vs saved snapshots', async () => {
    const user = userEvent.setup()
    const onNavigate = vi.fn()

    const { rerender } = render(
      <ReadinessHarness
        onNavigate={onNavigate}
        readinessData={{
          readiness: {
            score: 88,
            level: 'high',
            summary: 'Readiness is high (88/100).',
            components: {
              sleep_hours: { value: 8, score: 100, weight: 0.35 },
              sleep_quality: { value: 4, score: 75, weight: 0.25 },
              energy: { value: 4, score: 75, weight: 0.4 },
            },
          },
        }}
      />,
    )

    expect(screen.getByText('88')).toBeInTheDocument()
    expect(screen.getByText('High Capacity')).toBeInTheDocument()
    expect(screen.getByText('100%')).toBeInTheDocument()
    expect(screen.getByText('No snapshot')).toBeInTheDocument()
    expect(screen.getByText('Fallback to manual energy')).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Add Manual Wearable Snapshot' }))
    expect(onNavigate).toHaveBeenCalledWith('settings')

    rerender(
      <ReadinessHarness
        onNavigate={onNavigate}
        wearableData={{
          sleep_hours: 7.5,
          resting_heart_rate: 58,
          hrv: 62,
          steps: 8500,
          active_minutes: 45,
        }}
        biologicalState={{
          current_energy: 3,
          manual_energy: 3,
          circadian_energy: 5,
          wearable_energy: 4,
          effective_energy: 4,
        }}
      />,
    )

    expect(screen.getByText('Snapshot saved')).toBeInTheDocument()
    expect(screen.getByText('7.5h sleep · 58 bpm · HRV 62')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Edit Manual Wearable Snapshot' })).toBeInTheDocument()
  })
})
