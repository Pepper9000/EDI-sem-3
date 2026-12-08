import React, { useState } from 'react'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { EMPTY_WEARABLE_DRAFT, wearableSnapshotToDraft } from '../../utils/wearable'
import { SettingsPage } from './SettingsPage'

const baseSettings = {
  end_of_day: '22:00',
  continuous_work_minutes: 90,
  recovery_break_minutes: 15,
}

function SettingsHarness({
  initialTheme = 'light',
  settings = baseSettings,
  wearableData = null,
  biologicalState = null,
  profilePicture = null,
  onThemeChange = vi.fn(),
  onSettingsSubmit = vi.fn((e) => e.preventDefault()),
  onWearableSubmit = vi.fn((e) => e.preventDefault()),
  onWearableClear = vi.fn(),
  onSaveProfilePicture = vi.fn().mockResolvedValue(undefined),
  onRemoveProfilePicture = vi.fn().mockResolvedValue(undefined),
  onLogout = vi.fn(),
  busy = '',
  error = '',
}) {
  const [themePreference, setThemePreference] = useState(initialTheme)
  const [settingsDraft, setSettingsDraft] = useState(settings)
  const [wearableDraft, setWearableDraft] = useState(
    wearableData ? wearableSnapshotToDraft(wearableData) : EMPTY_WEARABLE_DRAFT,
  )

  return (
    <SettingsPage
      themePreference={themePreference}
      setThemePreference={(val) => {
        setThemePreference(val)
        onThemeChange(val)
      }}
      settings={settings}
      settingsDraft={settingsDraft}
      setSettingsDraft={setSettingsDraft}
      handleSettingsSubmit={onSettingsSubmit}
      wearableData={wearableData}
      wearableDraft={wearableDraft}
      setWearableDraft={setWearableDraft}
      handleWearableSubmit={onWearableSubmit}
      handleWearableClear={onWearableClear}
      biologicalState={biologicalState}
      currentUser={{ username: 'sam', profile_picture: profilePicture }}
      onSaveProfilePicture={onSaveProfilePicture}
      onRemoveProfilePicture={onRemoveProfilePicture}
      onLogout={onLogout}
      busy={busy}
      error={error}
    />
  )
}

