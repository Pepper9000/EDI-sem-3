import React, { useState, useRef, useEffect } from 'react'
import { ZapIcon, BanIcon, CoffeeIcon, CheckIcon, AlertIcon, PinIcon, TrashIcon, CloseIcon, RepeatIcon } from '../Icons'
import { ModalDialog } from '../ModalDialog'
import { getTaskDeadlineDisplay } from '../../utils/deadlineWarnings'
import {
  GRID_START_HOUR,
  GRID_END_HOUR,
  GRID_HOURS,
  PIXELS_PER_MINUTE,
  GRID_HEIGHT,
  timeToMinutes,
  minutesToTime,
  formatMinutes,
} from '../../utils/helpers'

export function CalendarPage({
  horizonDays = [],
  availability = [],
  timeBlocks = [],
  settings = {},
  tasks = [],
  deadlineWarnings = [],
  selectedTaskDetails,
  setSelectedTaskDetails,
  openTaskDetails,
  rescheduleForm,
  setRescheduleForm,
  handleExplicitReschedule,
  handleToggleTaskCompletion,
  handleOpenEdit,
  draggedTask,
  dragOverDate,
  handleDragStart,
  handleDragOver,
  handleDragLeave,
  handleDragEnd,
  handleDrop,
  isTrashOver,
  trashFeedback,
  handleTrashDragOver,
  handleTrashDragLeave,
  handleTrashDrop,
  unscheduledTasksList = [],
  onOpenBusyModal,
  handleSchedule,
  busy,
  error,
  _statusMessage,
  cutoffMinutes,
  cutoffTop,
}) {
  const scrollWrapperRef = useRef(null)

  // Drag Prospective Preview state
  const [dragPreview, setDragPreview] = useState(null)

  // Accessible Non-Drag "Move Task" state
  const [movingTask, setMovingTask] = useState(null)
  const [moveForm, setMoveForm] = useState({ date: '', start_time: '09:00' })
  const [moveError, setMoveError] = useState('')

  // Period / Horizon navigation
  const [viewOffset, setViewOffset] = useState(0)

  // Jump to Today column
  const handleScrollToToday = () => {
    setViewOffset(0)
    if (scrollWrapperRef.current) {
      const todayEl = scrollWrapperRef.current.querySelector('.calendar-day-header.is-today')
      if (todayEl) {
        todayEl.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'center' })
      }
    }
  }

  const isDraggingScrollRef = useRef(false)
  const dragScrollStartRef = useRef({ x: 0, y: 0, scrollLeft: 0, scrollTop: 0 })

  useEffect(() => {
    const onWindowMouseUp = () => {
      if (isDraggingScrollRef.current) {
        isDraggingScrollRef.current = false
        if (scrollWrapperRef.current) {
          scrollWrapperRef.current.classList.remove('is-drag-scrolling')
        }
      }
    }
    const onWindowMouseMove = (e) => {
      if (!isDraggingScrollRef.current) return
      const wrapper = scrollWrapperRef.current
      if (!wrapper) return
      const dx = e.pageX - dragScrollStartRef.current.x
      const dy = e.pageY - dragScrollStartRef.current.y
      if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
        wrapper.classList.add('is-drag-scrolling')
      }
      wrapper.scrollLeft = dragScrollStartRef.current.scrollLeft - dx
      wrapper.scrollTop = dragScrollStartRef.current.scrollTop - dy
    }

    window.addEventListener('mouseup', onWindowMouseUp)
    window.addEventListener('mousemove', onWindowMouseMove)
    return () => {
      window.removeEventListener('mouseup', onWindowMouseUp)
      window.removeEventListener('mousemove', onWindowMouseMove)
    }
  }, [])

  const handleScrollMouseDown = (e) => {
    if (e.button !== 0) return
    if (e.target.closest('[draggable="true"], .calendar-task-card, button, input, select, textarea, a, [role="button"]')) {
      return
    }
    const wrapper = scrollWrapperRef.current
    if (!wrapper) return
    isDraggingScrollRef.current = true
    dragScrollStartRef.current = {
      x: e.pageX,
      y: e.pageY,
      scrollLeft: wrapper.scrollLeft,
      scrollTop: wrapper.scrollTop,
    }
  }

  const handleScrollMouseUp = () => {
    if (isDraggingScrollRef.current) {
      isDraggingScrollRef.current = false
      if (scrollWrapperRef.current) {
        scrollWrapperRef.current.classList.remove('is-drag-scrolling')
      }
    }
  }

  // Handle Drag Over with live prospective destination calculation
  const onTrackDragOver = (e, targetDate) => {
    handleDragOver(e, targetDate)
    if (!draggedTask) return

    const rect = e.currentTarget.getBoundingClientRect()
    const offsetY = Math.max(0, e.clientY - rect.top)
    const minuteFrom7am = Math.min(GRID_HEIGHT, offsetY)
    const rawMinutes = GRID_START_HOUR * 60 + minuteFrom7am
    const snappedMinutes = Math.floor(rawMinutes / 15) * 15
    const duration = draggedTask.duration || 60
    const maxStart = GRID_END_HOUR * 60 - duration
    const startMinutes = Math.max(GRID_START_HOUR * 60, Math.min(snappedMinutes, maxStart))
    const endMinutes = startMinutes + duration
    const startTimeStr = minutesToTime(startMinutes)
    const endTimeStr = minutesToTime(endMinutes)

    // Conflict detection
    let conflict = ''
    if (cutoffMinutes && endMinutes > cutoffMinutes) {
      conflict = `Exceeds cutoff (${settings.end_of_day || '22:00'})`
    } else {
      const dayBusy = timeBlocks.filter((b) => b.date === targetDate && b.type === 'busy')
      const overlapsBusy = dayBusy.some((b) => {
        const bStart = timeToMinutes(b.start_time)
        const bEnd = timeToMinutes(b.end_time)
        return startMinutes < bEnd && endMinutes > bStart
      })
      if (overlapsBusy) {
        conflict = 'Conflicts with a busy block'
      }
    }

    setDragPreview({
      date: targetDate,
      startMinutes,
      duration,
      startTime: startTimeStr,
      endTime: endTimeStr,
      isValid: !conflict,
      conflict,
    })
  }

  const onTrackDragLeave = (e) => {
    handleDragLeave(e)
    setDragPreview(null)
  }

  const onTrackDrop = async (e, targetDate) => {
    setDragPreview(null)
    await handleDrop(e, targetDate)
  }

  // Accessible Move Task handlers
  const handleOpenMoveModal = (task, date) => {
    const taskDate = date || task.date || horizonDays[0]?.date || ''
    const taskTime = task.start_time || '09:00'
    setMovingTask(task)
    setMoveForm({
      date: taskDate,
      start_time: taskTime,
    })
    setMoveError('')
  }

  const handleCloseMoveModal = () => {
    setMovingTask(null)
    setMoveError('')
  }

  const handleConfirmMove = async (e) => {
    e.preventDefault()
    if (!movingTask) return

    const taskId = movingTask.task_id || movingTask.id
    const targetDate = moveForm.date
    const targetTime = moveForm.start_time
    const duration = movingTask.duration || 60
    const startMin = timeToMinutes(targetTime)
    const endMin = startMin + duration

    // Validate cutoff
    if (cutoffMinutes && endMin > cutoffMinutes) {
      setMoveError(`Cannot place task: ends at ${minutesToTime(endMin)}, which exceeds the ${settings.end_of_day} end-of-day cutoff.`)
      return
    }

    // Validate busy overlap
    const dayBusy = timeBlocks.filter((b) => b.date === targetDate && b.type === 'busy')
    const overlapsBusy = dayBusy.some((b) => {
      const bStart = timeToMinutes(b.start_time)
      const bEnd = timeToMinutes(b.end_time)
      return startMin < bEnd && endMin > bStart
    })
    if (overlapsBusy) {
      setMoveError(`Cannot place task: the slot ${targetTime}–${minutesToTime(endMin)} conflicts with a busy block.`)
      return
    }

    // Set form and pass explicit parameters so reschedule never reads stale React state
    setRescheduleForm({ date: targetDate, start_time: targetTime })
    handleCloseMoveModal()
    await handleExplicitReschedule(e, {
      taskId,
      date: targetDate,
      start_time: targetTime,
    })
  }

  // Compute displayed horizon taking viewOffset into account
  const displayedHorizon = React.useMemo(() => {
    if (!viewOffset || !horizonDays.length) return horizonDays

    const baseDateStr = horizonDays[0]?.date || '2026-10-18'
    const [year, month, day] = baseDateStr.split('-').map(Number)
    const base = new Date(year, month - 1, day + viewOffset * 7)

    return Array.from({ length: 7 }, (_, i) => {
      const current = new Date(base.getFullYear(), base.getMonth(), base.getDate() + i)
      const y = current.getFullYear()
      const m = String(current.getMonth() + 1).padStart(2, '0')
      const d = String(current.getDate()).padStart(2, '0')
      const dateStr = `${y}-${m}-${d}`
      const match = horizonDays.find((h) => h.date === dateStr)
      if (match) return match
      return {
        date: dateStr,
        day_name: current.toLocaleDateString('en-US', { weekday: 'long' }),
        short_date: current.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
        is_today: false,
        available_minutes: 0,
        scheduled_minutes: 0,
        unused_minutes: 0,
        unscheduled_count: 0,
        schedule: [],
      }
    })
  }, [horizonDays, viewOffset])

  return (
    <div className="page-container calendar-page">
      {error && <div className="error-banner" role="alert">{error}</div>}

      {/* Calendar Toolbar with Period Navigation & Single Auto-Align Button */}
      <section className="calendar-toolbar" aria-label="Calendar controls">
        <div className="toolbar-nav-group">
          <button
            type="button"
            className="button button-quiet button-sm"
            onClick={handleScrollToToday}
            title="Jump to Today's schedule"
          >
            Today
          </button>
          <div className="period-stepper">
            <button
              type="button"
              className="icon-button"
              onClick={() => setViewOffset((prev) => prev - 1)}
              title="Previous period"
              aria-label="Previous period"
            >
              ◀
            </button>
            <strong className="horizon-range">
              {displayedHorizon[0]?.short_date || displayedHorizon[0]?.date} – {displayedHorizon[6]?.short_date || displayedHorizon[6]?.date}
            </strong>
            <button
              type="button"
              className="icon-button"
              onClick={() => setViewOffset((prev) => prev + 1)}
              title="Next period"
              aria-label="Next period"
            >
              ▶
            </button>
          </div>
        </div>

        <div className="calendar-actions">


          {/* Unified Auto-Align Action with Clear Tooltip */}
          <button
            className="button button-quiet button-sm auto-align-btn"
            type="button"
            onClick={handleSchedule}
            disabled={Boolean(busy)}
            title="Auto-align: Re-optimizes unpinned tasks around your energy peaks and deadlines while keeping manual placements locked."
          >
            {busy === 'schedule' ? 'Rebuilding…' : <><ZapIcon size={14} /> Auto-align</>}
          </button>

          <button
            className="button button-secondary button-sm"
            type="button"
            onClick={onOpenBusyModal}
            disabled={Boolean(busy)}
            title="Block out external meeting or appointment"
          >
            + Mark Busy
          </button>
        </div>
      </section>

      <div className="calendar-layout">
        {/* Main Contained Time-Grid with Sticky Headers */}
        <div className="calendar-grid-container">
          <div className="calendar-scroll-wrapper" ref={scrollWrapperRef} onMouseDown={handleScrollMouseDown} onMouseUp={handleScrollMouseUp}>
            <div className="calendar-grid">
              {/* Sticky Top-Left Corner Cell */}
              <div className="calendar-corner-cell">
                <span className="corner-label">Time</span>
              </div>

              {/* 7 Sticky Day Column Headers */}
              {displayedHorizon.map((day) => (
                <div key={`header-${day.date}`} className={`calendar-day-header ${day.is_today ? 'is-today' : ''}`}>
                  <span className="cal-day-name">{day.is_today ? 'Today' : day.day_name.slice(0, 3)}</span>
                  <strong className="cal-day-date">{day.short_date || day.date}</strong>
                  <span className="cal-day-stat">
                    {formatMinutes(day.scheduled_minutes)} / {formatMinutes(day.available_minutes)}
                  </span>
                </div>
              ))}

              {/* Sticky Vertical Time Axis */}
              <div className="calendar-time-axis" style={{ height: `${GRID_HEIGHT}px` }}>
                {GRID_HOURS.map((hour) => (
                  <div key={hour} className="time-axis-label" style={{ top: `${(hour - GRID_START_HOUR) * 60 * PIXELS_PER_MINUTE}px` }}>
                    <span>{String(hour).padStart(2, '0')}:00</span>
                  </div>
                ))}
              </div>

              {/* 7 Day Tracks */}
              {displayedHorizon.map((day) => {
                const dayAvail = availability.filter((w) => w.date === day.date)
                const dayTasks = (day.schedule || []).filter((e) => e.type === 'task')
                const dayBreaks = (day.schedule || []).filter((e) => e.type === 'break')
                const isDragOver = dragOverDate === day.date
                const hasPreview = dragPreview && dragPreview.date === day.date

                return (
                  <div
                    key={`track-${day.date}`}
                    className={`calendar-day-track ${day.is_today ? 'track-today' : ''} ${isDragOver ? 'drag-over' : ''}`}
                    style={{ height: `${GRID_HEIGHT}px` }}
                    onDragOver={(e) => onTrackDragOver(e, day.date)}
                    onDragLeave={onTrackDragLeave}
                    onDrop={(e) => onTrackDrop(e, day.date)}
                  >
                    {/* Hour horizontal grid lines */}
                    {GRID_HOURS.map((hour) => (
                      <div
                        key={hour}
                        className="calendar-hour-line"
                        style={{ top: `${(hour - GRID_START_HOUR) * 60 * PIXELS_PER_MINUTE}px` }}
                      />
                    ))}

                    {/* Cutoff line */}
                    {cutoffTop >= 0 && cutoffTop <= GRID_HEIGHT ? (
                      <div className="calendar-cutoff-line" style={{ top: `${cutoffTop}px` }}>
                        <span className="cutoff-tag">Cutoff {settings.end_of_day}</span>
                      </div>
                    ) : null}

                    {/* Availability windows */}
                    {dayAvail.map((win, idx) => {
                      const sMin = timeToMinutes(win.start_time)
                      const eMin = Math.min(timeToMinutes(win.end_time), cutoffMinutes)
                      if (eMin <= sMin) return null
                      const top = (sMin - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE
                      const height = (eMin - sMin) * PIXELS_PER_MINUTE
                      return (
                        <div
                          key={`avail-${win.start_time}-${win.end_time}-${idx}`}
                          className="calendar-avail-block"
                          style={{ top: `${Math.max(0, top)}px`, height: `${Math.max(0, height)}px` }}
                          title={`Available window: ${win.start_time} - ${win.end_time}`}
                        >
                          <span className="avail-label">Available {win.start_time}–{win.end_time}</span>
                        </div>
                      )
                    })}

                    {/* Busy blocks */}
                    {(() => {
                      const dayBusy = timeBlocks.filter((b) => b.date === day.date && b.type === 'busy')
                      return dayBusy.map((b, idx) => {
                        const bStart = timeToMinutes(b.start_time)
                        const bEnd = timeToMinutes(b.end_time)
                        if (bEnd <= bStart) return null
                        const top = (bStart - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE
                        const height = (bEnd - bStart) * PIXELS_PER_MINUTE
                        return (
                          <div
                            key={`cal-busy-${b.date}-${b.start_time}-${b.end_time}-${idx}`}
                            className="calendar-busy-block"
                            style={{ top: `${Math.max(0, top)}px`, height: `${Math.max(0, height)}px` }}
                            title={`Busy Commitment: ${b.start_time}–${b.end_time}${b.recurring_rule_id ? ' (Recurring Rule)' : ''}`}
                          >
                            <span className="busy-label"><BanIcon size={12} /> Busy {b.start_time}–{b.end_time}</span>
                          </div>
                        )
                      })
                    })()}

                    {/* Breaks */}
                    {dayBreaks.map((b, idx) => {
                      const bStart = timeToMinutes(b.start_time)
                      const bDur = b.duration || 15
                      const top = (bStart - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE
                      const height = bDur * PIXELS_PER_MINUTE
                      return (
                        <div
                          key={`break-${b.start_time}-${idx}`}
                          className="calendar-break-block"
                          style={{ top: `${Math.max(0, top)}px`, height: `${Math.max(0, height)}px` }}
                          title={`Recovery break: ${b.start_time} - ${b.end_time}`}
                        >
                          <span><CoffeeIcon size={12} /> Break ({bDur}m)</span>
                        </div>
                      )
                    })}

                    {/* Live Prospective Drop Preview Indicator */}
                    {hasPreview && (
                      <div
                        className={`calendar-prospective-box ${dragPreview.isValid ? 'valid' : 'invalid'}`}
                        style={{
                          top: `${Math.max(0, (dragPreview.startMinutes - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE)}px`,
                          height: `${Math.max(30, dragPreview.duration * PIXELS_PER_MINUTE)}px`,
                        }}
                      >
                        <span className="prospective-label">
                          {dragPreview.isValid ? <><CheckIcon size={13} /> Place at {dragPreview.startTime}</> : <><AlertIcon size={13} /> {dragPreview.conflict}</>}
                        </span>
                      </div>
                    )}

                    {/* Scheduled Task blocks */}
                    {dayTasks.map((task) => {
                      const tStart = task.start_minute != null ? task.start_minute : timeToMinutes(task.start_time)
                      const tDur = task.duration
                      const top = (tStart - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE
                      const height = Math.max(34, tDur * PIXELS_PER_MINUTE)
                      const isCompact = tDur >= 45 && tDur <= 60
                      const isSelected = selectedTaskDetails?.task_id === task.task_id
                      const isManual = Boolean(task.is_manual)
                      const isSplit = Boolean(task.split_session || (task.session_count && task.session_count > 1))
                      const partLabel = isSplit ? `Part ${task.session_index || 1}/${task.session_count || task.total_sessions || 2}` : ''
                      const { statusMeta } = getTaskDeadlineDisplay(task)
                      const showCompactStatus = statusMeta && ['missed', 'at_risk', 'tight', 'unknown'].includes(task.deadline_status)

                      return (
                        <div
                          key={task.session_index != null ? `cal-task-${task.task_id}-${task.session_index}` : (task.task_id || task.task)}
                          className={`calendar-task-block ${isCompact ? 'compact' : ''} ${isCompact && showCompactStatus ? 'compact-warning' : ''} ${isSelected ? 'selected' : ''} ${isManual ? 'manual-placement' : 'auto-placement'}`}
                          style={{ top: `${Math.max(0, top)}px`, height: `${height}px` }}
                          title={`${task.task} (${task.duration}m${task.total_duration && task.total_duration !== task.duration ? ` of ${task.total_duration}m total` : ''}) - ${isManual ? 'Manually placed' : 'Automatically scheduled'}`}
                          draggable={!busy}
                          onDragStart={(e) => handleDragStart(e, task, day.date)}
                          onDragEnd={() => {
                            setDragPreview(null)
                            handleDragEnd()
                          }}
                          onClick={() => openTaskDetails(task, day.date)}
                          role="button"
                          tabIndex={0}
                          aria-label={`${task.task}, ${task.start_time} to ${task.end_time}, open details`}
                          onKeyDown={(e) => {
                            if (e.target !== e.currentTarget) return
                            if (e.key === 'Enter' || e.key === ' ') {
                              e.preventDefault()
                              openTaskDetails(task, day.date)
                            }
                          }}
                        >
                          <div className="task-block-header">
                            <span className="task-block-time">{task.start_time}–{task.end_time}</span>
                            <div className="task-block-badges">
                              {isManual ? (
                                <span className="placement-badge manual-badge" title="Locked manual placement"><PinIcon size={11} /> Manual</span>
                              ) : (
                                <span className="placement-badge auto-badge" title="Adaptive ML placement"><ZapIcon size={11} /> Auto</span>
                              )}
                              <span className="task-block-dur">{task.duration}m</span>
                            </div>
                          </div>

                          <strong className="task-block-name">
                            {task.task}
                            {task.series_id && <RepeatIcon size={12} className="recurrence-icon" aria-label="Recurring occurrence" />}
                          </strong>

                          {isSplit && (
                            <span className="task-part-badge">{partLabel} ({task.duration}m of {task.total_duration}m)</span>
                          )}

                          <div className="task-block-tags">
                            {task.difficulty ? <span>Diff {task.difficulty}/5</span> : null}
                            {task.deadline ? <span className="task-due-tag">Due {task.deadline}</span> : null}
                            {showCompactStatus ? (
                              <span className={`deadline-status-tag tone-${statusMeta.tone}`}>{statusMeta.label}</span>
                            ) : null}
                          </div>

                          {/* Quick Accessible Move Action Button */}
                          <button
                            type="button"
                            className="task-quick-move-btn"
                            title="Move this task (accessible non-drag action)"
                            onClick={(e) => {
                              e.stopPropagation()
                              handleOpenMoveModal(task, day.date)
                            }}
                          >
                            Move…
                          </button>
                        </div>
                      )
                    })}
                  </div>
                )
              })}
            </div>
          </div>
        </div>

        {/* Sidebar: Inspector, Trash Bin, and Unscheduled Tasks */}
        <aside className="calendar-sidebar">
          {/* Selected Task Details & Explicit Reschedule Form */}
          {selectedTaskDetails ? (
            <div className="panel task-details-panel" role="region" aria-label="Task details">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">TASK DETAILS</p>
                  <h2>{selectedTaskDetails.task || selectedTaskDetails.name}</h2>
                </div>
                <button
                  className="icon-button"
                  type="button"
                  aria-label="Close details"
                  onClick={() => setSelectedTaskDetails(null)}
                >
                  ×
                </button>
              </div>

              {(() => {
                const { statusMeta, slackText, remainingMinutes } = getTaskDeadlineDisplay(selectedTaskDetails)
                return (
                  <div className="details-grid">
                    <div>
                      <span>Duration</span>
                      <strong>
                        {formatMinutes(selectedTaskDetails.duration)}
                        {selectedTaskDetails.total_duration && selectedTaskDetails.total_duration !== selectedTaskDetails.duration
                          ? ` (${formatMinutes(selectedTaskDetails.total_duration)} total)`
                          : ''}
                      </strong>
                    </div>
                    <div><span>Placement</span><strong>{selectedTaskDetails.is_manual ? <><PinIcon size={13} /> Manual</> : <><ZapIcon size={13} /> Auto-placed</>}</strong></div>
                    <div><span>Difficulty</span><strong>{selectedTaskDetails.difficulty}/5</strong></div>
                    <div><span>Importance</span><strong>{selectedTaskDetails.importance}/5</strong></div>
                    <div><span>Scheduled Date</span><strong>{selectedTaskDetails.date || 'Unscheduled'}</strong></div>
                    <div><span>Scheduled Slot</span><strong>{selectedTaskDetails.start_time ? `${selectedTaskDetails.start_time}–${selectedTaskDetails.end_time}` : 'None'}</strong></div>
                    {selectedTaskDetails.deadline ? (
                      <div><span>Deadline</span><strong>{selectedTaskDetails.deadline}</strong></div>
                    ) : null}
                    {statusMeta ? (
                      <div>
                        <span>Deadline Status</span>
                        <strong className="details-deadline-value">
                          <span className={`deadline-status-tag tone-${statusMeta.tone}`}>{statusMeta.label}</span>
                          {slackText ? <span className="deadline-slack-inline">{slackText}</span> : null}
                        </strong>
                      </div>
                    ) : null}
                    {remainingMinutes != null ? (
                      <div>
                        <span>Unscheduled</span>
                        <strong>{formatMinutes(remainingMinutes)} remaining</strong>
                      </div>
                    ) : null}
                  </div>
                )
              })()}

              {selectedTaskDetails.explanation && (
                <div className="details-explanation">
                  <span className="explanation-heading">Why this time?</span>
                  <p className="explanation-text">{selectedTaskDetails.explanation}</p>
                </div>
              )}

              {/* Task Completion Action with Split Confirmation */}
              {(() => {
                const rawId = selectedTaskDetails.task_id != null ? selectedTaskDetails.task_id : selectedTaskDetails.id
                const rawTask = tasks.find((t) => t.id === rawId)
                return rawTask ? (
                  <div style={{ display: 'flex', gap: '8px', marginBottom: '14px', flexWrap: 'wrap' }}>
                    <button
                      className={rawTask.completed ? 'button button-quiet button-sm reopen-task-btn' : 'button button-primary button-sm complete-task-btn'}
                      type="button"
                      onClick={() => handleToggleTaskCompletion(rawId, !rawTask.completed, selectedTaskDetails)}
                      disabled={Boolean(busy)}
                    >
                      {rawTask.completed ? 'Reopen task' : selectedTaskDetails.session_count > 1 ? 'Complete Entire Task' : 'Mark Complete'}
                    </button>
                    <button
                      className="button button-quiet button-sm"
                      type="button"
                      onClick={() => handleOpenEdit(rawTask)}
                      disabled={Boolean(busy)}
                    >
                      Edit Details…
                    </button>
                  </div>
                ) : null
              })()}

              {/* Explicit Reschedule Form */}
              <form className="reschedule-form" onSubmit={handleExplicitReschedule}>
                <span className="reschedule-form-title">Move / Reschedule Slot</span>
                <label className="field-label">
                  Target Date
                  <select
                    value={rescheduleForm.date}
                    onChange={(e) => setRescheduleForm({ ...rescheduleForm, date: e.target.value })}
                    required
                  >
                    {displayedHorizon.map((d) => (
                      <option key={d.date} value={d.date}>
                        {d.is_today ? 'Today' : d.day_name} ({d.short_date || d.date})
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field-label">
                  Start Time (15-min snap)
                  <input
                    type="time"
                    step="900"
                    value={rescheduleForm.start_time}
                    onChange={(e) => setRescheduleForm({ ...rescheduleForm, start_time: e.target.value })}
                    required
                  />
                </label>
                <button
                  className="button button-secondary button-wide"
                  type="submit"
                  disabled={Boolean(busy)}
                >
                  {busy === 'reschedule' ? 'Updating slot…' : 'Move Task'}
                </button>
              </form>
            </div>
          ) : null}

          {/* Calendar Trash Bin Drop Target */}
          <section
            className={`calendar-trash-bin ${draggedTask ? 'is-dragging' : ''} ${isTrashOver ? 'is-hovered' : ''} ${trashFeedback ? `feedback-${trashFeedback}` : ''}`}
            onDragOver={handleTrashDragOver}
            onDragLeave={handleTrashDragLeave}
            onDrop={handleTrashDrop}
            aria-label="Calendar trash bin drop zone"
            role="region"
          >
            <div className="trash-bin-content">
              <span className="trash-bin-icon" aria-hidden="true">
                {trashFeedback === 'success' ? <CheckIcon size={18} /> : trashFeedback === 'error' ? <AlertIcon size={18} /> : <TrashIcon size={18} />}
              </span>
              <div className="trash-bin-text">
                <span className="trash-bin-label">Drop here to delete</span>
                <span className="trash-bin-sub">
                  {trashFeedback === 'success'
                    ? 'Task deleted successfully'
                    : trashFeedback === 'error'
                      ? 'Could not delete task'
                      : isTrashOver && draggedTask
                        ? `Release to delete “${draggedTask.task}”`
                        : draggedTask
                          ? `Drag here to remove “${draggedTask.task}”`
                          : 'Drag any task here to delete'}
                </span>
              </div>
            </div>
          </section>

          {/* Dedicated Unscheduled Tasks Panel */}
          <div className="panel unscheduled-panel">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">QUEUE</p>
                <h2>Unplaced tasks</h2>
              </div>
              <span className="subtle-pill">{unscheduledTasksList.length} unplaced</span>
            </div>
            <details className="editorial-disclosure">
              <summary>Placement guide</summary>
              <p className="unscheduled-sidebar-desc">
                Drag tasks into any available day column or click Move to pick a time.
              </p>
            </details>

            {deadlineWarnings.length > 0 ? (() => {
              const overdueCount = deadlineWarnings.filter((w) => w.is_overdue).length
              const atRiskCount = deadlineWarnings.length - overdueCount
              const summaryParts = []
              if (overdueCount > 0) summaryParts.push(`${overdueCount} overdue`)
              if (atRiskCount > 0) summaryParts.push(`${atRiskCount} at risk`)
              return (
                <div className="deadline-summary-strip" role="status">
                  <span className={`deadline-status-tag ${overdueCount > 0 ? 'tone-danger' : 'tone-amber'}`}>
                    Deadlines
                  </span>
                  <span>{summaryParts.join(' · ')}</span>
                </div>
              )
            })() : null}

            <div className="unscheduled-scroll-list">
              {unscheduledTasksList.length ? (
                unscheduledTasksList.map((item) => {
                  const isSelected = selectedTaskDetails?.task_id === item.task_id
                  const { statusMeta, slackText, remainingMinutes } = getTaskDeadlineDisplay(item)
                  const unschedDuration = remainingMinutes ?? item.duration
                  const isPartial = Boolean(item.total_duration && unschedDuration < item.total_duration)
                  return (
                    <article
                      key={item.task_id || item.task}
                      className={`unscheduled-card ${isSelected ? 'selected' : ''}`}
                      draggable={!busy}
                      onDragStart={(e) => handleDragStart(e, item, null)}
                      onDragEnd={() => {
                        setDragPreview(null)
                        handleDragEnd()
                      }}
                      onClick={() => openTaskDetails(item, null)}
                      role="button"
                      tabIndex={0}
                      aria-label={`${item.task}, unscheduled, open details`}
                      onKeyDown={(e) => {
                        if (e.target !== e.currentTarget) return
                        if (e.key === 'Enter' || e.key === ' ') {
                          e.preventDefault()
                          openTaskDetails(item, null)
                        }
                      }}
                    >
                      <div className="unscheduled-card-head">
                        <strong>{item.task}</strong>
                        <span className="duration-tag">
                          {isPartial ? `${formatMinutes(unschedDuration)} left` : formatMinutes(unschedDuration)}
                        </span>
                      </div>
                      <div className="unscheduled-card-meta">
                        <span>Diff {item.difficulty}/5</span>
                        <span>Imp {item.importance}/5</span>
                        {item.deadline ? <span className="deadline-tag">Due {item.deadline}</span> : null}
                        {statusMeta ? (
                          <span className={`deadline-status-tag tone-${statusMeta.tone}`}>{statusMeta.label}</span>
                        ) : null}
                        {slackText ? <span className="deadline-slack-inline">{slackText}</span> : null}
                      </div>
                      <p className="reason-text">{item.reason || 'No suitable slot found within horizon.'}</p>
                      <div style={{ display: 'flex', gap: '6px', marginTop: '6px' }}>
                        <button
                          className="button button-xs button-quiet"
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation()
                            handleOpenMoveModal(item, null)
                          }}
                        >
                          Move to…
                        </button>
                      </div>
                    </article>
                  )
                })
              ) : (
                <div className="empty-unscheduled-note">
                  <span className="fit-good"><CheckIcon size={13} /> All tasks scheduled</span>
                  <p>All queue tasks have confirmed slots within your 7-day horizon.</p>
                </div>
              )}
            </div>
          </div>
        </aside>
      </div>

      {/* Accessible Non-Drag "Move Task" Modal Dialog */}
      <ModalDialog
        isOpen={Boolean(movingTask)}
        onClose={handleCloseMoveModal}
        labelledBy="move-task-title"
        canClose={!busy}
      >
        {movingTask && (
          <>
            <div className="panel-heading">
              <div>
                <p className="eyebrow">NON-DRAG RESCHEDULE</p>
                <h2 id="move-task-title">Move “{movingTask.task || movingTask.name}”</h2>
              </div>
              <button
                type="button"
                className="icon-button"
                onClick={handleCloseMoveModal}
                aria-label="Close move dialog"
              >
                <CloseIcon size={16} />
              </button>
            </div>

            <p className="panel-desc">
              Choose a calendar date and start time. The slot will snap to a 15-minute interval and lock as a manual placement.
            </p>

            {moveError && <div className="error-banner" role="alert" style={{ marginBottom: '12px' }}>{moveError}</div>}

            <form onSubmit={handleConfirmMove} className="form-stack">
              <label className="field-label">
                Target Date
                <select
                  required
                  value={moveForm.date}
                  onChange={(e) => {
                    setMoveForm({ ...moveForm, date: e.target.value })
                    setMoveError('')
                  }}
                >
                  {displayedHorizon.map((d) => (
                    <option key={d.date} value={d.date}>
                      {d.is_today ? 'Today' : d.day_name} ({d.short_date || d.date})
                    </option>
                  ))}
                </select>
              </label>

              <div className="two-fields">
                <label className="field-label">
                  Start Time (15-min snap)
                  <input
                    type="time"
                    step="900"
                    required
                    value={moveForm.start_time}
                    onChange={(e) => {
                      setMoveForm({ ...moveForm, start_time: e.target.value })
                      setMoveError('')
                    }}
                  />
                </label>
                <label className="field-label">
                  Duration
                  <input
                    type="text"
                    disabled
                    value={`${movingTask.duration || 60} mins`}
                  />
                </label>
              </div>

              <div className="modal-actions">
                <button
                  type="submit"
                  className="button button-primary"
                  disabled={Boolean(busy)}
                >
                  {busy === 'reschedule' ? 'Updating placement…' : 'Confirm Move'}
                </button>
                <button
                  type="button"
                  className="button button-quiet"
                  onClick={handleCloseMoveModal}
                  disabled={Boolean(busy)}
                >
                  Cancel
                </button>
              </div>
            </form>
          </>
        )}
      </ModalDialog>
    </div>
  )
}
