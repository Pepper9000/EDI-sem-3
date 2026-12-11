import React, { useMemo, useState } from 'react'
import { formatMinutes } from '../../utils/helpers'
import {
  CalendarIcon,
  CheckIcon,
  ChevronDownIcon,
  ChevronUpIcon,
  ClockIcon,
  NotesIcon,
  RepeatIcon,
} from '../Icons'
import { RecurrenceFields } from '../RecurrenceFields'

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

export function TasksPage({
  tasks = [],
  taskForm,
  setTaskForm,
  handleTaskSubmit,
  handleToggleTaskCompletion,
  handleOpenEdit,
  handleTaskDelete,
  history = [],
  historyLoading = false,
  todayIso = '',
  onNavigate,
  activeSubTab,
  onSubTabChange,
  busy,
  error,
}) {
  const [localSubTab, setLocalSubTab] = useState('active')
  const currentTab = activeSubTab ?? localSubTab
  const setTab = (nextTab) => {
    if (onSubTabChange) {
      onSubTabChange(nextTab)
    } else {
      setLocalSubTab(nextTab)
    }
  }

  const [showCompleted, setShowCompleted] = useState(true)
  const [historyQuery, setHistoryQuery] = useState('')
  const [historyKindFilter, setHistoryKindFilter] = useState('all') // 'all' | 'recurring' | 'oneoff'

  const activeTasks = tasks.filter((t) => !t.completed)
  const completedTasks = tasks.filter((t) => t.completed)

  const { dateGroups, totalMinutes, totalTasks, filteredCount } = useMemo(() => {
    const groups = {}
    let mins = 0
    const normalizedQuery = historyQuery.trim().toLowerCase()

    const completedItems = [...history]
      .filter((task) => task.completed)
      .sort((a, b) => (b.completed_at || '').localeCompare(a.completed_at || ''))

    const filtered = completedItems.filter((task) => {
      if (historyKindFilter === 'recurring' && !task.series_id) return false
      if (historyKindFilter === 'oneoff' && task.series_id) return false
      if (normalizedQuery) {
        const nameMatch = (task.name || '').toLowerCase().includes(normalizedQuery)
        const notesMatch = (task.notes || '').toLowerCase().includes(normalizedQuery)
        if (!nameMatch && !notesMatch) return false
      }
      return true
    })

    for (const task of filtered) {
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
      totalTasks: completedItems.length,
      filteredCount: filtered.length,
    }
  }, [history, historyKindFilter, historyQuery, todayIso])

  const handleTabKeyDown = (event) => {
    if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
      event.preventDefault()
      setTab(currentTab === 'active' ? 'history' : 'active')
    }
  }

  return (
    <div className="page-container tasks-page">
      {error && <div className="error-banner" role="alert">{error}</div>}

      {/* Compact Editorial Section Switcher: Active Tasks | History */}
      <div className="tasks-subnav-bar">
        <div className="editorial-tab-switcher" role="tablist" aria-label="Tasks sections">
          <button
            type="button"
            role="tab"
            id="tab-active-tasks"
            aria-selected={currentTab === 'active'}
            aria-controls="panel-active-tasks"
            className={`editorial-tab-btn ${currentTab === 'active' ? 'active' : ''}`}
            onClick={() => setTab('active')}
            onKeyDown={handleTabKeyDown}
          >
            <span>Active Tasks</span>
            <span className="editorial-tab-count tabular-nums">{activeTasks.length}</span>
          </button>
          <button
            type="button"
            role="tab"
            id="tab-tasks-history"
            aria-selected={currentTab === 'history'}
            aria-controls="panel-tasks-history"
            className={`editorial-tab-btn ${currentTab === 'history' ? 'active' : ''}`}
            onClick={() => setTab('history')}
            onKeyDown={handleTabKeyDown}
          >
            <span>History</span>
            <span className="editorial-tab-count tabular-nums">{totalTasks}</span>
          </button>
        </div>
      </div>

      {currentTab === 'active' ? (
        <div
          id="panel-active-tasks"
          role="tabpanel"
          aria-labelledby="tab-active-tasks"
          className="tasks-layout-columns"
        >
          {/* Left Column: Create Task Form */}
          <div className="tasks-form-col">
            <section className="panel task-create-panel">
              <div className="panel-heading">
                <div>
                  <span className="eyebrow">NEW ITEM</span>
                  <h2>Add Task to Queue</h2>
                </div>
              </div>

              <form onSubmit={handleTaskSubmit} className="form-stack">
                <label className="field-label">
                  Task name
                  <input
                    type="text"
                    required
                    placeholder="e.g. Analyze user interview findings"
                    value={taskForm.name}
                    onChange={(e) => setTaskForm({ ...taskForm, name: e.target.value })}
                    disabled={Boolean(busy)}
                  />
                </label>

                <div className="two-fields">
                  <label className="field-label">
                    Duration (mins)
                    <input
                      type="number"
                      min="1"
                      step="1"
                      required
                      value={taskForm.duration}
                      onChange={(e) => setTaskForm({ ...taskForm, duration: Number(e.target.value) })}
                      disabled={Boolean(busy)}
                    />
                  </label>
                  <label className="field-label">
                    Deadline (optional)
                    <input
                      type="date"
                      min={todayIso}
                      value={taskForm.deadline}
                      onChange={(e) => setTaskForm({ ...taskForm, deadline: e.target.value })}
                      disabled={Boolean(busy)}
                    />
                  </label>
                </div>

                <div className="two-fields">
                  <label className="field-label">
                    Difficulty (Cognitive load)
                    <div className="slider-row">
                      <input
                        type="range"
                        min="1"
                        max="5"
                        step="1"
                        value={taskForm.difficulty}
                        onChange={(e) => setTaskForm({ ...taskForm, difficulty: Number(e.target.value) })}
                        disabled={Boolean(busy)}
                      />
                      <span className="slider-val">{taskForm.difficulty}/5</span>
                    </div>
                  </label>
                  <label className="field-label">
                    Importance (Priority)
                    <div className="slider-row">
                      <input
                        type="range"
                        min="1"
                        max="5"
                        step="1"
                        value={taskForm.importance}
                        onChange={(e) => setTaskForm({ ...taskForm, importance: Number(e.target.value) })}
                        disabled={Boolean(busy)}
                      />
                      <span className="slider-val">{taskForm.importance}/5</span>
                    </div>
                  </label>
                </div>

                <label className="field-label">
                  Task style
                  <select
                    value={taskForm.task_mode || 'active'}
                    onChange={(e) => setTaskForm({ ...taskForm, task_mode: e.target.value })}
                    disabled={Boolean(busy)}
                  >
                    <option value="active">Active — needs focused attention</option>
                    <option value="passive">Passive — can run alongside one light task</option>
                  </select>
                </label>

                <label className="field-label">
                  <div className="field-label-row">
                    <span>Notes (optional)</span>
                    <span className={`char-counter ${(taskForm.notes?.length || 0) >= 490 ? 'char-counter-warn' : ''}`}>
                      {taskForm.notes?.length || 0} / 500
                    </span>
                  </div>
                  <textarea
                    rows="3"
                    maxLength={500}
                    placeholder="Context, links, or instructions (max 500 characters)..."
                    value={taskForm.notes || ''}
                    onChange={(e) => setTaskForm({ ...taskForm, notes: e.target.value })}
                    disabled={Boolean(busy)}
                  />
                </label>

                <RecurrenceFields form={taskForm} setForm={setTaskForm} disabled={Boolean(busy)} minDate={todayIso} />

                <button
                  type="submit"
                  className="button button-primary button-wide"
                  disabled={Boolean(busy) || (taskForm.notes?.length || 0) > 500}
                  style={{ marginTop: '8px' }}
                >
                  {busy === 'task' ? 'Creating task…' : '+ Add Task'}
                </button>
              </form>
            </section>

            {/* Quick Stats Panel */}
            <section className="panel task-summary-panel">
              <span className="eyebrow">QUEUE STATS</span>
              <h3>Workload Summary</h3>
              <div className="task-summary-stats">
                <div className="summary-stat-item">
                  <span className="stat-label">Active Tasks</span>
                  <strong>{activeTasks.length}</strong>
                </div>
                <div className="summary-stat-item">
                  <span className="stat-label">Total Active Time</span>
                  <strong>
                    {formatMinutes(activeTasks.reduce((sum, t) => sum + (t.duration || 0), 0))}
                  </strong>
                </div>
                <div className="summary-stat-item">
                  <span className="stat-label">Completed</span>
                  <strong>{completedTasks.length}</strong>
                </div>
              </div>
            </section>
          </div>

          {/* Right Column: Tasks Queue & Archive */}
          <div className="tasks-list-col">
            <section className="panel task-queue-panel">
              <div className="panel-heading">
                <div>
                  <span className="eyebrow">ACTIVE QUEUE</span>
                  <h2>Tasks Awaiting Execution ({activeTasks.length})</h2>
                </div>
              </div>

              {activeTasks.length === 0 ? (
                <div className="empty-state-card">
                  <p>No active tasks in your queue.</p>
                </div>
              ) : (
                <div className="tasks-card-list">
                  {activeTasks.map((task) => {
                    const isGoogleTask = Boolean(task.read_only || task.source === 'google_tasks')
                    const hasFixedSlot = Boolean(task.time_precision === 'fixed_time' && task.scheduled_date && task.scheduled_start_time && task.scheduled_end_time)
                    return (
                    <div key={task.id} className={`task-row-card${isGoogleTask ? ' google-readonly-task-row' : ''}`}>
                      <div className="task-check-col">
                        <input
                          type="checkbox"
                          checked={false}
                          disabled={Boolean(busy) || isGoogleTask}
                          title={isGoogleTask ? 'Imported from Google Tasks (read-only)' : 'Mark as completed'}
                          aria-label={isGoogleTask ? `"${task.name}" imported from Google Tasks (read-only)` : `Mark "${task.name}" completed`}
                          onChange={(e) => handleToggleTaskCompletion(task.id, e.target.checked)}
                        />
                      </div>
                      <div className="task-info-col">
                        <div className="task-title-with-source">
                          <strong className="task-name-text">{task.name}</strong>
                          {isGoogleTask && (
                            <span className="google-source-badge">Google Task · Read-only</span>
                          )}
                        </div>
                        {task.series_id && (
                          <span className="recurrence-indicator" title="Recurring occurrence">
                            <RepeatIcon size={12} /> {task.occurrence_date}
                          </span>
                        )}
                        <div className="task-meta-chips">
                          {isGoogleTask ? (
                            hasFixedSlot ? (
                              <>
                                <span className="meta-chip duration-chip">
                                  <ClockIcon size={12} />
                                  <span>{formatMinutes(task.duration)}</span>
                                </span>
                                <span className="meta-chip">
                                  Scheduled: {task.scheduled_date} {task.scheduled_start_time}–{task.scheduled_end_time}
                                </span>
                              </>
                            ) : (
                              <span className="google-date-only-badge">
                                {task.time_precision === 'date_only'
                                  ? 'Date-only due · EDI schedules dynamically (no Google time-of-day)'
                                  : 'No Google time · EDI schedules dynamically'}
                              </span>
                            )
                          ) : (
                            <>
                              <span className="meta-chip duration-chip">
                                <ClockIcon size={12} />
                                <span>{formatMinutes(task.duration)}</span>
                              </span>
                              <span className="meta-chip diff-chip">
                                Diff {task.difficulty}/5
                              </span>
                              <span className="meta-chip imp-chip">
                                Imp {task.importance}/5
                              </span>
                            </>
                          )}
                          {task.deadline && (
                            <span className="meta-chip deadline-chip">
                              Due {task.deadline}
                            </span>
                          )}
                        </div>
                        {task.notes && (
                          <div className="task-notes-preview" title="Task notes">
                            <NotesIcon size={12} className="notes-icon" />
                            <span className="task-notes-preview-text">{task.notes}</span>
                          </div>
                        )}
                      </div>
                      <div className="task-actions-col">
                        {isGoogleTask ? (
                          <span className="subtext" style={{ fontSize: '0.78rem' }}>Read-only</span>
                        ) : (
                          <>
                            <button
                              type="button"
                              className="button button-quiet button-sm"
                              onClick={() => handleOpenEdit(task)}
                              disabled={Boolean(busy)}
                              title="Edit task attributes"
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className="button button-danger-quiet button-sm"
                              onClick={() => handleTaskDelete(task)}
                              disabled={Boolean(busy)}
                              title="Delete task permanently"
                            >
                              Delete
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  )})}
                </div>
              )}
            </section>

            {/* Completed Tasks Archive */}
            {completedTasks.length > 0 && (
              <section className="panel completed-archive-panel">
                <div className="panel-heading">
                  <div>
                    <span className="eyebrow">COMPLETED ARCHIVE</span>
                    <h2>Completed Tasks ({completedTasks.length})</h2>
                  </div>
                  <button
                    type="button"
                    className="button button-quiet button-sm"
                    onClick={() => setShowCompleted(!showCompleted)}
                    aria-expanded={showCompleted}
                    aria-label={showCompleted ? 'Collapse completed' : 'Expand completed'}
                  >
                    {showCompleted ? (
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        Hide <ChevronUpIcon size={12} />
                      </span>
                    ) : (
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
                        Show <ChevronDownIcon size={12} />
                      </span>
                    )}
                  </button>
                </div>

                {showCompleted && (
                  <div className="tasks-card-list completed-list">
                    {completedTasks.map((task) => {
                      const isGoogleTask = Boolean(task.read_only || task.source === 'google_tasks')
                      const hasFixedSlot = Boolean(task.time_precision === 'fixed_time')
                      return (
                      <div key={task.id} className={`task-row-card completed-task-row${isGoogleTask ? ' google-readonly-task-row' : ''}`}>
                        <div className="task-check-col">
                          <input
                            type="checkbox"
                            checked={true}
                            disabled={Boolean(busy) || isGoogleTask}
                            title={isGoogleTask ? 'Imported from Google Tasks (read-only)' : 'Reopen task'}
                            aria-label={isGoogleTask ? `"${task.name}" imported from Google Tasks (read-only)` : `Reopen "${task.name}"`}
                            onChange={() => handleToggleTaskCompletion(task.id, false)}
                          />
                        </div>
                        <div className="task-info-col">
                          <div className="task-title-with-source">
                            <span className="task-name-text strike">{task.name}</span>
                            {isGoogleTask && (
                              <span className="google-source-badge">Google Task · Read-only</span>
                            )}
                          </div>
                          {task.series_id && (
                            <span className="recurrence-indicator" title="Recurring occurrence">
                              <RepeatIcon size={12} /> {task.occurrence_date}
                            </span>
                          )}
                          <div className="task-meta-chips">
                            {(!isGoogleTask || hasFixedSlot) && (
                              <span className="meta-chip duration-chip">
                                <ClockIcon size={12} />
                                <span>{formatMinutes(task.duration)}</span>
                              </span>
                            )}
                            {task.completed_at && (
                              <span className="meta-chip completed-at-chip">
                                Finished: {new Date(task.completed_at).toLocaleDateString()}
                              </span>
                            )}
                          </div>
                          {task.notes && (
                            <div className="task-notes-preview strike-subtle" title="Task notes">
                              <NotesIcon size={12} className="notes-icon" />
                              <span className="task-notes-preview-text">{task.notes}</span>
                            </div>
                          )}
                        </div>
                        <div className="task-actions-col">
                          {isGoogleTask ? (
                            <span className="subtext" style={{ fontSize: '0.78rem' }}>Read-only</span>
                          ) : (
                            <>
                              <button
                                type="button"
                                className="button button-quiet button-sm reopen-btn"
                                onClick={() => handleToggleTaskCompletion(task.id, false)}
                                disabled={Boolean(busy)}
                              >
                                Reopen
                              </button>
                              <button
                                type="button"
                                className="button button-danger-quiet button-sm"
                                onClick={() => handleTaskDelete(task)}
                                disabled={Boolean(busy)}
                              >
                                Delete
                              </button>
                            </>
                          )}
                        </div>
                      </div>
                    )})}
                  </div>
                )}
              </section>
            )}
          </div>
        </div>
      ) : (
        <div
          id="panel-tasks-history"
          role="tabpanel"
          aria-labelledby="tab-tasks-history"
          className="history-page"
        >
          {/* Header Overview Card */}
          <section className="panel history-header-panel">
            <div className="history-header-content">
              <div>
                <span className="eyebrow">30-DAY RETROSPECTIVE</span>
                <h2>Completed Tasks &amp; Execution Log</h2>
              </div>

              <div className="history-summary-stats">
                <div className="history-stat-badge">
                  <span className="stat-label">TASKS COMPLETED</span>
                  <strong className="stat-val">{filteredCount}</strong>
                </div>
                <div className="history-stat-badge">
                  <span className="stat-label">TIME INVESTED</span>
                  <strong className="stat-val">{formatMinutes(totalMinutes)}</strong>
                </div>
              </div>
            </div>

            {totalTasks > 0 && (
              <div className="history-filter-bar">
                <label className="history-search-field">
                  <span className="sr-only">Filter completion history</span>
                  <input
                    type="search"
                    placeholder="Filter by task or notes…"
                    value={historyQuery}
                    onChange={(e) => setHistoryQuery(e.target.value)}
                  />
                </label>
                <div className="history-filter-chips" role="group" aria-label="Filter by task type">
                  {[
                    { id: 'all', label: 'All' },
                    { id: 'oneoff', label: 'One-off' },
                    { id: 'recurring', label: 'Recurring' },
                  ].map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className={`choice-chip ${historyKindFilter === item.id ? 'selected' : ''}`}
                      aria-pressed={historyKindFilter === item.id}
                      onClick={() => setHistoryKindFilter(item.id)}
                    >
                      {item.label}
                    </button>
                  ))}
                </div>
              </div>
            )}
          </section>

          {/* Main History Feed */}
          {historyLoading ? (
            <div className="panel empty-state-card">
              <p>Loading completion history…</p>
            </div>
          ) : totalTasks === 0 ? (
            <section className="panel empty-state-card history-empty-state">
              <div className="empty-icon-wrap">
                <CheckIcon size={32} />
              </div>
              <h3>No tasks completed in the last 30 calendar days</h3>
              <div className="history-empty-actions">
                {onNavigate && (
                  <button
                    type="button"
                    className="button button-primary button-sm"
                    onClick={() => onNavigate('today')}
                  >
                    Go to Today&apos;s Briefing
                  </button>
                )}
                <button
                  type="button"
                  className="button button-quiet button-sm"
                  onClick={() => setTab('active')}
                >
                  View Active Tasks
                </button>
              </div>
            </section>
          ) : filteredCount === 0 ? (
            <section className="panel empty-state-card">
              <p>No completed tasks match the current filter.</p>
              <button
                type="button"
                className="button button-quiet button-sm"
                onClick={() => {
                  setHistoryQuery('')
                  setHistoryKindFilter('all')
                }}
              >
                Reset Filter
              </button>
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
                    {group.tasks.map((task) => {
                      const isGoogleTask = Boolean(task.read_only || task.source === 'google_tasks')
                      const hasFixedSlot = Boolean(task.time_precision === 'fixed_time')
                      return (
                      <div key={task.id} className={`panel history-task-card${isGoogleTask ? ' google-readonly-task-row' : ''}`}>
                        <div className="history-task-main">
                          <div className="history-task-check">
                            <span className="completed-check-badge" title="Completed">
                              <CheckIcon size={13} />
                            </span>
                          </div>

                          <div className="history-task-details">
                            <div className="history-task-title-row">
                              <strong className="history-task-title">{task.name}</strong>
                              {isGoogleTask && (
                                <span className="google-source-badge">Google Task · Read-only</span>
                              )}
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
                              {(!isGoogleTask || hasFixedSlot) && (
                                <span className="meta-chip duration-chip">
                                  <ClockIcon size={12} />
                                  <span>{formatMinutes(task.duration)}</span>
                                </span>
                              )}
                              {!isGoogleTask && (
                                <>
                                  <span className="meta-chip imp-chip">
                                    Imp {task.importance}/5
                                  </span>
                                  <span className="meta-chip diff-chip">
                                    Diff {task.difficulty}/5
                                  </span>
                                </>
                              )}
                              {task.deadline && (
                                <span className="meta-chip deadline-chip">
                                  Due {task.deadline}
                                </span>
                              )}
                            </div>

                            {task.notes && (
                              <div className="history-task-notes-box">
                                <NotesIcon size={13} className="notes-box-icon" />
                                <p className="history-task-notes-text">{task.notes}</p>
                              </div>
                            )}
                          </div>
                        </div>
                      </div>
                    )})}
                  </div>
                </section>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
