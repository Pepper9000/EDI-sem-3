import React, { useState } from 'react'
import { CalendarIcon, LockIcon, RepeatIcon, CheckIcon, BanIcon, CloseIcon } from '../Icons'

export function AvailabilityPage({
  horizonDays = [],
  availability = [],
  availabilityForm,
  setAvailabilityForm,
  availabilityMode: _availabilityMode,
  setAvailabilityMode,
  weeklyForm,
  setWeeklyForm,
  selectedWeekdays = [],
  toggleWeekday,
  handleWeeklyAvailabilitySubmit,
  handleAvailabilitySubmit,
  handleAvailabilityDelete,
  timeBlocks = [],
  busyBlockForm,
  setBusyBlockForm,
  busyTypeMode: _busyTypeMode,
  setBusyTypeMode,
  selectedBusyWeekdays = [],
  toggleBusyWeekday,
  handleBusyBlockSubmit,
  handleWeeklyBusyBlockSubmit,
  handleBusyBlockDelete,
  handleRecurringBusyRuleDelete,
  handleClearAllBusyBlocks,
  settings = {},
  endOfDayDraft,
  setEndOfDayDraft,
  handleEndOfDaySubmit,
  busy,
  error,
  _statusMessage,
}) {
  // Unified Add Time state
  const [isAddingTime, setIsAddingTime] = useState(false)
  const [timeCategory, setTimeCategory] = useState('available') // 'available' | 'busy'
  const [recurrenceType, setRecurrenceType] = useState('weekly') // 'weekly' | 'single'
  const [validationError, setValidationError] = useState('')

  const weekdaysList = [
    { key: 'monday', label: 'Mon' },
    { key: 'tuesday', label: 'Tue' },
    { key: 'wednesday', label: 'Wed' },
    { key: 'thursday', label: 'Thu' },
    { key: 'friday', label: 'Fri' },
    { key: 'saturday', label: 'Sat' },
    { key: 'sunday', label: 'Sun' },
  ]

  const activeWeekdays = timeCategory === 'available' ? selectedWeekdays : selectedBusyWeekdays
  const toggleActiveWeekday = timeCategory === 'available' ? toggleWeekday : toggleBusyWeekday

  const handleWeekdayPreset = (type) => {
    const applyToDay = (dayKey, shouldBeSelected) => {
      const isSelected = activeWeekdays.includes(dayKey)
      if (shouldBeSelected !== isSelected) {
        toggleActiveWeekday(dayKey)
      }
    }

    if (type === 'all') {
      weekdaysList.forEach((w) => applyToDay(w.key, true))
    } else if (type === 'weekdays') {
      const standard = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday']
      weekdaysList.forEach((w) => applyToDay(w.key, standard.includes(w.key)))
    } else if (type === 'weekend') {
      const weekend = ['saturday', 'sunday']
      weekdaysList.forEach((w) => applyToDay(w.key, weekend.includes(w.key)))
    }
  }

  // Active form values based on category and recurrence
  const currentStartTime =
    timeCategory === 'available'
      ? recurrenceType === 'weekly'
        ? weeklyForm.start_time
        : availabilityForm.start_time
      : busyBlockForm.start_time

  const currentEndTime =
    timeCategory === 'available'
      ? recurrenceType === 'weekly'
        ? weeklyForm.end_time
        : availabilityForm.end_time
      : busyBlockForm.end_time

  const currentDate =
    timeCategory === 'available'
      ? availabilityForm.date
      : busyBlockForm.date

  const handleStartTimeChange = (val) => {
    setValidationError('')
    if (timeCategory === 'available') {
      if (recurrenceType === 'weekly') {
        setWeeklyForm((prev) => ({ ...prev, start_time: val }))
      } else {
        setAvailabilityForm((prev) => ({ ...prev, start_time: val }))
      }
    } else {
      setBusyBlockForm((prev) => ({ ...prev, start_time: val }))
    }
  }

  const handleEndTimeChange = (val) => {
    setValidationError('')
    if (timeCategory === 'available') {
      if (recurrenceType === 'weekly') {
        setWeeklyForm((prev) => ({ ...prev, end_time: val }))
      } else {
        setAvailabilityForm((prev) => ({ ...prev, end_time: val }))
      }
    } else {
      setBusyBlockForm((prev) => ({ ...prev, end_time: val }))
    }
  }

  const handleDateChange = (val) => {
    setValidationError('')
    if (timeCategory === 'available') {
      setAvailabilityForm((prev) => ({ ...prev, date: val }))
    } else {
      setBusyBlockForm((prev) => ({ ...prev, date: val }))
    }
  }

  // Live Summary Text Generation
  const generateSummaryText = () => {
    const isAvail = timeCategory === 'available'
    const label = isAvail ? 'Available window' : 'Busy commitment'
    if (recurrenceType === 'weekly') {
      const daysCount = activeWeekdays.length
      if (daysCount === 0) return `Choose weekdays for recurring ${label.toLowerCase()}.`
      const dayNames = activeWeekdays.map((d) => d.charAt(0).toUpperCase() + d.slice(1, 3)).join(', ')
      return `${label}: recurring every ${dayNames} from ${currentStartTime} to ${currentEndTime}.`
    }
    return `${label}: on ${currentDate || 'selected date'} from ${currentStartTime} to ${currentEndTime}.`
  }

  // Unified Submit Handler
  const handleUnifiedSubmit = async (e) => {
    e.preventDefault()
    setValidationError('')

    if (currentStartTime >= currentEndTime) {
      setValidationError('Start time must be before end time.')
      return
    }

    if (recurrenceType === 'weekly' && activeWeekdays.length === 0) {
      setValidationError('Select at least one active weekday.')
      return
    }

    // Submit via existing API handlers
    if (timeCategory === 'available') {
      if (recurrenceType === 'weekly') {
        setAvailabilityMode('weekly')
        await handleWeeklyAvailabilitySubmit(e)
      } else {
        setAvailabilityMode('single')
        await handleAvailabilitySubmit(e)
      }
    } else {
      if (recurrenceType === 'weekly') {
        setBusyTypeMode('weekly')
        await handleWeeklyBusyBlockSubmit(e)
      } else {
        setBusyTypeMode('single')
        await handleBusyBlockSubmit(e)
      }
    }

    setIsAddingTime(false)
  }

  const activeBusyBlocks = timeBlocks.filter((b) => b.type === 'busy')

  return (
    <div className="page-container availability-page">
      {error && <div className="error-banner" role="alert">{error}</div>}
      {validationError && <div className="error-banner" role="alert">{validationError}</div>}


      {/* Unified Action Header Bar */}
      <section className="unified-time-header">
        <div className="time-header-titles">
          <span className="eyebrow">TIME MANAGEMENT</span>
          <h2 style={{ margin: '4px 0 2px' }}>Working Hours & Busy Commitments</h2>
          <p className="heading-copy" style={{ margin: 0 }}>
            Configure when tasks should be scheduled and protect time for external meetings.
          </p>
        </div>

        <div className="time-header-actions">
          {horizonDays && horizonDays.length >= 7 && (
            <div className="horizon-status-pill" title="Active 7-day planning horizon">
              <span className="horizon-pill-icon"><CalendarIcon size={14} /></span>
              <span className="horizon-pill-text">
                Horizon: <strong>{horizonDays[0]?.date} – {horizonDays[6]?.date}</strong>
              </span>
            </div>
          )}
          <button
            type="button"
            className={`button ${isAddingTime ? 'button-quiet' : 'button-primary'} button-sm`}
            onClick={() => {
              setIsAddingTime(!isAddingTime)
              setValidationError('')
            }}
          >
            {isAddingTime ? 'Close Add Time' : '+ Add Time'}
          </button>
        </div>
      </section>

      {/* Unified Add Time Drawer / Form Card */}
      {isAddingTime && (
        <section className="panel unified-add-time-panel" aria-label="Add time window or busy block">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">UNIFIED TIME WORKFLOW</span>
              <h2>Add Time Window</h2>
            </div>
            <button
              type="button"
              className="icon-button"
              onClick={() => setIsAddingTime(false)}
              aria-label="Close form"
            >
              <CloseIcon size={16} />
            </button>
          </div>

          <form onSubmit={handleUnifiedSubmit} className="form-stack">
            {/* Step 1: Category Selector */}
            <div className="step-group">
              <span className="step-label">1. Choose purpose:</span>
              <div className="unified-type-selector">
                <button
                  type="button"
                  className={`type-select-btn ${timeCategory === 'available' ? 'selected available' : ''}`}
                  onClick={() => setTimeCategory('available')}
                >
                  <span className="type-icon"><CheckIcon size={16} /></span>
                  <div className="type-meta">
                    <strong>Available Working Window</strong>
                    <span>Time DayPlan may place scheduled tasks</span>
                  </div>
                </button>
                <button
                  type="button"
                  className={`type-select-btn ${timeCategory === 'busy' ? 'selected busy' : ''}`}
                  onClick={() => setTimeCategory('busy')}
                >
                  <span className="type-icon"><LockIcon size={16} /></span>
                  <div className="type-meta">
                    <strong>Busy Commitment</strong>
                    <span>Meetings or appointments (tasks will not be placed)</span>
                  </div>
                </button>
              </div>
            </div>

            {/* Step 2: Recurrence Selector */}
            <div className="step-group">
              <span className="step-label">2. Recurrence:</span>
              <div className="mode-toggle-group">
                <button
                  type="button"
                  className={`toggle-btn ${recurrenceType === 'weekly' ? 'active' : ''}`}
                  onClick={() => setRecurrenceType('weekly')}
                >
                  <><RepeatIcon size={13} /> Weekly Recurring</>
                </button>
                <button
                  type="button"
                  className={`toggle-btn ${recurrenceType === 'single' ? 'active' : ''}`}
                  onClick={() => setRecurrenceType('single')}
                >
                  Single Date
                </button>
              </div>
            </div>

            {/* Step 3: Date or Weekday Chips */}
            {recurrenceType === 'weekly' ? (
              <div className="step-group">
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                  <span className="step-label">Active Weekdays:</span>
                  <div className="weekday-presets-row" style={{ margin: 0 }}>
                    <button type="button" className="button button-quiet button-xs" onClick={() => handleWeekdayPreset('weekdays')}>
                      Weekdays (M-F)
                    </button>
                    <button type="button" className="button button-quiet button-xs" onClick={() => handleWeekdayPreset('weekend')}>
                      Weekend
                    </button>
                    <button type="button" className="button button-quiet button-xs" onClick={() => handleWeekdayPreset('all')}>
                      All 7 Days
                    </button>
                  </div>
                </div>
                <div className="weekday-chips-grid">
                  {weekdaysList.map((w) => {
                    const isSelected = activeWeekdays.includes(w.key)
                    return (
                      <button
                        key={w.key}
                        type="button"
                        className={`weekday-chip ${isSelected ? 'selected' : ''}`}
                        onClick={() => toggleActiveWeekday(w.key)}
                        aria-pressed={isSelected}
                      >
                        {w.label}
                      </button>
                    )
                  })}
                </div>
              </div>
            ) : (
              <div className="step-group">
                <label className="field-label">
                  Calendar Date
                  <input
                    type="date"
                    required
                    value={currentDate}
                    onChange={(e) => handleDateChange(e.target.value)}
                    disabled={Boolean(busy)}
                  />
                </label>
              </div>
            )}

            {/* Step 4: Time Range Inputs */}
            <div className="two-fields">
              <label className="field-label">
                Start Time
                <input
                  type="time"
                  required
                  value={currentStartTime}
                  onChange={(e) => handleStartTimeChange(e.target.value)}
                  disabled={Boolean(busy)}
                />
              </label>
              <label className="field-label">
                End Time
                <input
                  type="time"
                  required
                  value={currentEndTime}
                  onChange={(e) => handleEndTimeChange(e.target.value)}
                  disabled={Boolean(busy)}
                />
              </label>
            </div>

            {/* Live Summary Preview Pill */}
            <div className="unified-summary-pill">
              <span className="summary-icon">ℹ</span>
              <span className="summary-text">{generateSummaryText()}</span>
            </div>

            {/* Actions */}
            <div className="modal-actions" style={{ marginTop: '12px' }}>
              <button
                type="submit"
                className={`button ${timeCategory === 'available' ? 'button-primary' : 'button-secondary'}`}
                disabled={Boolean(busy)}
              >
                {busy ? 'Saving…' : timeCategory === 'available' ? 'Save Available Window' : 'Save Busy Block'}
              </button>
              <button
                type="button"
                className="button button-quiet"
                onClick={() => setIsAddingTime(false)}
                disabled={Boolean(busy)}
              >
                Cancel
              </button>
            </div>
          </form>
        </section>
      )}

      {/* Main Content Layout: Available Windows & Busy Commitments Side-by-Side */}
      <div className="availability-grid-columns">
        {/* Left Column: Configured Available Working Hours */}
        <div className="avail-col">
          <section className="panel working-availability-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">OPEN SLOTS</span>
                <h2>Available Windows ({availability.length})</h2>
              </div>
              <button
                type="button"
                className="button button-quiet button-xs"
                onClick={() => {
                  setTimeCategory('available')
                  setIsAddingTime(true)
                }}
              >
                + Add Window
              </button>
            </div>

            <p className="panel-desc">
              Hours DayPlan is permitted to place tasks. Tasks will never be scheduled outside these windows.
            </p>

            {availability.length === 0 ? (
              <div className="empty-state-card">
                <p>No availability windows configured yet.</p>
                <button
                  type="button"
                  className="button button-primary button-sm"
                  onClick={() => {
                    setTimeCategory('available')
                    setIsAddingTime(true)
                  }}
                  style={{ marginTop: '8px' }}
                >
                  + Set Working Hours
                </button>
              </div>
            ) : (
              <div className="windows-card-list">
                {availability.map((w) => (
                  <div key={`${w.date}-${w.start_time}-${w.end_time}`} className="window-pill-card">
                    <div className="window-info">
                      <span className="avail-dot"><span className="status-indicator-dot online" /></span>
                      <strong>{w.date}</strong>
                      <span className="time-range">{w.start_time} – {w.end_time}</span>
                    </div>
                    <button
                      type="button"
                      className="button button-danger-quiet button-xs"
                      onClick={() => handleAvailabilityDelete(w)}
                      disabled={Boolean(busy)}
                      title="Remove availability window"
                    >
                      Delete
                    </button>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* Right Column: Busy Commitments & Recurring Exceptions */}
        <div className="busy-col">
          <section className="panel busy-commitments-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">BLOCKED OUT</span>
                <h2>Busy Commitments ({activeBusyBlocks.length})</h2>
              </div>
              <div style={{ display: 'flex', gap: '6px' }}>
                {activeBusyBlocks.length > 0 && (
                  <button
                    type="button"
                    className="button button-danger-quiet button-xs"
                    onClick={handleClearAllBusyBlocks}
                    disabled={Boolean(busy)}
                    title="Remove all busy commitments across workspace"
                  >
                    Clear All
                  </button>
                )}
                <button
                  type="button"
                  className="button button-quiet button-xs"
                  onClick={() => {
                    setTimeCategory('busy')
                    setIsAddingTime(true)
                  }}
                >
                  + Add Busy
                </button>
              </div>
            </div>

            <p className="panel-desc">
              External meetings or commitments. For recurring series, choosing <strong>This Day</strong> creates a date exception for that single occurrence without deleting future weeks.
            </p>

            {activeBusyBlocks.length === 0 ? (
              <div className="empty-state-card">
                <p>No busy commitments registered.</p>
                <button
                  type="button"
                  className="button button-quiet button-sm"
                  onClick={() => {
                    setTimeCategory('busy')
                    setIsAddingTime(true)
                  }}
                  style={{ marginTop: '8px' }}
                >
                  + Block Time
                </button>
              </div>
            ) : (
              <div className="busy-blocks-list">
                {activeBusyBlocks.map((b, idx) => (
                  <div key={`busy-list-${b.date}-${b.start_time}-${b.end_time}-${idx}`} className="busy-row-card">
                    <div className="busy-info">
                      <span className="busy-dot"><BanIcon size={14} /></span>
                      <div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: '6px' }}>
                          <strong>{b.date}</strong>
                          <span className="time-range">{b.start_time} – {b.end_time}</span>
                        </div>
                        {b.recurring_rule_id ? (
                          <span className="rule-badge" title="Recurring weekly series">Recurring Rule #{b.recurring_rule_id}</span>
                        ) : (
                          <span className="single-event-badge">One-off Event</span>
                        )}
                      </div>
                    </div>
                    <div className="busy-actions">
                      <button
                        type="button"
                        className="button button-quiet button-xs"
                        onClick={() => handleBusyBlockDelete(b)}
                        disabled={Boolean(busy)}
                        title="Delete only this date's occurrence (keeps future weeks active)"
                      >
                        This Day
                      </button>
                      {b.recurring_rule_id && (
                        <button
                          type="button"
                          className="button button-danger-quiet button-xs"
                          onClick={() => handleRecurringBusyRuleDelete(b.recurring_rule_id)}
                          disabled={Boolean(busy)}
                          title="Delete entire recurring series rule"
                        >
                          Series
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>
      </div>

      {/* Secondary Balanced Row: Evening Protection & Planning Horizon Scope */}
      <div className="availability-secondary-grid">
        {/* End-of-Day Cutoff Setting Panel */}
        <section className="panel cutoff-setting-panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">EVENING PROTECTION</span>
              <h2>End-of-Day Cutoff</h2>
            </div>
            <div className="cutoff-current-badge">
              Active: <strong>{settings.end_of_day || '22:00'}</strong>
            </div>
          </div>
          <p className="panel-desc">
            Tasks will strictly not be scheduled past this time, protecting your evening rest regardless of configured availability.
          </p>

          <form onSubmit={handleEndOfDaySubmit} className="two-fields" style={{ alignItems: 'end' }}>
            <label className="field-label" style={{ flex: 1 }}>
              Cutoff Time
              <input
                type="time"
                required
                value={endOfDayDraft}
                onChange={(e) => setEndOfDayDraft(e.target.value)}
                disabled={Boolean(busy)}
              />
            </label>
            <button
              type="submit"
              className="button button-secondary"
              disabled={Boolean(busy) || endOfDayDraft === settings.end_of_day}
            >
              {busy === 'end-of-day' ? 'Saving…' : 'Save Cutoff'}
            </button>
          </form>
        </section>

        {/* Planning Horizon Scope Panel */}
        <section className="panel horizon-scope-panel">
          <div className="panel-heading">
            <div>
              <span className="eyebrow">PLANNING HORIZON</span>
              <h2>7-Day Scheduling Window</h2>
            </div>
            <span className="subtle-pill">Active Window</span>
          </div>
          <p className="panel-desc">
            All working availability, busy blocks, and recurring exceptions apply across your rolling seven-day scheduling horizon.
          </p>
          <div className="horizon-scope-card">
            <div className="horizon-scope-dates">
              <span className="horizon-calendar-icon"><CalendarIcon size={22} /></span>
              <div>
                <strong>
                  {horizonDays && horizonDays.length >= 7 ? `${horizonDays[0]?.date} — ${horizonDays[6]?.date}` : 'Next 7 Calendar Days'}
                </strong>
                <span className="subtext">Exactly 7 calendar dates continuously optimized</span>
              </div>
            </div>
            <div className="horizon-scope-metrics">
              <div className="scope-metric">
                <span className="metric-label">OPEN WINDOWS</span>
                <span className="metric-val">{availability.length}</span>
              </div>
              <div className="scope-metric">
                <span className="metric-label">BUSY BLOCKS</span>
                <span className="metric-val">{activeBusyBlocks.length}</span>
              </div>
            </div>
          </div>
        </section>
      </div>
    </div>
  )
}
