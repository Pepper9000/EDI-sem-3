import React, { useMemo } from 'react'
import { formatMinutes } from '../../utils/helpers'
import { CalendarIcon, CheckIcon, ClockIcon, NotesIcon, RepeatIcon } from '../Icons'

function formatCompletionTime(isoString) {
  if (!isoString) return ''
  try {
    const timePart = isoString.includes('T') ? isoString.split('T')[1] : ''
    if (timePart) {
      const [hStr, mStr] = timePart.split(':')
      const h = Number(hStr)
      const m = mStr ? mStr.slice(0, 2) : '00'
      const ampm = h >= 12 ? 'PM' : 'AM'
      const displayH = h % 12 === 0 ? 12 : h % 12
      return `${displayH}:${m} ${ampm}`
    }
    return ''
  } catch {
    return ''
  }
}

function formatDateHeading(dateKey, todayIso) {
  if (!dateKey || dateKey === 'Unknown Date') return 'Unknown Date'
  if (todayIso && dateKey === todayIso) return 'Today'
  try {
    const [y, m, d] = dateKey.split('-').map(Number)
    if (!y || !m || !d) return dateKey
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    const monthName = months[m - 1] || ''
    return `${monthName} ${d}, ${y}`
  } catch {
    return dateKey
  }
}

export function HistoryPage({
  history = [],
  loading = false,
  error = null,
  onNavigate,
  todayIso = '',
}) {
  // Group history items by completion date (YYYY-MM-DD), newest dates first
  const { dateGroups, totalMinutes, totalTasks } = useMemo(() => {
    const groups = {}
    let mins = 0

    // Ensure sorted newest completions first (ISO strings sort chronologically)
    const sorted = [...history].sort((a, b) => {
      const timeA = a.completed_at || ''
      const timeB = b.completed_at || ''
      return timeB.localeCompare(timeA)
    })

    for (const task of sorted) {
      if (!task.completed) continue
      mins += Number(task.duration || 0)

      let dateKey = 'Unknown Date'
      if (task.completed_at && task.completed_at.length >= 10) {
        dateKey = task.completed_at.slice(0, 10)
      }

      if (!groups[dateKey]) {
        groups[dateKey] = {
          dateKey,
          heading: formatDateHeading(dateKey, todayIso),
          tasks: [],
        }
      }
      groups[dateKey].tasks.push(task)
    }

    return {
      dateGroups: Object.values(groups),
      totalMinutes: mins,
      totalTasks: sorted.length,
    }
  }, [history, todayIso])

  return (
    <div className="page-container history-page">
      {error && <div className="error-banner" role="alert">{error}</div>}

      {/* Header Overview Card */}
      <section className="panel history-header-panel">
        <div className="history-header-content">
          <div>
            <span className="eyebrow">30-DAY RETROSPECTIVE</span>
            <h2>Completed Tasks & Execution Log</h2>
            <p className="panel-desc">
              Record of all successfully completed tasks from the most recent 30 calendar days.
            </p>
          </div>

          <div className="history-summary-stats">
            <div className="history-stat-badge">
              <span className="stat-label">TASKS COMPLETED</span>
              <strong className="stat-val">{totalTasks}</strong>
            </div>
            <div className="history-stat-badge">
              <span className="stat-label">TIME INVESTED</span>
              <strong className="stat-val">{formatMinutes(totalMinutes)}</strong>
            </div>
          </div>
        </div>
      </section>

      {/* Main History Feed */}
      {loading ? (
        <div className="panel empty-state-card">
          <p>Loading completion history…</p>
        </div>
      ) : totalTasks === 0 ? (
        <section className="panel empty-state-card history-empty-state">
          <div className="empty-icon-wrap">
            <CheckIcon size={32} />
          </div>
          <h3>No tasks completed in the last 30 calendar days</h3>
          <p className="subtext">
            When you complete scheduled items in the active queue or calendar, their verified completion timestamps and notes will appear here.
          </p>
          {onNavigate && (
            <div style={{ marginTop: '16px', display: 'flex', gap: '10px' }}>
              <button
                type="button"
                className="button button-primary button-sm"
                onClick={() => onNavigate('today')}
              >
                Go to Today's Briefing
              </button>
              <button
                type="button"
                className="button button-quiet button-sm"
                onClick={() => onNavigate('tasks')}
              >
                View Active Tasks
              </button>
            </div>
          )}
        </section>
      ) : (
        <div className="history-timeline-feed">
          {dateGroups.map((group) => (
            <section key={group.dateKey} className="history-date-group">
              <div className="history-date-header">
                <CalendarIcon size={14} className="date-header-icon" />
                <h3 className="history-date-title">{group.heading}</h3>
                <span className="history-date-count">
                  {group.tasks.length} {group.tasks.length === 1 ? 'task' : 'tasks'}
                </span>
              </div>

              <div className="history-task-list">
                {group.tasks.map((task) => (
                  <div key={task.id} className="panel history-task-card">
                    <div className="history-task-main">
                      <div className="history-task-check">
                        <span className="completed-check-badge" title="Completed">
                          <CheckIcon size={13} />
                        </span>
                      </div>

                      <div className="history-task-details">
                        <div className="history-task-title-row">
                          <strong className="history-task-title">{task.name}</strong>
                          {task.series_id && (
                            <span className="recurrence-indicator" title="Recurring occurrence">
                              <RepeatIcon size={12} /> {task.occurrence_date}
                            </span>
                          )}
                          {task.completed_at && (
                            <span className="history-completion-time" title={task.completed_at}>
                              <ClockIcon size={12} />
                              {formatCompletionTime(task.completed_at)}
                            </span>
                          )}
                        </div>

                        <div className="task-meta-chips" style={{ marginTop: '6px' }}>
                          <span className="meta-chip duration-chip">
                            <ClockIcon size={12} />
                            <span>{formatMinutes(task.duration)}</span>
                          </span>
                          <span className="meta-chip imp-chip">
                            Imp {task.importance}/5
                          </span>
                          <span className="meta-chip diff-chip">
                            Diff {task.difficulty}/5
                          </span>
                          {task.deadline && (
                            <span className="meta-chip deadline-chip">
                              Due {task.deadline}
                            </span>
                          )}
                        </div>

                        {/* Unobtrusive Optional Notes Display */}
                        {task.notes && (
                          <div className="history-task-notes-box">
                            <NotesIcon size={13} className="notes-box-icon" />
                            <p className="history-task-notes-text">{task.notes}</p>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  )
}
