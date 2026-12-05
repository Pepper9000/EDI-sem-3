import React from 'react'
import { CheckIcon, LockIcon, CoffeeIcon, PlusIcon, ZapIcon, ClockIcon, CalendarIcon } from '../Icons'
import { formatMinutes } from '../../utils/helpers'
import { formatDeadlineSlack, getDeadlineStatusMeta, getTaskDeadlineDisplay } from '../../utils/deadlineWarnings'

export function TodayPage({
  todayIso,
  scheduleData,
  tasks,
  readinessData,
  deadlineWarnings = [],
  onToggleTaskCompletion,
  onNavigate,
  busy,
  error,
}) {
  const scheduleItems = scheduleData?.schedule || []
  const todayTasks = scheduleItems.filter((item) => item.type === 'task')
  const completedTaskIds = new Set(tasks.filter((t) => t.completed).map((t) => t.id))

  // Find next focus task: first scheduled incomplete task, or first unscheduled incomplete task
  const nextScheduledTaskItem = todayTasks.find((item) => !completedTaskIds.has(item.task_id))
  const nextTaskDetail = nextScheduledTaskItem
    ? tasks.find((t) => t.id === nextScheduledTaskItem.task_id)
    : tasks.find((t) => !t.completed)

  const totalScheduledMinutes = todayTasks.reduce((sum, item) => sum + (item.duration || 0), 0)
  const scheduledHours = Math.floor(totalScheduledMinutes / 60)
  const scheduledMins = totalScheduledMinutes % 60
  const durationText = scheduledHours > 0 ? `${scheduledHours}h ${scheduledMins}m` : `${scheduledMins}m`

  const readinessObj = readinessData?.readiness || null
  const readinessScore = readinessObj?.score ?? null
  const readinessLevel = readinessObj?.level
  const readinessLabel = readinessLevel && readinessLevel !== 'unknown'
    ? `${readinessLevel.charAt(0).toUpperCase()}${readinessLevel.slice(1)}${readinessData?.has_checkin ? '' : ' (energy only)'}`
    : (readinessScore !== null ? 'Logged' : 'Not recorded yet')

  return (
    <div className="page-container today-page">
      {error && <div className="error-banner" role="alert">{error}</div>}

      {/* Hero Welcome & Quick Stats */}
      <section className="kpi-grid today-kpi-grid" aria-label="Today summary statistics">
        <div className="kpi-card">
          <span className="kpi-label">SCHEDULED TASKS</span>
          <strong>{todayTasks.length} <small>tasks</small></strong>
          <span className="kpi-foot">{completedTaskIds.size} completed across workspace</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">FOCUS TIME</span>
          <strong>{durationText}</strong>
          <span className="kpi-foot">Planned focus for today</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">DAILY READINESS</span>
          <strong>
            {readinessScore !== null ? (
              <span style={{ color: readinessScore >= 70 ? 'var(--teal)' : 'var(--amber)' }}>
                {readinessScore}<small>/100</small>
              </span>
            ) : (
              <small style={{ fontSize: '16px', color: 'var(--muted)' }}>No Check-in</small>
            )}
          </strong>
          <span className="kpi-foot">{readinessLabel}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">DAYPLAN STATUS</span>
          <strong style={{ fontSize: '20px', color: 'var(--teal)' }}>Active</strong>
          <span className="kpi-foot">End-of-day cutoff active</span>
        </div>
      </section>

      <div className="today-content-columns">
        {/* Left Column: Next Focus Task + Today's Schedule Timeline */}
        <div className="today-main-col">
          {/* Next Focus Task Card */}
          <section className="panel focus-task-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">UP NEXT · IMMEDIATE FOCUS</span>
                <h2>Next Priority Task</h2>
              </div>
              <button
                type="button"
                className="button button-quiet button-sm"
                onClick={() => onNavigate('tasks')}
              >
                View all tasks 
              </button>
            </div>

            {nextTaskDetail ? (
              <div className="focus-task-card">
                <div className="focus-task-header">
                  <div className="focus-task-title-group">
                    <span className="focus-badge">Priority</span>
                    <h3 className="focus-task-title">{nextTaskDetail.name}</h3>
                  </div>
                  <button
                    type="button"
                    className="button button-primary button-sm"
                    disabled={Boolean(busy)}
                    onClick={() => onToggleTaskCompletion(nextTaskDetail.id, true)}
                  >
                    <><CheckIcon size={13} /> Mark Complete</>
                  </button>
                </div>

                <div className="focus-task-meta">
                  <span className="meta-chip">
                    <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>
                    {nextTaskDetail.duration} min
                  </span>
                  <span className="meta-chip">
                    Difficulty: {nextTaskDetail.difficulty}/5
                  </span>
                  <span className="meta-chip">
                    Importance: {nextTaskDetail.importance}/5
                  </span>
                  {nextScheduledTaskItem && (
                    <span className="meta-chip scheduled-time-chip">
                      Scheduled: {nextScheduledTaskItem.start_time} - {nextScheduledTaskItem.end_time}
                    </span>
                  )}
                  {nextTaskDetail.deadline && (
                    <span className="meta-chip deadline-chip">
                      Due: {nextTaskDetail.deadline}
                    </span>
                  )}
                  {(() => {
                    const nextSource = nextScheduledTaskItem || deadlineWarnings.find((w) => w.task_id === nextTaskDetail.id)
                    const { statusMeta, slackText } = getTaskDeadlineDisplay(nextSource)
                    if (!statusMeta) return null
                    return (
                      <span className="meta-chip">
                        <span className={`deadline-status-tag tone-${statusMeta.tone}`}>{statusMeta.label}</span>
                        {slackText ? <span className="deadline-slack-inline">{slackText}</span> : null}
                      </span>
                    )
                  })()}
                </div>
              </div>
            ) : (
              <div className="empty-state-card">
                <p>All scheduled tasks are completed, or no active tasks remain!</p>
                <button
                  type="button"
                  className="button button-primary button-sm"
                  onClick={() => onNavigate('tasks')}
                  style={{ marginTop: '8px' }}
                >
                  + Add New Task
                </button>
              </div>
            )}
          </section>

          {/* Today's Schedule Timeline */}
          <section className="panel timeline-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">CHRONOLOGICAL SCHEDULE</span>
                <h2>Today's Timeline</h2>
              </div>
              <button
                type="button"
                className="button button-quiet button-sm"
                onClick={() => onNavigate('calendar')}
              >
                Open 7-day grid 
              </button>
            </div>

            {scheduleItems.length === 0 ? (
              <div className="empty-state-card">
                <p>No schedule placements found for today ({todayIso}).</p>
                <p className="subtext">Make sure working availability is set and active tasks are added to your queue.</p>
                <div style={{ display: 'flex', gap: '8px', marginTop: '12px' }}>
                  <button
                    type="button"
                    className="button button-primary button-sm"
                    onClick={() => onNavigate('availability')}
                  >
                    Set Availability
                  </button>
                  <button
                    type="button"
                    className="button button-quiet button-sm"
                    onClick={() => onNavigate('tasks')}
                  >
                    Add Task
                  </button>
                </div>
              </div>
            ) : (
              <div className="timeline-items">
                {scheduleItems.map((item, index) => {
                  if (item.type === 'task') {
                    const task = tasks.find((t) => t.id === item.task_id)
                    const isCompleted = task?.completed ?? false
                    const { statusMeta, slackText } = getTaskDeadlineDisplay(item)
                    return (
                      <div
                        key={`timeline-task-${item.task_id}-${index}`}
                        className={`timeline-entry timeline-task ${isCompleted ? 'completed' : ''}`}
                      >
                        <div className="timeline-time-col">
                          <span className="timeline-start">{item.start_time}</span>
                          <span className="timeline-end">{item.end_time}</span>
                        </div>
                        <div className="timeline-marker" />
                        <div className="timeline-body">
                          <div className="timeline-row">
                            <label className="timeline-check-label">
                              <input
                                type="checkbox"
                                checked={isCompleted}
                                disabled={Boolean(busy)}
                                onChange={(e) => onToggleTaskCompletion(item.task_id, e.target.checked)}
                              />
                              <span className={`timeline-title ${isCompleted ? 'strike' : ''}`}>
                                {item.task}
                              </span>
                            </label>
                            <span className="timeline-duration-badge">{item.duration} min</span>
                          </div>
                          {(item.session_count > 1 || item.split_session) && (
                            <span className="split-badge">
                              Split session {item.session_index || 1} of {item.session_count || item.total_sessions}
                            </span>
                          )}
                          {(item.deadline || statusMeta) && (
                            <div className="timeline-deadline-meta">
                              {item.deadline ? <span>Due {item.deadline}</span> : null}
                              {statusMeta ? (
                                <span className={`deadline-status-tag tone-${statusMeta.tone}`}>{statusMeta.label}</span>
                              ) : null}
                              {slackText ? <span className="deadline-slack-inline">{slackText}</span> : null}
                            </div>
                          )}
                          {item.explanation && (
                            <p className="timeline-expl">{item.explanation}</p>
                          )}
                        </div>
                      </div>
                    )
                  }

                  if (item.type === 'busy') {
                    return (
                      <div key={`timeline-busy-${index}`} className="timeline-entry timeline-busy">
                        <div className="timeline-time-col">
                          <span className="timeline-start">{item.start_time}</span>
                          <span className="timeline-end">{item.end_time}</span>
                        </div>
                        <div className="timeline-marker busy-marker" />
                        <div className="timeline-body">
                          <span className="timeline-busy-label">
                            <><LockIcon size={13} /> Busy Block ({item.duration} min)</>
                          </span>
                        </div>
                      </div>
                    )
                  }

                  if (item.type === 'break') {
                    return (
                      <div key={`timeline-break-${index}`} className="timeline-entry timeline-break">
                        <div className="timeline-time-col">
                          <span className="timeline-start">{item.start_time}</span>
                          <span className="timeline-end">{item.end_time}</span>
                        </div>
                        <div className="timeline-marker break-marker" />
                        <div className="timeline-body">
                          <span className="timeline-break-label"><><CoffeeIcon size={13} /> Rest & Recovery Break ({item.duration} min)</></span>
                        </div>
                      </div>
                    )
                  }

                  return null
                })}
              </div>
            )}
          </section>

          {deadlineWarnings.length > 0 && (() => {
            const overdueCount = deadlineWarnings.filter((w) => w.is_overdue).length
            const atRiskCount = deadlineWarnings.length - overdueCount
            const counts = []
            if (overdueCount > 0) counts.push(`${overdueCount} overdue`)
            if (atRiskCount > 0) counts.push(`${atRiskCount} at risk`)
            return (
              <section className="panel deadline-attention-panel" aria-label="Deadline attention">
                <div className="panel-heading">
                  <div>
                    <span className="eyebrow">DEADLINE ATTENTION</span>
                    <h2>Deadlines Needing Capacity</h2>
                  </div>
                  <span className="subtle-pill">{counts.join(' · ')}</span>
                </div>
                <div className="deadline-warning-list">
                  {deadlineWarnings.map((w) => {
                    const statusMeta = getDeadlineStatusMeta(w.deadline_status)
                    const slackText = formatDeadlineSlack(w.deadline_slack_minutes, w.deadline_status)
                    return (
                      <div key={w.task_id ?? w.task} className={`deadline-warning-row ${w.is_overdue ? 'is-overdue' : 'is-at-risk'}`}>
                        <div className="deadline-warning-main">
                          <div className="deadline-warning-head">
                            <strong>{w.task}</strong>
                            {statusMeta ? (
                              <span className={`deadline-status-tag tone-${statusMeta.tone}`}>{statusMeta.label}</span>
                            ) : null}
                          </div>
                          <div className="deadline-warning-meta">
                            {w.deadline ? <span>Due {w.deadline}</span> : null}
                            {w.shortfall_minutes != null ? (
                              <span>
                                {formatMinutes(w.shortfall_minutes)} unscheduled
                                {w.required_minutes != null ? ` of ${formatMinutes(w.required_minutes)}` : ''}
                              </span>
                            ) : null}
                            {slackText ? <span className="deadline-slack-inline">{slackText}</span> : null}
                          </div>
                          {w.reason ? <p className="reason-text">{w.reason}</p> : null}
                        </div>
                        <button
                          type="button"
                          className="button button-quiet button-sm"
                          onClick={() => onNavigate('calendar')}
                        >
                          Adjust in Calendar
                        </button>
                      </div>
                    )
                  })}
                </div>
              </section>
            )
          })()}
        </div>

        {/* Right Column: Quick Actions & Readiness Summary */}
        <div className="today-side-col">
          {/* Compact Readiness Card */}
          <section className="panel compact-readiness-panel">
            <span className="eyebrow">BIOLOGICAL STATE</span>
            <h2>Daily Readiness</h2>
            {readinessScore !== null ? (
              <div className="compact-readiness-content">
                <div className="score-circle-wrap">
                  <div className="score-circle">
                    <span className="score-num">{readinessScore}</span>
                    <span className="score-max">/100</span>
                  </div>
                </div>
                <p className="readiness-summary-text">
                  {readinessObj?.summary || 'Readiness score computed from your reported sleep and morning energy ratings.'}
                </p>
                <button
                  type="button"
                  className="button button-quiet button-sm"
                  onClick={() => onNavigate('readiness')}
                  style={{ marginTop: '10px', width: '100%' }}
                >
                  Adjust Check-In 
                </button>
              </div>
            ) : (
              <div className="compact-readiness-content">
                <p className="readiness-unlogged">
                  You haven't logged your morning readiness or sleep for today yet.
                </p>
                <button
                  type="button"
                  className="button button-primary button-sm"
                  onClick={() => onNavigate('readiness')}
                  style={{ marginTop: '10px', width: '100%' }}
                >
                  Complete Daily Check-In
                </button>
              </div>
            )}
          </section>

          {/* Quick Actions Panel */}
          <section className="panel quick-actions-panel">
            <span className="eyebrow">SHORTCUTS</span>
            <h2>Quick Actions</h2>
            <div className="quick-actions-list">
              <button
                type="button"
                className="quick-action-btn"
                onClick={() => onNavigate('tasks')}
              >
                <span className="action-icon"><PlusIcon size={14} /></span>
                <div className="action-text">
                  <strong>Create Task</strong>
                  <span>Add a new task with duration & deadline</span>
                </div>
              </button>
              <button
                type="button"
                className="quick-action-btn"
                onClick={() => onNavigate('readiness')}
              >
                <span className="action-icon"><ZapIcon size={14} /></span>
                <div className="action-text">
                  <strong>Check In Readiness</strong>
                  <span>Log current energy and last night's sleep</span>
                </div>
              </button>
              <button
                type="button"
                className="quick-action-btn"
                onClick={() => onNavigate('availability')}
              >
                <span className="action-icon"><ClockIcon size={14} /></span>
                <div className="action-text">
                  <strong>Set Available Hours</strong>
                  <span>Configure weekly working windows</span>
                </div>
              </button>
              <button
                type="button"
                className="quick-action-btn"
                onClick={() => onNavigate('calendar')}
              >
                <span className="action-icon"><CalendarIcon size={14} /></span>
                <div className="action-text">
                  <strong>Explore 7-Day Plan</strong>
                  <span>View week grid & reschedule placements</span>
                </div>
              </button>
            </div>
          </section>

        </div>
      </div>
    </div>
  )
}
