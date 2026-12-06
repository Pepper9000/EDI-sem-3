import React from 'react'

export function SettingsPage({
  themePreference,
  setThemePreference,
  settings,
  settingsDraft,
  setSettingsDraft,
  handleSettingsSubmit,
  currentUser,
  onLogout,
  busy,
}) {
  return (
    <div className="settings-page-content">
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
              <span className="eyebrow">CONNECTIONS</span>
              <h2 id="settings-integrations-title">Integrations</h2>
            </div>
          </div>
          <p className="settings-hint">No external integrations are configured.</p>
        </section>
      </section>
    </div>
  )
}
