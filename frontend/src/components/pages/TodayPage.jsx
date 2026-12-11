import React from 'react'
import { CheckIcon, LockIcon, CoffeeIcon, PlusIcon, ZapIcon, ClockIcon, CalendarIcon } from '../Icons'
import { BriefingArtworkSVG } from '../editorial/ArtworkOrnaments'
import { VerticalClock } from '../editorial/VerticalClock'
import { formatMinutes } from '../../utils/helpers'
import { formatDeadlineSlack, getDeadlineStatusMeta, getTaskDeadlineDisplay } from '../../utils/deadlineWarnings'

function formatShortHeroDate(isoDate) {
  if (!isoDate) return 'TODAY'
  try {
    const [y, m, d] = isoDate.split('-').map(Number)
    const dt = new Date(y, m - 1, d)
    return dt.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }).toUpperCase()
  } catch {
    return isoDate
  }
}

export function TodayPage({
  todayIso,
  scheduleData,
  tasks = [],
  readinessData,
  biologicalState = null,
  settings = {},
  _currentUser = null,
  deadlineWarnings = [],
  onToggleTaskCompletion,
  onQuickEnergySet,
  onNavigate,
  busy,
  error,
}) {
  const scheduleItems = scheduleData?.schedule || []
  const todayTasks = scheduleItems.filter((item) => item.type === 'task')
  const completedTaskIds = new Set(tasks.filter((t) => t.completed).map((t) => t.id))

  // First scheduled incomplete task, falling back to first incomplete local task (then read-only Google task)
  const nextScheduledTaskItem = todayTasks.find((item) => !completedTaskIds.has(item.task_id))
  const nextTaskDetail = nextScheduledTaskItem
    ? tasks.find((t) => t.id === nextScheduledTaskItem.task_id)
    : (tasks.find((t) => !t.completed && !t.read_only && t.source !== 'google_tasks') || tasks.find((t) => !t.completed))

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

  const manualEnergy = biologicalState?.manual_energy ?? biologicalState?.current_energy ?? null
  const endOfDay = settings?.end_of_day || '22:00'
  const shortHeroDate = formatShortHeroDate(todayIso)

  const nextSource = nextTaskDetail
    ? (nextScheduledTaskItem || deadlineWarnings.find((w) => w.task_id === nextTaskDetail.id))
    : null
  const nextDeadlineDisplay = nextSource ? getTaskDeadlineDisplay(nextSource) : { statusMeta: null, slackText: null }

  return (
    <div className="page-container today-page today-editorial-page">
      {error && <div className="error-banner" role="alert">{error}</div>}

      {/* Editorial Hero Strip with Unique Briefing Ribbon Artwork */}
      <section className="today-hero-strip" aria-label="Today summary overview">
        <BriefingArtworkSVG />

        <div className="today-hero-grid">
          <div className="today-hero-main">
            <div className="today-hero-meta-row">
              <span className="editorial-eyebrow-success">DAILY OVERVIEW · WORKSPACE</span>
              {manualEnergy !== null && (
                <span className="editorial-status-badge">
                  <span className="badge-dot" aria-hidden="true" />
                  <span>Manual energy {manualEnergy}/5</span>
                </span>
              )}
              <span className="editorial-date-chip tabular-nums">{todayIso} (TODAY)</span>
            </div>

            <h1 className="poster-briefing-title">Today&apos;s Briefing</h1>

            {/* 4 Editorial KPI Cards */}
            <section className="kpi-grid today-kpi-grid" aria-label="Today summary statistics">
              <article className="kpi-card">
                <span className="kpi-label">SCHEDULED TASKS</span>
                <strong className="kpi-display-num tabular-nums">
                  {String(todayTasks.length).padStart(2, '0')}
                </strong>
                <span className="kpi-foot">{completedTaskIds.size} completed across workspace</span>
              </article>

              <article className="kpi-card">
                <span className="kpi-label">FOCUS TIME</span>
                <strong className="kpi-display-num tabular-nums">{durationText}</strong>
                <span className="kpi-foot">Planned focus for today</span>
              </article>

              <article className="kpi-card">
                <span className="kpi-label">DAILY READINESS</span>
                <strong className="kpi-display-num tabular-nums">
                  {readinessScore !== null ? (
                    <span className={readinessScore >= 70 ? 'tone-teal-text' : 'tone-amber-text'}>
                      {readinessScore}<small className="kpi-denom">/100</small>
                    </span>
                  ) : (
                    <span className="kpi-unlogged">No Check-in</span>
                  )}
                </strong>
                <span className="kpi-foot">{readinessLabel}</span>
              </article>

              <article className="kpi-card">
                <span className="kpi-label">REFLOW STATUS</span>
                <strong className="kpi-display-num tone-teal-text">Active</strong>
                <span className="kpi-foot tabular-nums">Cutoff {endOfDay}</span>
              </article>
            </section>
          </div>

          <div className="today-hero-clock-col">
            <span className="editorial-eyebrow-accent">LOCAL TIME · BRIEFING</span>
            <VerticalClock className="briefing-clock-vertical" />
            <span className="editorial-eyebrow-muted tabular-nums">
              {shortHeroDate} · {readinessLevel && readinessLevel !== 'unknown' ? `${readinessLevel.toUpperCase()} CAPACITY` : 'PLANNING HORIZON'}
            </span>
          </div>
        </div>
      </section>

      <div className="today-content-columns">
        {/* Left 8 Columns: Next Priority Task + Today's Timeline + Deadline Warnings */}
        <div className="today-main-col">
          {/* Next Priority Task Card */}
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
                  {nextScheduledTaskItem && (
                    <span className="focus-window-mono tabular-nums">
                      {nextScheduledTaskItem.start_time} — {nextScheduledTaskItem.end_time} ({nextScheduledTaskItem.duration}m)
                    </span>
                  )}
                </div>

                <div className="focus-task-meta">
                  <span className="meta-chip">
                    <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <circle cx="12" cy="12" r="10" />
                      <polyline points="12 6 12 12 16 14" />
                    </svg>
                    {nextTaskDetail.duration} min
                  </span>
                  <span className="meta-chip">Cognitive Load {nextTaskDetail.difficulty}/5</span>
                  <span className="meta-chip">Priority {nextTaskDetail.importance}/5</span>
                  {nextTaskDetail.deadline && (
                    <span className="meta-chip deadline-chip">Due {nextTaskDetail.deadline}</span>
                  )}
                  {nextDeadlineDisplay.statusMeta && (
                    <span className="meta-chip">
                      <span className={`deadline-status-tag tone-${nextDeadlineDisplay.statusMeta.tone}`}>
                        {nextDeadlineDisplay.statusMeta.label}
                      </span>
                      {nextDeadlineDisplay.slackText && (
                        <span className="deadline-slack-inline">{nextDeadlineDisplay.slackText}</span>
                      )}
                    </span>
                  )}
                </div>

                {(nextScheduledTaskItem?.explanation || nextTaskDetail.notes) && (
                  <details className="focus-rationale-details">
                    <summary>+ Inspect scheduling rationale &amp; notes</summary>
                    <div className="focus-rationale-body">
                      {nextScheduledTaskItem?.explanation && (
                        <p>{nextScheduledTaskItem.explanation}</p>
                      )}
                      {nextTaskDetail.notes && (
                        <p>{nextTaskDetail.notes}</p>
                      )}
                    </div>
                  </details>
                )}

                <div className="focus-task-footer">
                  {nextTaskDetail.read_only || nextTaskDetail.source === 'google_tasks' ? (
                    <span className="google-source-badge">Google Task · Read-only</span>
                  ) : (
                    <button
                      type="button"
                      className="button button-primary button-sm"
                      disabled={Boolean(busy)}
                      onClick={() => onToggleTaskCompletion(nextTaskDetail.id, true)}
                    >
                      <CheckIcon size={13} />
                      <span>Mark Complete</span>
                    </button>
                  )}
                  <button
                    type="button"
                    className="link-button editorial-inline-link"
                    onClick={() => onNavigate('tasks')}
                  >
                    + Add New Task
                  </button>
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

          {/* Today's Chronological Timeline */}
          <section className="panel timeline-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">CHRONOLOGICAL SCHEDULE</span>
                <h2>Today&apos;s Timeline</h2>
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
                <div className="empty-state-actions">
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
                    const isGoogleReadOnly = Boolean(item.read_only || item.source === 'google_tasks' || task?.read_only || task?.source === 'google_tasks')
                    const isEdiFallback = Boolean(isGoogleReadOnly && (item.placement_source === 'edi_fallback' || item.is_edi_fallback))
                    const isCompleted = task?.completed ?? false
                    const { statusMeta, slackText } = getTaskDeadlineDisplay(item)
                    return (
                      <div
                        key={`timeline-task-${item.task_id}-${index}`}
                        className={`timeline-entry timeline-task ${isCompleted ? 'completed' : ''} ${isGoogleReadOnly ? 'google-readonly-timeline-task' : ''}`}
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
                                disabled={Boolean(busy) || isGoogleReadOnly}
                                title={isGoogleReadOnly ? 'Imported from Google Tasks (read-only)' : undefined}
                                onChange={(e) => onToggleTaskCompletion(item.task_id, e.target.checked)}
                              />
                              <span className={`timeline-title ${isCompleted ? 'strike' : ''}`}>
                                {item.task}
                              </span>
                            </label>
                            <div style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
                              {isEdiFallback ? (
                                <span className="edi-fallback-badge" title="EDI-assigned fallback slot (not Google-assigned time)">EDI Fallback · Read-only</span>
                              ) : isGoogleReadOnly ? (
                                <span className="google-source-badge">Google Fixed · Read-only</span>
                              ) : null}
                              <span className="timeline-duration-badge tabular-nums">
                                {item.duration}m{isEdiFallback ? ' est.' : !isGoogleReadOnly && item.difficulty ? ` · LOAD ${item.difficulty}/5` : ''}
                              </span>
                            </div>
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
                            <details className="timeline-rationale-details">
                              <summary>Rationale</summary>
                              <p className="timeline-expl">{item.explanation}</p>
                            </details>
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
                            <LockIcon size={13} /> Busy Block ({item.duration} min)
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
                          <span className="timeline-break-label">
                            <CoffeeIcon size={13} /> Rest &amp; Recovery Break ({item.duration} min)
                          </span>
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

        {/* Right 4 Columns: Biological Dial + Quick Energy Toggle + Quick Actions + Profile */}
        <div className="today-side-col">
          <section className="panel compact-readiness-panel">
            <div className="panel-heading compact-heading-border">
              <div>
                <span className="eyebrow">BIOLOGICAL STATE</span>
                <h2>Daily Readiness</h2>
              </div>
              <span className="eyebrow-muted-right tabular-nums">{shortHeroDate}</span>
            </div>

            <div className="compact-readiness-content">
              <div className="horological-dial-wrap">
                <div className="horological-dial-pulse" aria-hidden="true" />
                <div className="score-circle-wrap">
                  <div className="score-circle">
                    <span className="score-num tabular-nums">{readinessScore !== null ? readinessScore : '—'}</span>
                    <span className="score-max tabular-nums">/100</span>
                  </div>
                </div>
              </div>

              <p className="readiness-summary-text">
                {readinessScore !== null
                  ? (readinessObj?.summary || `Readiness is ${readinessLabel.toLowerCase()} (${readinessScore}/100).`)
                  : "You haven't logged your morning readiness or sleep for today yet."}
              </p>

              {onQuickEnergySet && (
                <div className="briefing-quick-energy" role="group" aria-label="Quick energy rating">
                  {[2, 4, 5].map((level) => {
                    const isSelected = manualEnergy === level
                    return (
                      <button
                        key={level}
                        type="button"
                        className={`briefing-energy-btn ${isSelected ? 'selected' : ''}`}
                        aria-pressed={isSelected}
                        disabled={Boolean(busy)}
                        onClick={() => onQuickEnergySet(level)}
                      >
                        {level}/5
                      </button>
                    )
                  })}
                </div>
              )}

              <button
                type="button"
                className={`button ${readinessScore !== null ? 'button-quiet' : 'button-primary'} button-sm`}
                onClick={() => onNavigate('readiness')}
                style={{ marginTop: '10px', width: '100%' }}
              >
                {readinessScore !== null ? 'Adjust Check-In' : 'Complete Daily Check-In'}
              </button>
            </div>
          </section>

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
                </div>
              </button>
              <button
                type="button"
                className="quick-action-btn"
                onClick={() => onNavigate('availability')}
              >
                <span className="action-icon"><ClockIcon size={14} /></span>
                <div className="action-text">
                  <strong>Set Preferred Hours</strong>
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
                </div>
              </button>
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
