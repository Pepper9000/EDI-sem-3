import React from 'react'
import { StarIcon } from '../Icons'
import { feedbackChoices } from '../../utils/helpers'

export function FeedbackPage({
  tasks = [],
  feedback = [],
  feedbackForm,
  setFeedbackForm,
  handleFeedbackSubmit,
  busy,
  error,
  _statusMessage,
}) {
  const selectedFeedbackTask = tasks.find((t) => String(t.id) === String(feedbackForm.taskId))

  return (
    <div className="page-container feedback-page">
      {error && <div className="error-banner" role="alert">{error}</div>}


      <div className="feedback-layout-columns">
        {/* Left Column: Feedback Submission Form */}
        <div className="feedback-form-col">
          <section className="panel feedback-entry-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">FEEDBACK LOOP</span>
                <h2>Task Outcome Check-In</h2>
              </div>
              <span className="subtle-pill">10-15 sec</span>
            </div>
            <p className="panel-desc">
              Log how a scheduled task went. The ML scheduler uses these signals to adapt task durations and ideal energy windows for future recommendations.
            </p>

            <form className="feedback-form" onSubmit={handleFeedbackSubmit}>
              <label className="field-label">
                Select Task
                <select
                  required
                  value={feedbackForm.taskId}
                  onChange={(e) => setFeedbackForm({ ...feedbackForm, taskId: e.target.value })}
                  disabled={Boolean(busy)}
                >
                  <option value="">Choose a task from your queue</option>
                  {tasks.map((task) => (
                    <option key={task.id} value={task.id}>
                      {task.name} ({task.duration}m){task.completed ? ' (Completed)' : ''}
                    </option>
                  ))}
                </select>
              </label>

              {[
                ['completion_status', 'How did it go?'],
                ['on_time', 'Completed on time? (optional)'],
                ['difficulty_feedback', 'How did the difficulty feel?'],
                ['timing_feedback', 'How was the timing fit?'],
                ['rating', 'Task satisfaction rating (optional)'],
                ['energy_impact', 'Energy impact (optional)'],
              ].map(([field, label]) => (
                <fieldset className="feedback-group" key={field}>
                  <legend>{label}</legend>
                  <div className="choice-row">
                    {feedbackChoices[field].map(([value, text]) => {
                      const isSelected = feedbackForm[field] === value
                      return (
                        <button
                          key={value}
                          type="button"
                          className={`choice-chip ${isSelected ? 'selected' : ''}`}
                          aria-pressed={isSelected}
                          disabled={Boolean(busy)}
                          onClick={() =>
                            setFeedbackForm({
                              ...feedbackForm,
                              [field]: isSelected ? '' : value,
                            })
                          }
                        >
                          {text}
                        </button>
                      )
                    })}
                  </div>
                </fieldset>
              ))}

              <label className="field-label">
                Actual duration (minutes) (optional)
                <input
                  type="number"
                  min="1"
                  max="720"
                  placeholder={selectedFeedbackTask ? `Planned: ${selectedFeedbackTask.duration}m` : 'Minutes actually spent'}
                  value={feedbackForm.actual_duration}
                  onChange={(e) => setFeedbackForm({ ...feedbackForm, actual_duration: e.target.value })}
                  disabled={Boolean(busy)}
                />
              </label>

              <div className="feedback-footer" style={{ marginTop: '16px' }}>
                <span className="feedback-count-note">
                  {feedback.length ? `${feedback.length} check-in(s) stored in your personal database` : 'Stored securely per account.'}
                </span>
                <button
                  type="submit"
                  className="button button-primary"
                  disabled={Boolean(busy) || !tasks.length}
                >
                  {busy === 'feedback' ? 'Saving check-in…' : 'Save Task Check-In'}
                </button>
              </div>
            </form>
          </section>
        </div>

        {/* Right Column: Feedback History List */}
        <div className="feedback-history-col">
          <section className="panel feedback-history-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">RECORDS</span>
                <h2>Logged Outcomes ({feedback.length})</h2>
              </div>
            </div>

            {feedback.length === 0 ? (
              <div className="empty-state-card">
                <p>No feedback outcomes recorded yet.</p>
                <span className="subtext">
                  Complete tasks and log your outcomes on the left to train your personalized scheduler.
                </span>
              </div>
            ) : (
              <div className="feedback-history-list">
                {[...feedback].reverse().map((entry, idx) => {
                  const ratingVal = entry.rating ? <><StarIcon size={12} filled={true} /> {entry.rating}/5</> : null
                  const durText = entry.actual_duration ? `${entry.actual_duration} min` : null

                  return (
                    <div
                      key={entry.id ?? `${entry.task_id ?? entry.task_name ?? 'feedback'}-${entry.created_at ?? feedback.length - 1 - idx}`}
                      className="feedback-entry-card"
                    >
                      <div className="entry-head">
                        <strong className="entry-task-name">{entry.task_name || `Task #${entry.task_id}`}</strong>
                        <span className={`status-tag status-${entry.completion_status || (entry.completed ? 'completed' : 'partial')}`}>
                          {entry.completion_status || (entry.completed ? 'Completed' : 'Partial')}
                        </span>
                      </div>
                      <div className="entry-chips">
                        {ratingVal && <span className="entry-chip rating-chip">{ratingVal}</span>}
                        {durText && <span className="entry-chip dur-chip">{durText}</span>}
                        {entry.on_time !== null && entry.on_time !== undefined && (
                          <span className="entry-chip ont-chip">
                            {entry.on_time ? 'On Time' : 'Delayed'}
                          </span>
                        )}
                        {entry.energy_impact && (
                          <span className="entry-chip energy-chip">
                            Impact: {entry.energy_impact}
                          </span>
                        )}
                      </div>
                      {entry.created_at && (
                        <span className="entry-date">
                          Recorded: {new Date(entry.created_at).toLocaleString()}
                        </span>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>
  )
}
