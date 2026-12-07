import React, { useState } from 'react'
import { formatMinutes } from '../../utils/helpers'
import { ClockIcon, NotesIcon, ChevronUpIcon, ChevronDownIcon, RepeatIcon } from '../Icons'
import { RecurrenceFields } from '../RecurrenceFields'

export function TasksPage({
  tasks = [],
  taskForm,
  setTaskForm,
  handleTaskSubmit,
  handleToggleTaskCompletion,
  handleOpenEdit,
  handleTaskDelete,
  busy,
  error,
}) {
  const [showCompleted, setShowCompleted] = useState(true)

  const activeTasks = tasks.filter((t) => !t.completed)
  const completedTasks = tasks.filter((t) => t.completed)

  return (
    <div className="page-container tasks-page">
      {error && <div className="error-banner" role="alert">{error}</div>}

      <div className="tasks-layout-columns">
        {/* Left Column: Create Task Form */}
        <div className="tasks-form-col">
          <section className="panel task-create-panel">
            <div className="panel-heading">
              <div>
                <span className="eyebrow">NEW ITEM</span>
                <h2>Add Task to Queue</h2>
              </div>
            </div>
            <p className="panel-desc">
              Define a task and its cognitive demands. DayPlan will match it to your peak energy windows.
            </p>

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
                      value={taskForm.importance}
                      onChange={(e) => setTaskForm({ ...taskForm, importance: Number(e.target.value) })}
                      disabled={Boolean(busy)}
                    />
                    <span className="slider-val">{taskForm.importance}/5</span>
                  </div>
                </label>
              </div>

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

              <RecurrenceFields form={taskForm} setForm={setTaskForm} disabled={Boolean(busy)} />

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
          {/* Active Tasks Queue */}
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
                <span className="subtext">Use the form on the left to add tasks and schedule your workday.</span>
              </div>
            ) : (
              <div className="tasks-card-list">
                {activeTasks.map((task) => (
                  <div key={task.id} className="task-row-card">
                    <div className="task-check-col">
                      <input
                        type="checkbox"
                        checked={false}
                        disabled={Boolean(busy)}
                        title="Mark as completed"
                        aria-label={`Mark "${task.name}" completed`}
                        onChange={(e) => handleToggleTaskCompletion(task.id, e.target.checked)}
                      />
                    </div>
                    <div className="task-info-col">
                      <strong className="task-name-text">{task.name}</strong>
                      {task.series_id && (
                        <span className="recurrence-indicator" title="Recurring occurrence">
                          <RepeatIcon size={12} /> {task.occurrence_date}
                        </span>
                      )}
                      <div className="task-meta-chips">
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
                    </div>
                  </div>
                ))}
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
                  {completedTasks.map((task) => (
                    <div key={task.id} className="task-row-card completed-task-row">
                      <div className="task-check-col">
                        <input
                          type="checkbox"
                          checked={true}
                          disabled={Boolean(busy)}
                          title="Reopen task"
                          aria-label={`Reopen "${task.name}"`}
                          onChange={() => handleToggleTaskCompletion(task.id, false)}
                        />
                      </div>
                      <div className="task-info-col">
                        <span className="task-name-text strike">{task.name}</span>
                        {task.series_id && (
                          <span className="recurrence-indicator" title="Recurring occurrence">
                            <RepeatIcon size={12} /> {task.occurrence_date}
                          </span>
                        )}
                        <div className="task-meta-chips">
                          <span className="meta-chip duration-chip">
                            <ClockIcon size={12} />
                            <span>{formatMinutes(task.duration)}</span>
                          </span>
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
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>
          )}
        </div>
      </div>
    </div>
  )
}
