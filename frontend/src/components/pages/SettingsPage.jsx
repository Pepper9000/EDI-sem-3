import React from 'react'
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
  onLogout,
  busy,
  error = '',
}) {
  const wearableStatusLabel = getWearableStatusLabel(wearableData)
  const wearableEnergyEstimate = biologicalState?.wearable_energy ?? computeWearableEnergyPreview(wearableData)
  const effectiveEnergy = biologicalState?.effective_energy ?? null
  const draftMatchesSaved = isWearableDraftMatchingSnapshot(wearableDraft, wearableData)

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
          <div className="settings-account-row">
            <div>
              <strong>{currentUser?.username || 'User'}</strong>
              <span className="subtext">Standard account</span>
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
