import React, { useRef, useState } from 'react'
import { prepareAvatarDataUri } from '../../utils/profilePicture'
import {
  EMPTY_WEARABLE_DRAFT,
  SAMPLE_WEARABLE_SNAPSHOT,
  computeWearableEnergyPreview,
  getWearableStatusLabel,
  isWearableDraftMatchingSnapshot,
} from '../../utils/wearable'

export function SettingsPage({
  themePreference,
  setThemePreference,
  settings,
  settingsDraft,
  setSettingsDraft,
  handleSettingsSubmit,
  wearableData = null,
  wearableDraft = EMPTY_WEARABLE_DRAFT,
  setWearableDraft,
  handleWearableSubmit,
  handleWearableClear,
  biologicalState = null,
  currentUser,
  onSaveProfilePicture,
  onRemoveProfilePicture,
  onLogout,
  busy,
  error = '',
}) {
  const fileInputRef = useRef(null)
  const [avatarPreview, setAvatarPreview] = useState(null)
  const [avatarError, setAvatarError] = useState('')
  const [preparingAvatar, setPreparingAvatar] = useState(false)

  const wearableStatusLabel = getWearableStatusLabel(wearableData)
  const wearableEnergyEstimate = biologicalState?.wearable_energy ?? computeWearableEnergyPreview(wearableData)
  const effectiveEnergy = biologicalState?.effective_energy ?? null
  const draftMatchesSaved = isWearableDraftMatchingSnapshot(wearableDraft, wearableData)

  const savedAvatar = currentUser?.profile_picture || null
  const displayAvatar = avatarPreview || savedAvatar
  const userInitial = (currentUser?.username || 'User').charAt(0).toUpperCase()

  const handleFileChange = async (event) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setAvatarError('')
    setPreparingAvatar(true)
    try {
      const prepared = await prepareAvatarDataUri(file)
      setAvatarPreview(prepared)
    } catch (err) {
      setAvatarError(err.message || 'Unable to process image.')
      setAvatarPreview(null)
    } finally {
      setPreparingAvatar(false)
    }
  }

  const handleSaveAvatar = async () => {
    if (!avatarPreview || !onSaveProfilePicture) return
    setAvatarError('')
    try {
      await onSaveProfilePicture(avatarPreview)
      setAvatarPreview(null)
    } catch (err) {
      setAvatarError(err.message || 'Could not save profile picture.')
    }
  }

  const handleRemoveAvatar = async () => {
    setAvatarError('')
    setAvatarPreview(null)
    if (onRemoveProfilePicture) {
      await onRemoveProfilePicture()
    }
  }

  return (
    <div className="settings-page-content">
      {error && <div className="error-banner" role="alert" style={{ marginBottom: '16px' }}>{error}</div>}
      <section className="panel settings-panel" aria-label="Settings">
        <form onSubmit={handleSettingsSubmit}>
          <section className="settings-section" aria-labelledby="settings-appearance-title">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">DISPLAY</span>
                <h2 id="settings-appearance-title">Appearance</h2>
              </div>
            </div>
            <label className="field-label settings-theme-field">
              Theme preference
              <select
                value={themePreference}
                onChange={(event) => setThemePreference(event.target.value)}
                aria-label="Theme preference"
              >
                <option value="system">System</option>
                <option value="light">Light mode</option>
                <option value="dark">Dark mode</option>
              </select>
            </label>
          </section>

          <section className="settings-section" aria-labelledby="settings-scheduling-title">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">PLANNING</span>
                <h2 id="settings-scheduling-title">Scheduling</h2>
              </div>
            </div>
            <div className="settings-fields-grid">
              <label className="field-label">
                Planning cutoff
                <input
                  type="time"
                  min="17:00"
                  max="23:59"
                  required
                  value={settingsDraft.end_of_day}
                  onChange={(event) => setSettingsDraft((current) => ({
                    ...current,
                    end_of_day: event.target.value,
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
              <label className="field-label">
                Continuous work (minutes)
                <input
                  type="number"
                  min="30"
                  max="240"
                  step="1"
                  required
                  value={settingsDraft.continuous_work_minutes}
                  onChange={(event) => setSettingsDraft((current) => ({
                    ...current,
                    continuous_work_minutes: Number(event.target.value),
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
              <label className="field-label">
                Recovery break (minutes)
                <input
                  type="number"
                  min="5"
                  max="60"
                  step="1"
                  required
                  value={settingsDraft.recovery_break_minutes}
                  onChange={(event) => setSettingsDraft((current) => ({
                    ...current,
                    recovery_break_minutes: Number(event.target.value),
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
            </div>
            <p className="settings-hint">Limits: 30–240 minutes of continuous work and 5–60 minutes per recovery break.</p>
            <div className="settings-actions">
              <button
                type="submit"
                className="button button-primary"
                disabled={Boolean(busy) || (
                  settingsDraft.end_of_day === settings.end_of_day
                  && settingsDraft.continuous_work_minutes === settings.continuous_work_minutes
                  && settingsDraft.recovery_break_minutes === settings.recovery_break_minutes
                )}
              >
                {busy === 'settings' ? 'Saving…' : 'Save scheduling settings'}
              </button>
            </div>
          </section>
        </form>

        <section className="settings-section" aria-labelledby="settings-account-title">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">PROFILE</span>
              <h2 id="settings-account-title">Account</h2>
            </div>
          </div>

          <div className="settings-avatar-card">
            <div className="settings-avatar-preview-frame" aria-label="Profile picture preview">
              {displayAvatar ? (
                <img
                  src={displayAvatar}
                  alt={avatarPreview ? 'Selected profile picture preview' : `${currentUser?.username || 'User'} profile picture`}
                  className="settings-avatar-img"
                />
              ) : (
                <span className="settings-avatar-initials" aria-hidden="true">{userInitial}</span>
              )}
            </div>

            <div className="settings-avatar-meta">
              <div className="settings-avatar-identity">
                <strong>{currentUser?.username || 'User'}</strong>
                <span className="subtext">
                  {avatarPreview ? 'Unsaved preview · Square centered crop' : 'JPEG, PNG, or WebP · Max 2 MB'}
                </span>
              </div>

              <input
                ref={fileInputRef}
                type="file"
                accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
                className="sr-only"
                aria-label="Choose profile picture file"
                onChange={handleFileChange}
                disabled={Boolean(busy) || preparingAvatar}
              />

              <div className="settings-avatar-actions">
                <button
                  type="button"
                  className="button button-quiet button-sm"
                  onClick={() => fileInputRef.current?.click()}
                  disabled={Boolean(busy) || preparingAvatar}
                >
                  {preparingAvatar ? 'Loading…' : displayAvatar ? 'Replace picture' : 'Upload picture'}
                </button>

                {avatarPreview && (
                  <>
                    <button
                      type="button"
                      className="button button-primary button-sm"
                      onClick={handleSaveAvatar}
                      disabled={Boolean(busy) || preparingAvatar}
                    >
                      {busy === 'avatar' ? 'Saving…' : 'Save picture'}
                    </button>
                    <button
                      type="button"
                      className="button button-quiet button-sm"
                      onClick={() => {
                        setAvatarPreview(null)
                        setAvatarError('')
                      }}
                      disabled={Boolean(busy)}
                    >
                      Cancel
                    </button>
                  </>
                )}

                {savedAvatar && !avatarPreview && (
                  <button
                    type="button"
                    className="button button-danger-quiet button-sm"
                    onClick={handleRemoveAvatar}
                    disabled={Boolean(busy)}
                  >
                    Remove picture
                  </button>
                )}
              </div>

              {avatarError && (
                <p className="field-error" role="alert" style={{ marginTop: '6px' }}>{avatarError}</p>
              )}
            </div>
          </div>

          <div className="settings-account-row">
            <div>
              <span className="eyebrow" style={{ display: 'block', marginBottom: '2px' }}>SESSION</span>
              <span className="subtext">Signed in as {currentUser?.username || 'User'}</span>
            </div>
            <button type="button" className="button button-quiet" onClick={onLogout} disabled={Boolean(busy)}>
              Sign out
            </button>
          </div>
        </section>

        <section className="settings-section" aria-labelledby="settings-integrations-title">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">MANUAL SNAPSHOT</span>
              <h2 id="settings-integrations-title">Manual Wearable Snapshot</h2>
            </div>
            <span className={`status-tag ${wearableData ? 'status-completed' : 'status-neutral'}`}>
              {wearableStatusLabel}
            </span>
          </div>
          <p className="panel-desc">
            Record a manual wearable snapshot (sleep, resting heart rate, HRV, steps, and active minutes). No external hardware, OAuth, or Health Connect sync is connected. Wearable energy is a heuristic estimate, not a clinically validated measurement.
          </p>

          <form onSubmit={handleWearableSubmit} className="form-stack">
            <div className="settings-fields-grid wearable-fields-grid">
              <label className="field-label">
                Sleep hours (0–24)
                <input
                  type="number"
                  min="0"
                  max="24"
                  step="0.1"
                  required
                  placeholder="e.g. 7.5"
                  value={wearableDraft.sleep_hours}
                  onChange={(event) => setWearableDraft((current) => ({
                    ...current,
                    sleep_hours: event.target.value,
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
              <label className="field-label">
                Resting heart rate (bpm)
                <input
                  type="number"
                  min="1"
                  step="1"
                  required
                  placeholder="e.g. 58"
                  value={wearableDraft.resting_heart_rate}
                  onChange={(event) => setWearableDraft((current) => ({
                    ...current,
                    resting_heart_rate: event.target.value,
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
              <label className="field-label">
                HRV (ms)
                <input
                  type="number"
                  min="0"
                  step="0.1"
                  required
                  placeholder="e.g. 62"
                  value={wearableDraft.hrv}
                  onChange={(event) => setWearableDraft((current) => ({
                    ...current,
                    hrv: event.target.value,
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
              <label className="field-label">
                Steps
                <input
                  type="number"
                  min="0"
                  step="1"
                  required
                  placeholder="e.g. 8500"
                  value={wearableDraft.steps}
                  onChange={(event) => setWearableDraft((current) => ({
                    ...current,
                    steps: event.target.value,
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
              <label className="field-label">
                Active minutes
                <input
                  type="number"
                  min="0"
                  step="1"
                  required
                  placeholder="e.g. 45"
                  value={wearableDraft.active_minutes}
                  onChange={(event) => setWearableDraft((current) => ({
                    ...current,
                    active_minutes: event.target.value,
                  }))}
                  disabled={Boolean(busy)}
                />
              </label>
            </div>

            {wearableData && (
              <p className="settings-hint">
                Heuristic wearable energy estimate: <strong>{wearableEnergyEstimate}/5</strong>
                {effectiveEnergy !== null ? (
                  <> · Effective energy: <strong>{effectiveEnergy}/5</strong></>
                ) : null}
              </p>
            )}

            <div className="settings-actions wearable-actions">
              <button
                type="button"
                className="button button-quiet button-sm"
                onClick={() => setWearableDraft({ ...SAMPLE_WEARABLE_SNAPSHOT })}
                disabled={Boolean(busy)}
              >
                Load sample values
              </button>
              {wearableData && (
                <button
                  type="button"
                  className="button button-danger-quiet button-sm"
                  onClick={handleWearableClear}
                  disabled={Boolean(busy)}
                >
                  {busy === 'wearable-clear' ? 'Clearing…' : 'Clear snapshot'}
                </button>
              )}
              <button
                type="submit"
                className="button button-primary"
                disabled={Boolean(busy) || draftMatchesSaved}
              >
                {busy === 'wearable' ? 'Saving…' : wearableData ? 'Update snapshot' : 'Save snapshot'}
              </button>
            </div>
          </form>
        </section>
      </section>
    </div>
  )
}
