import React from 'react'
import { getWearableStatusLabel } from '../../utils/wearable'

export function ReadinessPage({
  currentHour = 10,
  biologicalState = {},
  wearableData = null,
  readinessData,
  readinessForm,
  setReadinessForm,
  handleEnergySet,
  handleReadinessSubmit,
  energyForHour,
  onNavigate,
  busy,
  error,
  _statusMessage,
}) {
  // currentHour received via prop
  const currentEnergy = biologicalState?.current_energy ?? biologicalState?.manual_energy ?? 3
  const circadianEnergy = biologicalState?.circadian_energy ?? energyForHour(currentHour)
  const wearableEnergy = biologicalState?.wearable_energy ?? currentEnergy
  const effectiveEnergy = biologicalState?.effective_energy ?? currentEnergy
  const wearableStatusLabel = getWearableStatusLabel(wearableData)
  const readiness = readinessData?.readiness || null
  const readinessScore = readiness?.score ?? null
  const readinessLevel = readiness?.level
  const components = readiness?.components || {}

  // Calculate sleep duration helper from ISO strings
  const getSleepDurationDisplay = () => {
    if (!readinessForm.sleep_start || !readinessForm.sleep_end) return ''
    try {
      const s = new Date(readinessForm.sleep_start)
      const e = new Date(readinessForm.sleep_end)
      const diffMs = e - s
      if (diffMs <= 0) return 'Invalid interval (end before start)'
      const totalMins = Math.round(diffMs / (60 * 1000))
      const h = Math.floor(totalMins / 60)
      const m = totalMins % 60
      return `${h}h ${m}m duration`
    } catch {
      return ''
    }
  }

  const hoursArray = Array.from({ length: 24 }, (_, i) => i)

  return (
    <div className="page-container readiness-page">
      {error && <div className="error-banner" role="alert">{error}</div>}


      {/* Trust & Transparency Banner */}
      <div className="trust-banner">
        <span className="trust-icon">ℹ</span>
        <div className="trust-text">
          <strong>Self-Reported &amp; Manual Snapshot Metrics:</strong> Readiness scores and circadian recommendations come from your manual energy ratings, sleep entries, and optional Manual Wearable Snapshots. Wearable energy is a heuristic estimate, not a clinically validated measurement, and DayPlan does not connect to smartwatches or external health platforms.
        </div>
      </div>

      <div className="readiness-grid-columns">
        {/* Left Column: Energy Buttons & Sleep Check-In Form */}
        <div className="readiness-inputs-col">
          {/* Current Energy Level Rating */}
          <section className="panel energy-checkin-panel">
            <span className="eyebrow">MOMENTARY STATE</span>
            <h2>Current Energy Rating</h2>
            <p className="panel-desc">
              How focused and alert do you feel right now? Tap a level to instantly adjust the adaptive schedule.
            </p>

            <div className="energy-scale-container">
              {[1, 2, 3, 4, 5].map((level) => {
                const isSelected = currentEnergy === level
                const labels = ['Drained', 'Low', 'Moderate', 'High', 'Peak']
                return (
                  <button
                    key={level}
                    type="button"
                    className={`energy-level-btn ${isSelected ? 'selected' : ''}`}
                    aria-pressed={isSelected}
                    onClick={() => handleEnergySet(level)}
                    disabled={Boolean(busy)}
                    title={`Set energy to ${level} - ${labels[level - 1]}`}
                  >
                    <span className="level-num">{level}</span>
                    <span className="level-label">{labels[level - 1]}</span>
                  </button>
                )
              })}
            </div>
            <div className="energy-current-note">
              Currently recorded: <strong>Level {currentEnergy}/5</strong>
            </div>
          </section>

          {/* Sleep & Morning Readiness Check-In Form */}
          <section className="panel sleep-form-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">DAILY CHECK-IN</span>
                <h2>Sleep & Recovery Log</h2>
              </div>
            </div>

            <form onSubmit={handleReadinessSubmit} className="form-stack">
              <label className="field-label">
                Check-in Date
                <input
                  type="date"
                  required
                  value={readinessForm.date}
                  onChange={(e) => setReadinessForm({ ...readinessForm, date: e.target.value })}
                  disabled={Boolean(busy)}
                />
              </label>

              <div className="two-fields">
                <label className="field-label">
                  Fell Asleep
                  <input
                    type="datetime-local"
                    required
                    value={readinessForm.sleep_start}
                    onChange={(e) => setReadinessForm({ ...readinessForm, sleep_start: e.target.value })}
                    disabled={Boolean(busy)}
                  />
                </label>
                <label className="field-label">
                  Woke Up
                  <input
                    type="datetime-local"
                    required
                    value={readinessForm.sleep_end}
                    onChange={(e) => setReadinessForm({ ...readinessForm, sleep_end: e.target.value })}
                    disabled={Boolean(busy)}
                  />
                </label>
              </div>

              {getSleepDurationDisplay() && (
                <div className="sleep-duration-calc">
                  <span>Calculated Interval: <strong>{getSleepDurationDisplay()}</strong></span>
                </div>
              )}

              <label className="field-label" style={{ marginTop: '8px' }}>
                Sleep Quality Rating (1 - 5)
                <div className="slider-row">
                  <input
                    type="range"
                    min="1"
                    max="5"
                    value={readinessForm.sleep_quality}
                    onChange={(e) => setReadinessForm({ ...readinessForm, sleep_quality: Number(e.target.value) })}
                    disabled={Boolean(busy)}
                  />
                  <span className="slider-val">{readinessForm.sleep_quality}/5 Stars</span>
                </div>
              </label>

              <button
                type="submit"
                className="button button-primary button-wide"
                disabled={Boolean(busy)}
                style={{ marginTop: '12px' }}
              >
                {busy === 'readiness' ? 'Saving check-in…' : 'Save Daily Readiness Check-In'}
              </button>
            </form>
          </section>
        </div>

        {/* Right Column: Readiness Score Breakdown & Circadian Curve */}
        <div className="readiness-visuals-col">
          {/* Readiness Score Breakdown Card */}
          <section className="panel readiness-breakdown-panel">
            <span className="eyebrow">READINESS INDEX</span>
            <h2>Today's Readiness Score</h2>

            <div className="readiness-score-hero">
              <div className="score-hero-badge">
                <span className="score-hero-num">{readinessScore !== null ? readinessScore : '--'}</span>
                <span className="score-hero-denom">/100</span>
              </div>
              <div className="score-hero-details">
                <strong className="score-hero-status">
                  {readinessScore !== null
                    ? (readinessLevel === 'high' ? 'High Capacity' : readinessLevel === 'moderate' ? 'Moderate Capacity' : 'Rest Advised')
                    : 'Awaiting Check-in'}
                </strong>
                <p className="score-hero-desc">
                  {readiness?.summary || 'Composite readiness based on your sleep interval, sleep quality rating, and morning energy.'}
                </p>
              </div>
            </div>

            {/* Breakdown Components */}
            <div className="breakdown-components-grid">
              <div className="breakdown-item">
                <span className="breakdown-label">Sleep Duration</span>
                <strong>{components.sleep_hours ? `${components.sleep_hours.score}%` : '—'}</strong>
                <span className="breakdown-sub">
                  {components.sleep_hours
                    ? `${components.sleep_hours.value}h (weight ${Math.round((components.sleep_hours.weight || 0) * 100)}%)`
                    : 'Not recorded'}
                </span>
              </div>
              <div className="breakdown-item">
                <span className="breakdown-label">Sleep Quality</span>
                <strong>{components.sleep_quality ? `${components.sleep_quality.score}%` : '—'}</strong>
                <span className="breakdown-sub">
                  {components.sleep_quality
                    ? `${components.sleep_quality.value}/5 (weight ${Math.round((components.sleep_quality.weight || 0) * 100)}%)`
                    : 'Not recorded'}
                </span>
              </div>
              <div className="breakdown-item">
                <span className="breakdown-label">Subjective Energy</span>
                <strong>{components.energy ? `${components.energy.score}%` : '—'}</strong>
                <span className="breakdown-sub">
                  {components.energy
                    ? `Rating: ${components.energy.value}/5 (weight ${Math.round((components.energy.weight || 0) * 100)}%)`
                    : `Manual rating: ${currentEnergy}/5`}
                </span>
              </div>
            </div>
          </section>

          {/* 24-Hour Circadian Energy Profile */}
          <section className="panel circadian-curve-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">ENERGY RHYTHM</span>
                <h2>Circadian Energy Profile</h2>
              </div>
              <span className="subtle-pill">Current: {currentHour}:00</span>
            </div>
            <p className="panel-desc">
              Standard biological alertness rhythm throughout a 24-hour cycle. High difficulty tasks are placed during peak energy windows (09:00 - 12:00 and 14:00 - 17:00).
            </p>

            <div className="circadian-chart-bars">
              {hoursArray.map((hour) => {
                const energy = energyForHour(hour)
                const isCurrent = hour === currentHour
                const heightPercent = (energy / 5) * 100
                return (
                  <div key={hour} className={`circadian-bar-col ${isCurrent ? 'current-hour' : ''}`}>
                    <div className="bar-track">
                      <div
                        className="bar-fill"
                        style={{ height: `${heightPercent}%` }}
                        title={`${hour}:00 - Expected Energy: ${energy}/5`}
                      />
                    </div>
                    <span className="hour-tag">{hour % 3 === 0 ? `${hour}h` : ''}</span>
                  </div>
                )
              })}
            </div>

            <div className="circadian-legend">
              <span className="legend-chip peak-chip">● Peak (09:00 - 12:00)</span>
              <span className="legend-chip post-lunch-chip">● Post-lunch Dip (12:00 - 14:00)</span>
              <span className="legend-chip afternoon-chip">● Secondary Peak (14:00 - 17:00)</span>
              <span className="legend-chip evening-chip">● Wind Down (20:00+)</span>
            </div>
          </section>

          {/* Biological Energy Breakdown */}
          <section className="panel biological-breakdown-panel" aria-labelledby="biological-breakdown-title">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">BIOLOGICAL COMPOSITE</span>
                <h2 id="biological-breakdown-title">Biological Energy Breakdown</h2>
              </div>
              <span className={`status-tag ${wearableData ? 'status-completed' : 'status-neutral'}`}>
                {wearableStatusLabel}
              </span>
            </div>
            <p className="panel-desc">
              Effective energy combines your manual rating, current circadian hour, and optional Manual Wearable Snapshot. Wearable energy is a heuristic estimate, not a clinically validated measurement.
            </p>

            <div className="biological-metrics-grid">
              <div className="breakdown-item">
                <span className="breakdown-label">Manual Energy</span>
                <strong>{currentEnergy}/5</strong>
                <span className="breakdown-sub">Self-reported level</span>
              </div>
              <div className="breakdown-item">
                <span className="breakdown-label">Circadian Energy</span>
                <strong>{circadianEnergy}/5</strong>
                <span className="breakdown-sub">Hour {currentHour}:00 profile</span>
              </div>
              <div className="breakdown-item">
                <span className="breakdown-label">Wearable (Heuristic)</span>
                <strong>{wearableEnergy}/5</strong>
                <span className="breakdown-sub">
                  {wearableData
                    ? `${wearableData.sleep_hours}h sleep · ${wearableData.resting_heart_rate} bpm · HRV ${wearableData.hrv}`
                    : 'Fallback to manual energy'}
                </span>
              </div>
              <div className="breakdown-item biological-effective-item">
                <span className="breakdown-label">Effective Energy</span>
                <strong>{effectiveEnergy}/5</strong>
                <span className="breakdown-sub">Tri-factor scheduler input</span>
              </div>
            </div>

            {onNavigate && (
              <div className="biological-breakdown-actions">
                <button
                  type="button"
                  className="button button-quiet button-sm"
                  onClick={() => onNavigate('settings')}
                  disabled={Boolean(busy)}
                >
                  {wearableData ? 'Edit Manual Wearable Snapshot' : 'Add Manual Wearable Snapshot'}
                </button>
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