describe('SettingsPage', () => {
  it('handles theme selection, scheduling preference changes, and sign out', async () => {
    const user = userEvent.setup()
    const onThemeChange = vi.fn()
    const onSettingsSubmit = vi.fn((e) => e.preventDefault())
    const onLogout = vi.fn()

    render(
      <SettingsHarness
        onThemeChange={onThemeChange}
        onSettingsSubmit={onSettingsSubmit}
        onLogout={onLogout}
      />,
    )

    await user.selectOptions(screen.getByLabelText('Theme preference'), 'dark')
    expect(onThemeChange).toHaveBeenCalledWith('dark')

    const saveSettingsBtn = screen.getByRole('button', { name: 'Save scheduling settings' })
    expect(saveSettingsBtn).toBeDisabled()

    const workInput = screen.getByLabelText('Continuous work (minutes)')
    await user.clear(workInput)
    await user.type(workInput, '75')
    expect(saveSettingsBtn).toBeEnabled()

    await user.click(saveSettingsBtn)
    expect(onSettingsSubmit).toHaveBeenCalledTimes(1)

    expect(screen.getByText('sam')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Sign out' }))
    expect(onLogout).toHaveBeenCalledTimes(1)
  })

  it('supports Manual Wearable Snapshot sample loading, saving, updating, clearing, and error display', async () => {
    const user = userEvent.setup()
    const onWearableSubmit = vi.fn((e) => e.preventDefault())
    const onWearableClear = vi.fn()

    const { rerender } = render(
      <SettingsHarness
        onWearableSubmit={onWearableSubmit}
        onWearableClear={onWearableClear}
        error="Resting heart rate must be positive"
      />,
    )

    expect(screen.getByRole('alert')).toHaveTextContent('Resting heart rate must be positive')
    expect(screen.getByRole('heading', { name: 'Manual Wearable Snapshot' })).toBeInTheDocument()
    expect(screen.getByText('No snapshot')).toBeInTheDocument()
    expect(screen.getByText(/Wearable energy is a heuristic estimate, not a clinically validated measurement/i)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Clear snapshot' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Load sample values' }))
    expect(screen.getByLabelText('Sleep hours (0–24)')).toHaveValue(7.5)
    expect(screen.getByLabelText('Steps')).toHaveValue(8500)

    await user.click(screen.getByRole('button', { name: 'Save snapshot' }))
    expect(onWearableSubmit).toHaveBeenCalledTimes(1)

    const savedSnapshot = {
      sleep_hours: 7.5,
      resting_heart_rate: 58,
      hrv: 62,
      steps: 8500,
      active_minutes: 45,
    }
    rerender(
      <SettingsHarness
        wearableData={savedSnapshot}
        biologicalState={{ wearable_energy: 4, effective_energy: 4 }}
        onWearableSubmit={onWearableSubmit}
        onWearableClear={onWearableClear}
      />,
    )

    expect(screen.getByText('Snapshot saved')).toBeInTheDocument()
    expect(screen.getByText(/Heuristic wearable energy estimate:/i)).toHaveTextContent('4/5')
    expect(screen.getByRole('button', { name: 'Update snapshot' })).toBeDisabled()

    await user.click(screen.getByRole('button', { name: 'Clear snapshot' }))
    expect(onWearableClear).toHaveBeenCalledTimes(1)
  })

  it('supports uploading, previewing, saving, replacing, rejecting invalid files, and removing profile picture', async () => {
    const user = userEvent.setup({ applyAccept: false })
    const onSaveProfilePicture = vi.fn().mockResolvedValue(undefined)
    const onRemoveProfilePicture = vi.fn().mockResolvedValue(undefined)

    const { rerender } = render(
      <SettingsHarness
        onSaveProfilePicture={onSaveProfilePicture}
        onRemoveProfilePicture={onRemoveProfilePicture}
      />,
    )

    const fileInput = screen.getByLabelText('Choose profile picture file')
    expect(screen.getByRole('button', { name: 'Upload picture' })).toBeInTheDocument()

    // Invalid format rejected cleanly
    const svgFile = new File(['<svg></svg>'], 'avatar.svg', { type: 'image/svg+xml' })
    await user.upload(fileInput, svgFile)
    expect(await screen.findByRole('alert')).toHaveTextContent(/JPEG, PNG, or WebP/i)
    expect(screen.queryByRole('button', { name: 'Save picture' })).not.toBeInTheDocument()

    // Valid PNG shows preview and saves
    const pngFile = new File([new Uint8Array([137, 80, 78, 71, 13, 10, 26, 10])], 'avatar.png', {
      type: 'image/png',
    })
    await user.upload(fileInput, pngFile)
    expect(await screen.findByAltText('Selected profile picture preview')).toBeInTheDocument()
    const saveBtn = screen.getByRole('button', { name: 'Save picture' })
    await user.click(saveBtn)
    expect(onSaveProfilePicture).toHaveBeenCalledTimes(1)
    expect(onSaveProfilePicture.mock.calls[0][0]).toMatch(/^data:image\/png;base64,/)

    // When saved picture exists, shows Replace and Remove buttons
    rerender(
      <SettingsHarness
        profilePicture="data:image/png;base64,AQIDBA=="
        onSaveProfilePicture={onSaveProfilePicture}
        onRemoveProfilePicture={onRemoveProfilePicture}
      />,
    )
    expect(screen.getByAltText('sam profile picture')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Replace picture' })).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Remove picture' }))
    expect(onRemoveProfilePicture).toHaveBeenCalledTimes(1)
  })
})
