import React from 'react'

const WEEKDAYS = [
  ['Monday', 0],
  ['Tuesday', 1],
  ['Wednesday', 2],
  ['Thursday', 3],
  ['Friday', 4],
  ['Saturday', 5],
  ['Sunday', 6],
]

const DEFAULT_RULE = {
  frequency: 'daily',
  interval_value: 1,
  interval_unit: 'days',
  weekdays: [],
  end_condition: 'never',
  end_date: '',
  max_occurrences: '',
}

export function RecurrenceFields({ form, setForm, disabled = false, locked = false, minDate = '' }) {
  const rule = { ...DEFAULT_RULE, ...(form.recurrence || {}) }
  const updateRule = (changes) => setForm((current) => ({
    ...current,
    recurrence: { ...DEFAULT_RULE, ...(current.recurrence || {}), ...changes },
  }))

  return (
    <div className="recurrence-fields">
      <label className="field-label recurrence-toggle">
        <input
          type="checkbox"
          checked={Boolean(form.repeat_enabled)}
          onChange={(event) => setForm((current) => ({
            ...current,
            repeat_enabled: event.target.checked,
          }))}
          disabled={disabled || locked}
        />
        <span>Repeat task</span>
      </label>

      {form.repeat_enabled && (
        <div className="recurrence-options">
          <label className="field-label">
            Repeat
            <select
              value={rule.frequency}
              onChange={(event) => {
                const frequency = event.target.value
                updateRule({
                  frequency,
                  interval_value: frequency === 'custom'
                    ? (rule.frequency === 'custom' ? rule.interval_value : 2)
                    : 1,
                  interval_unit: frequency === 'weekly' ? 'weeks' : 'days',
                  weekdays: frequency === 'weekly' ? rule.weekdays : [],
                })
              }}
              disabled={disabled}
            >
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
              <option value="custom">Custom interval</option>
            </select>
          </label>

          {rule.frequency === 'custom' && (
            <div className="two-fields">
              <label className="field-label">
                Every
                <input
                  type="number"
                  min="1"
                  max="365"
                  value={rule.interval_value}
                  onChange={(event) => updateRule({ interval_value: Number(event.target.value) })}
                  disabled={disabled}
                />
              </label>
              <label className="field-label">
                Unit
                <select
                  value={rule.interval_unit}
                  onChange={(event) => updateRule({ interval_unit: event.target.value })}
                  disabled={disabled}
                >
                  <option value="days">Days</option>
                  <option value="weeks">Weeks</option>
                </select>
              </label>
            </div>
          )}

          {rule.frequency === 'weekly' && (
            <fieldset className="field-label recurrence-weekdays">
              <legend>On these days</legend>
              <div className="recurrence-weekday-list">
                {WEEKDAYS.map(([label, weekday]) => (
                  <label key={weekday} className="recurrence-weekday">
                    <input
                      type="checkbox"
                      checked={rule.weekdays.includes(weekday)}
                      onChange={(event) => {
                        const weekdays = event.target.checked
                          ? [...rule.weekdays, weekday].sort((a, b) => a - b)
                          : rule.weekdays.filter((value) => value !== weekday)
                        updateRule({ weekdays })
                      }}
                      disabled={disabled}
                    />
                    {label.slice(0, 3)}
                  </label>
                ))}
              </div>
            </fieldset>
          )}

          <label className="field-label">
            Ends
            <select
              value={rule.end_condition}
              onChange={(event) => updateRule({
                end_condition: event.target.value,
                end_date: '',
                max_occurrences: '',
              })}
              disabled={disabled}
            >
              <option value="never">Never</option>
              <option value="date">On a date</option>
              <option value="count">After a number of occurrences</option>
            </select>
          </label>

          {rule.end_condition === 'date' && (
            <label className="field-label">
              End date
              <input
                type="date"
                  min={minDate}
                required
                value={rule.end_date || ''}
                onChange={(event) => updateRule({ end_date: event.target.value || null })}
                disabled={disabled}
              />
            </label>
          )}

          {rule.end_condition === 'count' && (
            <label className="field-label">
              Maximum occurrences
              <input
                type="number"
                min="1"
                max="10000"
                required
                value={rule.max_occurrences}
                onChange={(event) => updateRule({ max_occurrences: Number(event.target.value) })}
                disabled={disabled}
              />
            </label>
          )}

          <p className="field-hint">
            The first occurrence starts today, or on the first selected weekday on or after today. Its deadline applies only to that occurrence; later occurrences are due on their scheduled date.
          </p>
        </div>
      )}
    </div>
  )
}
