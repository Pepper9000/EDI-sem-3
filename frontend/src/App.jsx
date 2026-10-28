import { useEffect, useEffectEvent, useMemo, useState } from 'react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api, clearToken, getToken, setOnAuthError, setToken } from './services/api.js'
import { computeProductivityInsights, calculateReadiness } from './services/insights.js'

const defaultTaskForm = { name: '', difficulty: 3, duration: 60, importance: 3, deadline: '' }
const pageLoadedAt = new Date()
const pageDate = new Date(pageLoadedAt.getTime() - pageLoadedAt.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
const defaultAvailabilityForm = { date: pageDate, start_time: '09:00', end_time: '12:00' }
const defaultWeeklyForm = { start_time: '09:00', end_time: '12:00' }
const WEEKDAYS = [
  { key: 'Monday', short: 'Mon' },
  { key: 'Tuesday', short: 'Tue' },
  { key: 'Wednesday', short: 'Wed' },
  { key: 'Thursday', short: 'Thu' },
  { key: 'Friday', short: 'Fri' },
  { key: 'Saturday', short: 'Sat' },
  { key: 'Sunday', short: 'Sun' },
]

const getDefaultSleepInterval = (dateStr) => {
  try {
    const [y, m, d] = (dateStr || '').split('-').map(Number)
    if (!y || !m || !d) return { sleep_start: '', sleep_end: '' }
    const now = new Date()
    let wake = new Date(y, m - 1, d, 7, 0, 0)
    if (wake > now) {
      wake = new Date(now.getFullYear(), now.getMonth(), now.getDate(), now.getHours(), now.getMinutes(), 0)
    }
    const sleep = new Date(wake.getTime() - 8 * 3600 * 1000)
    const pad = (n) => String(n).padStart(2, '0')
    const toLocalIso = (dt) =>
      `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())}T${pad(dt.getHours())}:${pad(dt.getMinutes())}`
    return {
      sleep_start: toLocalIso(sleep),
      sleep_end: toLocalIso(wake),
    }
  } catch {
    return { sleep_start: '', sleep_end: '' }
  }
}
const energyForHour = (hour) => {
  if (hour >= 9 && hour < 12) return 5
  if (hour >= 12 && hour < 14) return 3
  if (hour >= 14 && hour < 17) return 4
  if (hour >= 17 && hour < 20) return 3
  if (hour >= 20 && hour < 22) return 2
  return 1
}
const formatMinutes = (minutes = 0) => {
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  if (hours && remainder) return `${hours}h ${remainder}m`
  if (hours) return `${hours}h`
  return `${remainder}m`
}
const hourLabel = (hour) => `${String(hour).padStart(2, '0')}:00`
const timeToMinutes = (str = '00:00') => {
  const [h, m] = str.split(':').map(Number)
  return h * 60 + m
}
const minutesToTime = (minutes = 0) => {
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`
}
const completionStatusFor = (task, records) => {
  const outcome = [...records].reverse().find((item) => item.task_id === task.task_id || (item.task_id == null && item.task_name === task.task))
  return outcome?.completion_status ?? (outcome ? outcome.completed ? 'completed' : 'not completed' : null)
}

const feedbackChoices = {
  completion_status: [['completed', 'Completed'], ['partial', 'Partially done'], ['skipped', 'Skipped']],
  on_time: [['yes', 'On time'], ['no', 'Ran late']],
  rating: [['5', '★ 5'], ['4', '★ 4'], ['3', '★ 3'], ['2', '★ 2'], ['1', '★ 1']],
  difficulty_feedback: [['too_easy', 'Too easy'], ['about_right', 'About right'], ['too_hard', 'Too hard']],
  timing_feedback: [['too_early', 'Too early'], ['good_time', 'Good time'], ['too_late', 'Too late']],
  energy_impact: [['energized', 'More energized'], ['same', 'About the same'], ['drained', 'Drained']],
}

function computeFallbackHorizon(baseDateStr) {
  const [year, month, day] = baseDateStr.split('-').map(Number)
  const base = new Date(year, month - 1, day)
  return Array.from({ length: 7 }, (_, i) => {
    const current = new Date(base.getFullYear(), base.getMonth(), base.getDate() + i)
    const y = current.getFullYear()
    const m = String(current.getMonth() + 1).padStart(2, '0')
    const d = String(current.getDate()).padStart(2, '0')
    const dateStr = `${y}-${m}-${d}`
    return {
      date: dateStr,
      day_name: current.toLocaleDateString('en-US', { weekday: 'long' }),
      short_date: current.toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
      is_today: i === 0,
      available_minutes: 0,
      scheduled_minutes: 0,
      unused_minutes: 0,
      unscheduled_count: 0,
      schedule: [],
    }
  })
}

const GRID_START_HOUR = 7
const GRID_END_HOUR = 23
const GRID_HOURS = Array.from({ length: GRID_END_HOUR - GRID_START_HOUR + 1 }, (_, i) => GRID_START_HOUR + i)
const PIXELS_PER_MINUTE = 1
const GRID_HEIGHT = (GRID_END_HOUR - GRID_START_HOUR) * 60 * PIXELS_PER_MINUTE

function App() {
  const [activeTab, setActiveTab] = useState('planner') // 'planner' | 'calendar'
  const [tasks, setTasks] = useState([])
  const [availability, setAvailability] = useState([])
  const [feedback, setFeedback] = useState([])
  const [scheduleData, setScheduleData] = useState(null)
  const [selectedDate, setSelectedDate] = useState(pageDate)
  const [biologicalState, setBiologicalState] = useState(null)
  const [settings, setSettings] = useState({ end_of_day: '22:00' })
  const [taskForm, setTaskForm] = useState(defaultTaskForm)
  const [availabilityForm, setAvailabilityForm] = useState(defaultAvailabilityForm)
  const [availabilityMode, setAvailabilityMode] = useState('single') // 'single' | 'weekly' | 'busy'
  const [busyTypeMode, setBusyTypeMode] = useState('single') // 'single' | 'weekly'
  const [timeBlocks, setTimeBlocks] = useState([])
  const [busyBlockForm, setBusyBlockForm] = useState({ date: pageDate, start_time: '12:00', end_time: '13:00' })
  const [isBusyModalOpen, setIsBusyModalOpen] = useState(false)
  const [selectedBusyWeekdays, setSelectedBusyWeekdays] = useState(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'])
  const [weeklyForm, setWeeklyForm] = useState(defaultWeeklyForm)
  const [selectedWeekdays, setSelectedWeekdays] = useState(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'])
  const [endOfDayDraft, setEndOfDayDraft] = useState('22:00')
  const [feedbackForm, setFeedbackForm] = useState({
    taskId: '',
    completion_status: '',
    difficulty_feedback: '',
    timing_feedback: '',
    energy_impact: '',
    on_time: '',
    rating: '',
    actual_duration: '',
  })
  const [insights, setInsights] = useState(null)
  const [readinessData, setReadinessData] = useState(null)
  const initialSleep = getDefaultSleepInterval(pageDate)
  const [readinessForm, setReadinessForm] = useState({
    date: pageDate,
    energy: 3,
    sleep_hours: '',
    sleep_quality: '',
    sleep_start: initialSleep.sleep_start,
    sleep_end: initialSleep.sleep_end,
  })
  const [selectedTaskDetails, setSelectedTaskDetails] = useState(null)
  const [editingTask, setEditingTask] = useState(null)
  const [editTaskForm, setEditTaskForm] = useState(defaultTaskForm)
  const [rescheduleForm, setRescheduleForm] = useState({ date: pageDate, start_time: '09:00' })
  const [draggedTask, setDraggedTask] = useState(null)
  const [dragOverDate, setDragOverDate] = useState(null)
  const [isTrashOver, setIsTrashOver] = useState(false)
  const [trashFeedback, setTrashFeedback] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [statusMessage, setStatusMessage] = useState('Loading seven-day plan…')

  const refreshDashboard = async () => {
    const [taskData, schedule, windows, blocks, energy, bio, feedbackData, settingData, insightsData, readinessRes] = await Promise.all([
      api.getTasks(), api.getSchedule(), api.getAvailability(), api.getTimeBlocks().catch(() => []), api.getEnergy(),
      api.getBiologicalState(), api.getFeedback(), api.getSettings(),
      api.getProductivityInsights().catch(() => null),
      api.getReadiness().catch(() => null),
    ])
    setTasks(taskData)
    setScheduleData(schedule)
    setAvailability(windows)
    setTimeBlocks(blocks || [])
    setBiologicalState({ ...bio, manual_energy: energy.energy })
    setFeedback(feedbackData)
    setSettings(settingData)
    setEndOfDayDraft(settingData.end_of_day)
    setInsights(insightsData)
    setReadinessData(readinessRes)
    if (readinessRes?.checkin) {
      setReadinessForm((prev) => ({
        ...prev,
        date: readinessRes.checkin.date ? String(readinessRes.checkin.date) : prev.date,
        energy: readinessRes.checkin.energy ?? prev.energy,
        sleep_start: readinessRes.checkin.sleep_start || prev.sleep_start,
        sleep_end: readinessRes.checkin.sleep_end || prev.sleep_end,
        sleep_hours: readinessRes.checkin.sleep_hours !== null && readinessRes.checkin.sleep_hours !== undefined ? String(readinessRes.checkin.sleep_hours) : '',
        sleep_quality: readinessRes.checkin.sleep_quality !== null && readinessRes.checkin.sleep_quality !== undefined ? String(readinessRes.checkin.sleep_quality) : '',
      }))
    }
  }

  const [currentUser, setCurrentUser] = useState(null)
  const [authLoading, setAuthLoading] = useState(true)
  const [authMode, setAuthMode] = useState('login')
  const [authError, setAuthError] = useState('')
  const [authSubmitting, setAuthSubmitting] = useState(false)
  const [authForm, setAuthForm] = useState({ username: '', password: '', email: '' })

  const loadDashboard = useEffectEvent(async () => {
    try {
      await refreshDashboard()
      setStatusMessage('Your seven-day plan is ready.')
    } catch (loadError) {
      setError(loadError.message)
      setStatusMessage('Could not load DayPlan data.')
    }
  })

  useEffect(() => {
    setOnAuthError(() => {
      setCurrentUser(null)
      setAuthLoading(false)
    })

    let isMounted = true
    const initAuth = async () => {
      const token = getToken()
      if (!token) {
        if (isMounted) setAuthLoading(false)
        return
      }
      try {
        const user = await api.getMe()
        if (isMounted) {
          setCurrentUser(user)
        }
      } catch {
        clearToken()
        if (isMounted) {
          setCurrentUser(null)
        }
      } finally {
        if (isMounted) {
          setAuthLoading(false)
        }
      }
    }

    initAuth()
    return () => {
      isMounted = false
    }
  }, [])

  useEffect(() => {
    if (currentUser) {
      const loadId = window.setTimeout(loadDashboard, 0)
      return () => window.clearTimeout(loadId)
    }
  }, [currentUser])

  const handleAuthSubmit = async (event) => {
    event.preventDefault()
    setAuthError('')
    setAuthSubmitting(true)
    try {
      let result
      if (authMode === 'login') {
        result = await api.login({
          username: authForm.username,
          password: authForm.password,
        })
      } else {
        if (authForm.password.length < 12) {
          throw new Error('Password must be at least 12 characters long.')
        }
        result = await api.register({
          username: authForm.username,
          password: authForm.password,
          email: authForm.email || undefined,
        })
      }
      setToken(result.access_token)
      setCurrentUser(result.user)
      setAuthForm({ username: '', password: '', email: '' })
      setStatusMessage(authMode === 'login' ? `Welcome back, ${result.user.username}!` : `Account created. Welcome, ${result.user.username}!`)
    } catch (err) {
      setAuthError(err.message || 'Authentication failed.')
    } finally {
      setAuthSubmitting(false)
    }
  }

  const handleLogout = () => {
    clearToken()
    setCurrentUser(null)
    setTasks([])
    setAvailability([])
    setTimeBlocks([])
    setFeedback([])
    setScheduleData(null)
    setBiologicalState(null)
    setInsights(null)
    setReadinessData(null)
    setSettings({ end_of_day: '22:00' })
    setAuthError('')
    setStatusMessage('Signed out successfully.')
  }

  const runAction = async (key, action) => {
    setBusy(key)
    setError('')
    try {
      await action()
    } catch (actionError) {
      setError(actionError.message)
      setStatusMessage('That action could not be completed.')
    } finally {
      setBusy('')
    }
  }

  const handleTaskSubmit = async (event) => {
    event.preventDefault()
    await runAction('task', async () => {
      const payload = { ...taskForm, duration: Number(taskForm.duration), deadline: taskForm.deadline || null }
      const result = await api.createTask(payload)
      setTaskForm(defaultTaskForm)
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }

  const handleOpenEdit = (task) => {
    setEditingTask(task)
    setEditTaskForm({
      name: task.name,
      difficulty: task.difficulty,
      duration: task.duration,
      importance: task.importance,
      deadline: task.deadline || '',
    })
    setError('')
  }

  const handleEditTaskSubmit = async (event) => {
    event.preventDefault()
    if (!editingTask) return
    const trimmedName = editTaskForm.name.trim()
    if (!trimmedName) {
      setError('Task name is required.')
      return
    }
    const dur = Number(editTaskForm.duration)
    if (!dur || dur <= 0) {
      setError('Duration must be greater than 0 minutes.')
      return
    }

    await runAction('edit-task', async () => {
      const payload = {
        name: trimmedName,
        difficulty: Number(editTaskForm.difficulty),
        duration: dur,
        importance: Number(editTaskForm.importance),
        deadline: editTaskForm.deadline || null,
      }
      const result = await api.updateTask(editingTask.id, payload)
      await refreshDashboard()
      if (selectedTaskDetails && (selectedTaskDetails.task_id === editingTask.id || selectedTaskDetails.id === editingTask.id)) {
        setSelectedTaskDetails((prev) => ({
          ...prev,
          task: result.task?.name || payload.name,
          name: result.task?.name || payload.name,
          duration: payload.duration,
          difficulty: payload.difficulty,
          importance: payload.importance,
          deadline: payload.deadline,
        }))
      }
      setEditingTask(null)
      setStatusMessage(result.message || `Task "${payload.name}" updated successfully.`)
    })
  }

  const handleToggleTaskCompletion = async (taskId, completed, sessionInfo = null) => {
    if (completed && sessionInfo?.session_count > 1) {
      const taskName = sessionInfo.original_task_name || sessionInfo.task || 'This task'
      const totalDur = sessionInfo.total_duration || sessionInfo.duration
      const ok = window.confirm(
        `"${taskName}" is split into ${sessionInfo.session_count} scheduled sessions (${formatMinutes(totalDur)} total).\n\nMarking this task complete will finish all sessions and remove them from your active schedule. Continue?`
      )
      if (!ok) return
    }
    const actionKey = `task-completion-${taskId}`
    await runAction(actionKey, async () => {
      const result = await api.setTaskCompletion(taskId, completed)
      await refreshDashboard()
      if (selectedTaskDetails && (selectedTaskDetails.task_id === taskId || selectedTaskDetails.id === taskId)) {
        setSelectedTaskDetails((prev) => ({
          ...prev,
          completed: result.task?.completed ?? completed,
        }))
      }
      setStatusMessage(result.message || (completed ? 'Task completed.' : 'Task reopened.'))
    })
  }

  const handleTaskDelete = async (task) => {
    if (!window.confirm(`Remove “${task.name}” from your task list?`)) return
    await runAction(`delete-task-${task.id}`, async () => {
      const result = await api.deleteTask(task.id)
      if (selectedTaskDetails?.task_id === task.id) {
        setSelectedTaskDetails(null)
      }
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }

  const handleAvailabilitySubmit = async (event) => {
    event.preventDefault()
    if (availabilityForm.start_time >= availabilityForm.end_time) {
      setError('End time must be later than start time.')
      return
    }
    await runAction('availability', async () => {
      const result = await api.addAvailability(availabilityForm)
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }

  const handleAvailabilityDelete = async (window) => {
    await runAction(`delete-window-${window.date}-${window.start_time}`, async () => {
      const result = await api.deleteAvailability(window)
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }

  const handleBusyBlockSubmit = async (event) => {
    event.preventDefault()
    if (busyBlockForm.start_time >= busyBlockForm.end_time) {
      setError('End time must be after start time.')
      return
    }

    const now = new Date()
    const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
    const currentTimeStr = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`

    if (busyBlockForm.date < todayStr || (busyBlockForm.date === todayStr && busyBlockForm.start_time < currentTimeStr)) {
      setError('Cannot add a busy block for a time that has already passed.')
      return
    }

    await runAction('busy-block', async () => {
      const payload = {
        date: busyBlockForm.date,
        start_time: busyBlockForm.start_time,
        end_time: busyBlockForm.end_time,
        type: 'busy',
      }
      const result = await api.addTimeBlock(payload)
      setStatusMessage(result.message || 'Busy block added successfully.')
      await refreshDashboard()
      setIsBusyModalOpen(false)
      setBusyBlockForm({ date: busyBlockForm.date, start_time: '12:00', end_time: '13:00' })
    })
  }

  const handleWeeklyBusyBlockSubmit = async (event) => {
    event.preventDefault()
    if (busyBlockForm.start_time >= busyBlockForm.end_time) {
      setError('End time must be after start time.')
      return
    }
    if (selectedBusyWeekdays.length === 0) {
      setError('Select at least one weekday.')
      return
    }
    await runAction('weekly-busy-block', async () => {
      const result = await api.addWeeklyTimeBlocks({
        weekdays: selectedBusyWeekdays,
        start_time: busyBlockForm.start_time,
        end_time: busyBlockForm.end_time,
      })
      setStatusMessage(result.message || 'Weekly recurring busy block created.')
      await refreshDashboard()
      setIsBusyModalOpen(false)
    })
  }

  const handleBusyBlockDelete = async (block) => {
    const isRec = Boolean(block.is_recurring)
    if (isRec) {
      const ok = window.confirm(
        `Remove this busy block occurrence on ${block.date} (${block.start_time}–${block.end_time})? Remaining recurring days will stay scheduled.`
      )
      if (!ok) return
    }
    await runAction('delete-busy-block', async () => {
      const result = await api.deleteTimeBlock(block)
      setStatusMessage(result.message || 'Busy block removed.')
      await refreshDashboard()
    })
  }

  const handleRecurringBusyRuleDelete = async (ruleId) => {
    if (!ruleId) return
    const ok = window.confirm('Remove this recurring busy series across all weekdays?')
    if (!ok) return
    await runAction('delete-busy-block', async () => {
      const result = await api.deleteWeeklyTimeBlock(ruleId)
      setStatusMessage(result.message || 'Recurring busy rule removed.')
      await refreshDashboard()
    })
  }

  const handleClearAllBusyBlocks = async () => {
    const ok = window.confirm(
      'Clear all busy blocks? This will remove all single and recurring busy commitments across the planning horizon.'
    )
    if (!ok) return
    await runAction('clear-busy-blocks', async () => {
      const result = await api.clearTimeBlocks()
      setStatusMessage(result.message || 'All busy blocks cleared.')
      await refreshDashboard()
    })
  }

  const handleWeeklyAvailabilitySubmit = async (event) => {
    event.preventDefault()
    if (weeklyForm.start_time >= weeklyForm.end_time) {
      setError('End time must be later than start time.')
      return
    }
    if (selectedWeekdays.length === 0) {
      setError('Select at least one weekday.')
      return
    }
    await runAction('weekly-availability', async () => {
      const result = await api.addWeeklyAvailability({
        weekdays: selectedWeekdays,
        start_time: weeklyForm.start_time,
        end_time: weeklyForm.end_time,
      })
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }

  const toggleWeekday = (dayName) => {
    setSelectedWeekdays((prev) =>
      prev.includes(dayName) ? prev.filter((d) => d !== dayName) : [...prev, dayName]
    )
  }

  const handleSchedule = async () => {
    await runAction('schedule', async () => {
      const result = await api.getSchedule()
      setScheduleData(result)
      setStatusMessage(result.message)
    })
  }

  const handleEnergySet = async (level) => {
    await runAction('energy', async () => {
      const result = await api.setEnergy(level)
      setReadinessForm((prev) => ({ ...prev, energy: level }))
      await refreshDashboard()
      setStatusMessage(`Manual energy set to ${result.energy}/5.`)
    })
  }

  const handleReadinessSubmit = async (event) => {
    event.preventDefault()
    let sleepHoursVal = null
    let targetDate = readinessForm.date || pageDate

    if (readinessForm.sleep_start && readinessForm.sleep_end) {
      const start = new Date(readinessForm.sleep_start)
      const end = new Date(readinessForm.sleep_end)
      if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
        setError('Invalid sleep start or wake-up datetime.')
        return
      }
      if (end <= start) {
        setError('Wake-up time must be after sleep start time.')
        return
      }
      const durationHours = Math.round(((end.getTime() - start.getTime()) / 3600000) * 100) / 100
      if (durationHours <= 0 || durationHours > 24) {
        setError('Sleep duration must be greater than 0 and cannot exceed 24 hours.')
        return
      }
      if (end > new Date()) {
        setError('Wake-up time cannot be in the future. Check-ins record actual past or completed sleep.')
        return
      }
      sleepHoursVal = durationHours
      const pad = (n) => String(n).padStart(2, '0')
      targetDate = `${end.getFullYear()}-${pad(end.getMonth() + 1)}-${pad(end.getDate())}`
    } else if (readinessForm.sleep_start || readinessForm.sleep_end) {
      setError('Please provide both sleep start and wake-up times, or leave both empty.')
      return
    } else if (readinessForm.sleep_hours !== '' && !Number.isNaN(Number(readinessForm.sleep_hours))) {
      sleepHoursVal = Number(readinessForm.sleep_hours)
      if (sleepHoursVal < 0 || sleepHoursVal > 24) {
        setError('Sleep duration must be between 0 and 24 hours.')
        return
      }
    }

    const sleepQualityVal = readinessForm.sleep_quality !== '' && !Number.isNaN(Number(readinessForm.sleep_quality))
      ? Number(readinessForm.sleep_quality)
      : null

    if (sleepQualityVal !== null && (sleepQualityVal < 1 || sleepQualityVal > 5)) {
      setError('Sleep quality must be between 1 and 5.')
      return
    }

    await runAction('readiness-checkin', async () => {
      const payload = {
        date: targetDate,
        energy: Number(readinessForm.energy) || biologicalState?.manual_energy || 3,
        sleep_hours: sleepHoursVal,
        sleep_quality: sleepQualityVal,
        sleep_start: readinessForm.sleep_start || null,
        sleep_end: readinessForm.sleep_end || null,
      }
      const result = await api.saveReadiness(payload)
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }


  const handleEndOfDaySubmit = async (event) => {
    event.preventDefault()
    if (endOfDayDraft < '17:00' || endOfDayDraft > '23:59') {
      setError('Choose an end-of-day time between 17:00 and 23:59.')
      return
    }
    await runAction('settings', async () => {
      const result = await api.updateSettings(endOfDayDraft)
      setSettings({ end_of_day: result.end_of_day })
      setStatusMessage(`Scheduling cutoff set to ${result.end_of_day}.`)
      setScheduleData(await api.getSchedule())
    })
  }

  const selectedFeedbackTask = tasks.find((task) => String(task.id) === feedbackForm.taskId)
  const handleFeedbackSubmit = async (event) => {
    event.preventDefault()
    if (!selectedFeedbackTask) {
      setError('Choose a task before sending feedback.')
      return
    }
    if (!feedbackForm.completion_status || !feedbackForm.difficulty_feedback || !feedbackForm.timing_feedback) {
      setError('Choose an answer for completion, difficulty, and timing.')
      return
    }
    await runAction('feedback', async () => {
      const actualDurationVal = feedbackForm.actual_duration && !Number.isNaN(parseInt(feedbackForm.actual_duration, 10))
        ? Math.max(1, parseInt(feedbackForm.actual_duration, 10))
        : null
      const ratingVal = feedbackForm.rating ? parseInt(feedbackForm.rating, 10) : null
      const onTimeVal = feedbackForm.on_time === 'yes' ? true : feedbackForm.on_time === 'no' ? false : null

      const result = await api.submitFeedback({
        task_name: selectedFeedbackTask.name,
        task_id: selectedFeedbackTask.id,
        energy: biologicalState?.manual_energy ?? 3,
        difficulty: selectedFeedbackTask.difficulty,
        importance: selectedFeedbackTask.importance,
        duration: selectedFeedbackTask.duration,
        actual_duration: actualDurationVal,
        completed: feedbackForm.completion_status === 'completed',
        on_time: onTimeVal,
        rating: ratingVal,
        completion_status: feedbackForm.completion_status,
        difficulty_feedback: feedbackForm.difficulty_feedback,
        timing_feedback: feedbackForm.timing_feedback,
        energy_impact: feedbackForm.energy_impact || null,
      })
      setFeedbackForm({
        taskId: '',
        completion_status: '',
        difficulty_feedback: '',
        timing_feedback: '',
        energy_impact: '',
        on_time: '',
        rating: '',
        actual_duration: '',
      })
      setStatusMessage(result.message)
      const [updatedFeedback, updatedInsights] = await Promise.all([
        api.getFeedback(),
        api.getProductivityInsights().catch(() => null),
      ])
      setFeedback(updatedFeedback)
      setInsights(updatedInsights)
    })
  }

  // Exactly seven consecutive days in horizon
  const horizonDays = scheduleData?.days && scheduleData.days.length === 7
    ? scheduleData.days
    : computeFallbackHorizon(pageDate)

  const selectedDay = horizonDays.find((d) => d.date === selectedDate) || horizonDays[0]
  const activeDate = selectedDay.date
  const activeIsToday = selectedDay.is_today

  const schedule = selectedDay.schedule ?? []
  const taskEntries = schedule.filter((entry) => entry.type === 'task')
  const breakEntries = schedule.filter((entry) => entry.type === 'break')
  const unscheduledEntries = schedule.filter((entry) => entry.type === 'unscheduled')
  const availableMinutes = selectedDay.available_minutes ?? 0
  const scheduledMinutes = selectedDay.scheduled_minutes ?? 0
  const unusedMinutes = selectedDay.unused_minutes ?? 0

  // Availability windows and busy blocks on the selected date
  const selectedDayAvailability = availability.filter((w) => w.date === activeDate)
  const selectedDayBusyBlocks = timeBlocks.filter((b) => b.date === activeDate && b.type === 'busy')

  // Weekly availability preview across 7-day horizon
  const weeklyPreview = horizonDays
    .filter((d) => selectedWeekdays.some((w) => w.toLowerCase() === d.day_name.toLowerCase()))
    .map((d) => {
      const exists = availability.some(
        (w) => w.date === d.date && w.start_time === weeklyForm.start_time && w.end_time === weeklyForm.end_time
      )
      return {
        ...d,
        exists,
      }
    })

  const willAddCount = weeklyPreview.filter((p) => !p.exists).length
  const alreadyExistsCount = weeklyPreview.filter((p) => p.exists).length

  // Collect authoritative unscheduled tasks list across horizon
  const activeTasks = tasks.filter((t) => !t.completed)
  const completedTasks = tasks.filter((t) => t.completed)

  const scheduledTaskIds = new Set(
    horizonDays.flatMap((d) => (d.schedule || []).filter((e) => e.type === 'task').map((e) => e.task_id))
  )
  const unscheduledTasksList = scheduleData?.unscheduled_tasks?.length
    ? scheduleData.unscheduled_tasks
    : activeTasks.filter((t) => !scheduledTaskIds.has(t.id)).map((t) => ({
        task_id: t.id,
        task: t.name,
        difficulty: t.difficulty,
        importance: t.importance,
        duration: t.duration,
        deadline: t.deadline,
        type: 'unscheduled',
        reason: 'No suitable slot found within the 7-day planning horizon.',
      }))

  const completedFeedback = feedback.filter((entry) => entry.completion_status === 'completed' || (entry.completion_status == null && entry.completed))
  const skippedFeedback = feedback.filter((entry) => entry.completion_status === 'skipped')
  const partialFeedback = feedback.filter((entry) => entry.completion_status === 'partial')
  const activeInsights = insights || computeProductivityInsights(feedback)

  const derivedSleepDuration = useMemo(() => {
    if (!readinessForm.sleep_start || !readinessForm.sleep_end) return null
    const start = new Date(readinessForm.sleep_start)
    const end = new Date(readinessForm.sleep_end)
    if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) return null
    const diffMs = end.getTime() - start.getTime()
    if (diffMs <= 0) return null
    const hours = Math.round((diffMs / 3600000) * 100) / 100
    if (hours > 24) return null
    return hours
  }, [readinessForm.sleep_start, readinessForm.sleep_end])

  const derivedWakeDate = useMemo(() => {
    if (!readinessForm.sleep_end) return readinessForm.date || pageDate
    try {
      const end = new Date(readinessForm.sleep_end)
      if (Number.isNaN(end.getTime())) return readinessForm.date || pageDate
      const pad = (n) => String(n).padStart(2, '0')
      return `${end.getFullYear()}-${pad(end.getMonth() + 1)}-${pad(end.getDate())}`
    } catch {
      return readinessForm.date || pageDate
    }
  }, [readinessForm.sleep_end, readinessForm.date])

  const isWakeInFuture = useMemo(() => {
    if (!readinessForm.sleep_end) return false
    const end = new Date(readinessForm.sleep_end)
    return !Number.isNaN(end.getTime()) && end.getTime() > pageLoadedAt.getTime()
  }, [readinessForm.sleep_end])

  const activeReadiness = useMemo(() => {
    if (!activeIsToday) {
      return {
        score: null,
        level: 'unknown',
        is_complete: false,
        available_inputs: [],
        missing_inputs: ['energy', 'sleep_hours', 'sleep_quality'],
        components: {},
        summary: 'Future readiness is unknown; check in on the day.',
        disclaimer: 'Heuristic estimate based on self-reported inputs. Not a medical or cognitive measurement.',
      }
    }
    const effectiveSleepHours = derivedSleepDuration != null ? derivedSleepDuration : readinessForm.sleep_hours
    return calculateReadiness(readinessForm.energy, effectiveSleepHours, readinessForm.sleep_quality)
  }, [activeIsToday, readinessForm.energy, derivedSleepDuration, readinessForm.sleep_hours, readinessForm.sleep_quality])
  const chartData = Array.from({ length: 24 }, (_, hour) => ({ hour, energy: energyForHour(hour) }))
  const now = pageLoadedAt
  const currentHour = now.getHours() + now.getMinutes() / 60
  const currentEnergy = biologicalState?.effective_energy ?? 3
  const hardestTask = activeTasks.reduce((hardest, task) => (!hardest || task.difficulty > hardest.difficulty ? task : hardest), null)

  const recommendation = !availability.length
    ? 'Add an availability window to give the scheduler room to place tasks.'
    : !activeTasks.length
      ? (completedTasks.length ? 'All tasks completed! Add a new task to continue planning.' : 'Add a task to build a plan around your available time.')
      : unscheduledEntries.length
        ? `${unscheduledEntries.length} task${unscheduledEntries.length === 1 ? '' : 's'} could not fit on this date.`
        : unusedMinutes <= 60
          ? 'You have limited unused availability on this date; keep new tasks short.'
          : !activeIsToday
            ? 'Energy readiness is unknown for future dates; tasks are placed based on availability and priority.'
            : hardestTask && hardestTask.difficulty >= currentEnergy
              ? `Estimated energy currently fits higher-difficulty work such as ${hardestTask.name}.`
              : `Estimated energy is ${currentEnergy}/5; a task near that difficulty may fit this period.`

  const onSelectDate = (newDate) => {
    setSelectedDate(newDate)
    setAvailabilityForm((prev) => ({ ...prev, date: newDate }))
    setBusyBlockForm((prev) => ({ ...prev, date: newDate }))
  }

  // Open Task Details Panel
  const openTaskDetails = (task, date) => {
    const fullTask = tasks.find((t) => t.id === task.task_id || t.id === task.id)
    const detail = {
      ...task,
      task_id: task.task_id || task.id,
      name: task.task || task.name,
      difficulty: task.difficulty ?? fullTask?.difficulty ?? 3,
      importance: task.importance ?? fullTask?.importance ?? 3,
      duration: task.duration ?? fullTask?.duration ?? 60,
      deadline: task.deadline ?? fullTask?.deadline ?? null,
      date: date || task.date || null,
      start_time: task.start_time || null,
      end_time: task.end_time || null,
      explanation: task.explanation || null,
      is_manual: task.is_manual ?? false,
    }
    setSelectedTaskDetails(detail)
    setRescheduleForm({
      date: date || task.date || pageDate,
      start_time: task.start_time || '09:00',
    })
  }

  // Explicit Reschedule Action Handler
  const handleExplicitReschedule = async (event) => {
    event.preventDefault()
    if (!selectedTaskDetails?.task_id) return
    await runAction('reschedule', async () => {
      const result = await api.rescheduleTask(selectedTaskDetails.task_id, {
        date: rescheduleForm.date,
        start_time: rescheduleForm.start_time,
      })
      setStatusMessage(result.message)
      setSelectedTaskDetails(null)
      await refreshDashboard()
    })
  }

  // Drag and Drop Handlers
  const handleDragStart = (event, task, sourceDate) => {
    const taskId = task.task_id || task.id
    const payload = {
      task_id: taskId,
      task: task.task || task.name,
      duration: task.duration,
      sourceDate,
    }
    setDraggedTask(payload)
    event.dataTransfer.setData('text/plain', JSON.stringify(payload))
    event.dataTransfer.effectAllowed = 'move'
  }

  const handleDragOver = (event, targetDate) => {
    event.preventDefault()
    event.dataTransfer.dropEffect = 'move'
    if (dragOverDate !== targetDate) {
      setDragOverDate(targetDate)
    }
  }

  const handleDragEnd = () => {
    setDraggedTask(null)
    setDragOverDate(null)
    setIsTrashOver(false)
  }

  const handleTrashDragOver = (event) => {
    event.preventDefault()
    event.stopPropagation()
    event.dataTransfer.dropEffect = 'move'
    if (!isTrashOver) {
      setIsTrashOver(true)
    }
  }

  const handleTrashDragLeave = (event) => {
    event.preventDefault()
    event.stopPropagation()
    if (event.currentTarget.contains(event.relatedTarget)) return
    setIsTrashOver(false)
  }

  const handleTrashDrop = async (event) => {
    event.preventDefault()
    event.stopPropagation()
    setIsTrashOver(false)

    let taskToDelete = draggedTask
    if (!taskToDelete) {
      try {
        const dataStr = event.dataTransfer.getData('text/plain')
        if (dataStr) taskToDelete = JSON.parse(dataStr)
      } catch {
        // ignore parse error
      }
    }
    setDraggedTask(null)
    setDragOverDate(null)
    if (!taskToDelete?.task_id) return

    const taskName = taskToDelete.task || 'this task'
    const confirmed = window.confirm(`Remove “${taskName}” from your task list?`)
    if (!confirmed) {
      return
    }

    await runAction(`delete-task-${taskToDelete.task_id}`, async () => {
      try {
        const result = await api.deleteTask(taskToDelete.task_id)
        if (selectedTaskDetails?.task_id === taskToDelete.task_id) {
          setSelectedTaskDetails(null)
        }
        setTrashFeedback('success')
        setStatusMessage(result.message)
        setTimeout(() => setTrashFeedback(null), 2500)
        await refreshDashboard()
      } catch (deleteError) {
        setTrashFeedback('error')
        setTimeout(() => setTrashFeedback(null), 3000)
        throw deleteError
      }
    })
  }

  const handleDragLeave = () => {
    setDragOverDate(null)
  }

  const handleDrop = async (event, targetDate) => {
    event.preventDefault()
    setDragOverDate(null)
    let taskToMove = draggedTask
    if (!taskToMove) {
      try {
        const dataStr = event.dataTransfer.getData('text/plain')
        if (dataStr) taskToMove = JSON.parse(dataStr)
      } catch {
        // ignore parse error
      }
    }
    if (!taskToMove?.task_id) return

    const rect = event.currentTarget.getBoundingClientRect()
    const offsetY = Math.max(0, event.clientY - rect.top)
    const minuteFrom7am = Math.min(GRID_HEIGHT, offsetY)
    const rawMinutes = GRID_START_HOUR * 60 + minuteFrom7am
    // 15-minute snap
    const snappedMinutes = Math.floor(rawMinutes / 15) * 15
    const duration = taskToMove.duration || 60
    const maxStart = GRID_END_HOUR * 60 - duration
    const clampedMinutes = Math.max(GRID_START_HOUR * 60, Math.min(snappedMinutes, maxStart))
    const start_time = minutesToTime(clampedMinutes)

    await runAction('reschedule', async () => {
      const result = await api.rescheduleTask(taskToMove.task_id, {
        date: targetDate,
        start_time,
      })
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }

  const cutoffMinutes = timeToMinutes(settings.end_of_day)
  const cutoffTop = (cutoffMinutes - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE

  if (authLoading) {
    return (
      <div className="app-shell" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '100vh' }}>
        <div style={{ color: 'var(--muted)', fontSize: '13px' }}>Loading session…</div>
      </div>
    )
  }

  if (!currentUser) {
    return (
      <div className="app-shell">
        <header className="topbar">
          <a className="brand" href="#auth" aria-label="DayPlan home">
            <span className="brand-mark">D</span>
            <span>DayPlan<span className="brand-period">.</span></span>
          </a>
          <div className="date-stamp">
            <span className="status-dot" />
            {authMode === 'login' ? 'Sign In' : 'Register'}
          </div>
        </header>

        <main className="dashboard" style={{ display: 'flex', justifyContent: 'center', alignItems: 'center', minHeight: 'calc(100vh - 120px)' }}>
          <div className="panel" style={{ width: '100%', maxWidth: '400px' }}>
            <div className="panel-heading" style={{ marginBottom: '16px', flexDirection: 'column', alignItems: 'flex-start', gap: '4px' }}>
              <p className="eyebrow">DAYPLAN ACCESS</p>
              <h2>{authMode === 'login' ? 'Sign in to DayPlan' : 'Create an Account'}</h2>
              <p className="fine-print" style={{ margin: 0 }}>
                {authMode === 'login'
                  ? 'Access your personal schedule and daily flow.'
                  : 'Start planning with your own isolated workspace.'}
              </p>
            </div>

            {authError && (
              <div
                className="banner error-banner"
                role="alert"
                style={{
                  marginBottom: '16px',
                  padding: '10px 12px',
                  borderRadius: '6px',
                  backgroundColor: 'rgba(239, 68, 68, 0.15)',
                  border: '1px solid rgba(239, 68, 68, 0.3)',
                  color: '#fca5a5',
                  fontSize: '12px',
                }}
              >
                {authError}
              </div>
            )}

            <form className="form-stack" onSubmit={handleAuthSubmit}>
              <label className="field-label">
                Username
                <input
                  type="text"
                  required
                  value={authForm.username}
                  onChange={(e) => setAuthForm((prev) => ({ ...prev, username: e.target.value }))}
                  placeholder="e.g. alex"
                  autoComplete="username"
                  disabled={authSubmitting}
                />
              </label>

              {authMode === 'register' && (
                <label className="field-label">
                  Email (optional)
                  <input
                    type="email"
                    value={authForm.email}
                    onChange={(e) => setAuthForm((prev) => ({ ...prev, email: e.target.value }))}
                    placeholder="alex@example.com"
                    autoComplete="email"
                    disabled={authSubmitting}
                  />
                </label>
              )}

              <label className="field-label">
                Password
                <input
                  type="password"
                  required
                  value={authForm.password}
                  onChange={(e) => setAuthForm((prev) => ({ ...prev, password: e.target.value }))}
                  placeholder="••••••••••••"
                  autoComplete={authMode === 'login' ? 'current-password' : 'new-password'}
                  disabled={authSubmitting}
                />
                {authMode === 'register' && (
                  <span className="fine-print">At least 12 characters.</span>
                )}
              </label>

              <button
                type="submit"
                className="button button-primary button-wide"
                style={{ marginTop: '6px' }}
                disabled={authSubmitting}
              >
                {authSubmitting
                  ? 'Please wait…'
                  : authMode === 'login'
                    ? 'Sign In'
                    : 'Create Account'}
              </button>
            </form>

            <div style={{ marginTop: '18px', paddingTop: '14px', borderTop: '1px solid var(--border)', textAlign: 'center', fontSize: '12px', color: 'var(--secondary)' }}>
              {authMode === 'login' ? (
                <span>
                  Don’t have an account?{' '}
                  <button
                    type="button"
                    onClick={() => {
                      setAuthMode('register')
                      setAuthError('')
                    }}
                    style={{ background: 'none', border: 'none', color: 'var(--cyan)', cursor: 'pointer', padding: 0, fontWeight: 600 }}
                  >
                    Create one
                  </button>
                </span>
              ) : (
                <span>
                  Already have an account?{' '}
                  <button
                    type="button"
                    onClick={() => {
                      setAuthMode('login')
                      setAuthError('')
                    }}
                    style={{ background: 'none', border: 'none', color: 'var(--cyan)', cursor: 'pointer', padding: 0, fontWeight: 600 }}
                  >
                    Sign in
                  </button>
                </span>
              )}
            </div>
          </div>
        </main>
      </div>
    )
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="#daily-flow" aria-label="DayPlan home">
          <span className="brand-mark">D</span>
          <span>DayPlan<span className="brand-period">.</span></span>
        </a>

        {/* Primary View Navigation: Planner vs Calendar */}
        <nav aria-label="Primary navigation">
          <button
            type="button"
            className={activeTab === 'planner' ? 'nav-link active' : 'nav-link'}
            onClick={() => setActiveTab('planner')}
            aria-current={activeTab === 'planner' ? 'page' : undefined}
          >
            Planner
          </button>
          <button
            type="button"
            className={activeTab === 'calendar' ? 'nav-link active' : 'nav-link'}
            onClick={() => setActiveTab('calendar')}
            aria-current={activeTab === 'calendar' ? 'page' : undefined}
          >
            Calendar
          </button>
        </nav>

        <div style={{ display: 'flex', alignItems: 'center', gap: '10px' }}>
          <div className="date-stamp">
            <span className="status-dot" />
            {activeDate}{activeIsToday ? ' (Today)' : ''}
          </div>
          <div className="user-badge" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
            <span style={{ fontSize: '11px', color: 'var(--secondary)', display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
              👤 <strong>{currentUser.username}</strong>
            </span>
            <button
              type="button"
              className="button button-quiet button-small"
              onClick={handleLogout}
              style={{ minHeight: '28px', padding: '0 9px', fontSize: '11px' }}
              aria-label="Sign out"
            >
              Sign out
            </button>
          </div>
        </div>
      </header>

      {/* PLANNER VIEW */}
      {activeTab === 'planner' ? (
        <main className="dashboard" id="daily-flow">
          <section className="page-heading">
            <div>
              <p className="eyebrow">STRICT SEVEN-DAY PLANNING HORIZON</p>
              <h1>{activeIsToday ? 'Today’s flow' : `${selectedDay.day_name} flow`}</h1>
              <p className="heading-copy">Viewing {activeDate} · Exactly seven consecutive calendar days planned.</p>
            </div>
            <div className="live-status"><span className="status-dot" />{statusMessage}</div>
          </section>
          {error ? <div className="error-banner" role="alert">{error}</div> : null}

          {/* Exactly seven day tabs / selectors */}
          <section className="day-selector-section" aria-label="Seven-day horizon tabs">
            <div className="day-selector-header">
              <span className="day-selector-label">SELECT DAY (7-DAY HORIZON)</span>
              <span className="day-selector-range">{horizonDays[0]?.date} to {horizonDays[6]?.date}</span>
            </div>
            <div className="day-selector" role="tablist">
              {horizonDays.map((day) => {
                const isSelected = day.date === activeDate
                const dayTasks = (day.schedule || []).filter((e) => e.type === 'task')
                return (
                  <button
                    key={day.date}
                    type="button"
                    role="tab"
                    className={`day-tab ${isSelected ? 'active' : ''} ${day.is_today ? 'is-today' : ''}`}
                    aria-selected={isSelected}
                    onClick={() => onSelectDate(day.date)}
                  >
                    <span className="day-tab-name">{day.is_today ? 'Today' : day.day_name.slice(0, 3)}</span>
                    <span className="day-tab-date">{day.short_date || day.date.slice(5)}</span>
                    <span className="day-tab-badge">{dayTasks.length} {dayTasks.length === 1 ? 'task' : 'tasks'}</span>
                  </button>
                )
              })}
            </div>
          </section>

          <section className="kpi-grid" aria-label="Day at a glance">
            <article className="kpi-card">
              <span className="kpi-label">{activeIsToday ? 'ESTIMATED READINESS' : 'READINESS (TODAY)'}</span>
              {activeIsToday ? (
                activeReadiness.score != null ? (
                  <>
                    <strong>
                      {activeReadiness.score}
                      <small> / 100 ({activeReadiness.level})</small>
                    </strong>
                    <span className="kpi-foot">
                      Energy {readinessForm.energy || 3}/5 · {activeReadiness.is_complete ? 'Complete check-in' : 'Partial (energy-only baseline)'}
                    </span>
                  </>
                ) : (
                  <>
                    <strong>{currentEnergy}<small> / 5</small></strong>
                    <span className="kpi-foot">Manual energy {biologicalState?.manual_energy ?? '—'}/5</span>
                  </>
                )
              ) : (
                <>
                  <strong>—<small> (unknown)</small></strong>
                  <span className="kpi-foot">Future readiness unknown; check in on the day</span>
                </>
              )}
            </article>
            <article className="kpi-card">
              <span className="kpi-label">TASKS SCHEDULED ({selectedDay.short_date || activeDate})</span>
              <strong>{taskEntries.length}<small> / {activeTasks.length} active</small></strong>
              <span className="kpi-foot">{unscheduledEntries.length ? `${unscheduledEntries.length} unplaced on this day` : `${formatMinutes(scheduledMinutes)} planned`}</span>
            </article>
            <article className="kpi-card">
              <span className="kpi-label">UNUSED AVAILABILITY</span>
              <strong>{formatMinutes(unusedMinutes)}</strong>
              <span className="kpi-foot">{formatMinutes(availableMinutes)} available on this day</span>
            </article>
            <article className="kpi-card">
              <span className="kpi-label">FEEDBACK SIGNAL</span>
              <strong>{feedback.length}<small> entries</small></strong>
              <span className="kpi-foot">Current backend session</span>
            </article>
          </section>

          {/* Weekly Overview Section */}
          <section className="panel weekly-overview-panel" id="weekly-overview">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">SEVEN-DAY OVERVIEW · {horizonDays[0]?.date} TO {horizonDays[6]?.date}</p>
                <h2>Weekly horizon overview</h2>
              </div>
              <span className="subtle-pill">Strict 7 days · Click day to inspect</span>
            </div>
            <div className="weekly-grid">
              {horizonDays.map((day) => {
                const isSelected = day.date === activeDate
                const dayTasks = (day.schedule || []).filter((e) => e.type === 'task')
                return (
                  <div
                    key={day.date}
                    className={`weekly-card ${isSelected ? 'active-card' : ''}`}
                    onClick={() => onSelectDate(day.date)}
                    role="button"
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        onSelectDate(day.date)
                      }
                    }}
                  >
                    <div className="weekly-card-head">
                      <div>
                        <strong>{day.is_today ? 'Today' : day.day_name}</strong>
                        <span className="weekly-date-sub">{day.short_date || day.date}</span>
                      </div>
                      {isSelected ? <span className="selected-indicator">Selected</span> : null}
                    </div>
                    <div className="weekly-card-metrics">
                      <span>{formatMinutes(day.scheduled_minutes)} sched.</span>
                      <span>{formatMinutes(day.available_minutes)} avail.</span>
                    </div>
                    <div className="weekly-card-tasks">
                      {dayTasks.length ? dayTasks.map((t) => (
                        <div key={t.task_id || t.task} className="weekly-task-chip">
                          <span className="task-chip-time">{t.start_time}</span>
                          <strong className="task-chip-name">{t.task}</strong>
                          <span className="task-chip-dur">{t.duration}m</span>
                        </div>
                      )) : <span className="weekly-empty-text">No tasks</span>}
                    </div>
                  </div>
                )
              })}
            </div>

            {scheduleData?.unscheduled_tasks?.length ? (
              <div className="unplaced-overview-box">
                <div className="unplaced-box-title">
                  <span className="legend-dot unscheduled-dot" />
                  <strong>Unplaced tasks ({scheduleData.unscheduled_tasks.length}) within 7-day horizon:</strong>
                </div>
                <div className="unplaced-box-list">
                  {scheduleData.unscheduled_tasks.map((item) => (
                    <div key={item.task_id || item.task} className="unplaced-box-row">
                      <div>
                        <strong>{item.task}</strong>
                        <span className="unplaced-meta">{item.duration} min · Difficulty {item.difficulty}/5 · Importance {item.importance}/5</span>
                      </div>
                      <p className="reason-text">{item.reason}</p>
                    </div>
                  ))}
                </div>
              </div>
            ) : null}
          </section>

          {/* Daily Readiness Assessment & Persistent Check-In */}
          <section className="content-grid readiness-grid" id="readiness">
            {/* Panel 1: Readiness Score & Component Breakdown */}
            <article className="panel readiness-panel">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">
                    READINESS ASSESSMENT · {activeIsToday ? 'TODAY' : selectedDay.short_date || activeDate}
                  </p>
                  <h2>{activeIsToday ? 'Today’s readiness score' : `${selectedDay.day_name} readiness`}</h2>
                </div>
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <span className="subtle-pill">Manual entry (No wearable connected)</span>
                  <span className={`level-badge level-${activeReadiness.level}`}>
                    {activeReadiness.level === 'high' ? 'High Readiness' :
                     activeReadiness.level === 'moderate' ? 'Moderate Readiness' :
                     activeReadiness.level === 'low' ? 'Low Readiness' : 'Unknown'}
                  </span>
                </div>
              </div>

              <div className="wearable-status-callout">
                <span className="wearable-status-dot disconnected" aria-hidden="true"></span>
                <span>Self-reported check-in. (No wearable device or health tracking service is currently connected; manual entry is required).</span>
              </div>

              {activeIsToday ? (
                <div className="readiness-score-display">
                  <div className="readiness-big-metric">
                    <strong>{activeReadiness.score != null ? activeReadiness.score : '—'}</strong>
                    <span className="metric-denom">/ 100</span>
                  </div>

                  <div className="readiness-gauge" role="progressbar" aria-valuenow={activeReadiness.score || 0} aria-valuemin="0" aria-valuemax="100">
                    <div
                      className={`gauge-fill fill-${activeReadiness.level}`}
                      style={{ width: `${Math.max(4, Math.min(100, activeReadiness.score || 0))}%` }}
                    />
                  </div>

                  <p className="readiness-summary-copy">
                    {activeReadiness.summary}
                  </p>

                  <div className="readiness-components-title">Component breakdown & weights:</div>
                  <div className="readiness-chips-row">
                    <div className={`readiness-chip ${activeReadiness.components?.energy ? 'present' : 'missing'}`}>
                      <span className="chip-label">Energy</span>
                      <strong>{readinessForm.energy || 3}/5</strong>
                      <span className="chip-sub">
                        {activeReadiness.is_complete ? '40% weight' : 'Active weight'}
                      </span>
                    </div>

                    <div className={`readiness-chip ${activeReadiness.components?.sleep_hours ? 'present' : 'missing'}`}>
                      <span className="chip-label">Sleep Duration</span>
                      <strong>
                        {derivedSleepDuration != null
                          ? `${derivedSleepDuration} hrs`
                          : (readinessForm.sleep_hours ? `${readinessForm.sleep_hours} hrs` : 'Missing')}
                      </strong>
                      <span className="chip-sub">
                        {(derivedSleepDuration != null || readinessForm.sleep_hours)
                          ? (activeReadiness.is_complete ? '35% weight' : 'Active weight')
                          : 'Optional'}
                      </span>
                    </div>

                    <div className={`readiness-chip ${activeReadiness.components?.sleep_quality ? 'present' : 'missing'}`}>
                      <span className="chip-label">Sleep Quality</span>
                      <strong>
                        {readinessForm.sleep_quality ? `${readinessForm.sleep_quality}/5` : 'Missing'}
                      </strong>
                      <span className="chip-sub">
                        {readinessForm.sleep_quality ? (activeReadiness.is_complete ? '25% weight' : 'Active weight') : 'Optional'}
                      </span>
                    </div>
                  </div>

                  {!activeReadiness.is_complete ? (
                    <p className="readiness-partial-note">
                      Sleep inputs are omitted or partial. Readiness score is computed with available inputs only (energy-only baseline).
                    </p>
                  ) : null}
                </div>
              ) : (
                <div className="readiness-unknown-display">
                  <div className="readiness-big-metric">
                    <strong>—</strong>
                    <span className="metric-denom">(unknown)</span>
                  </div>
                  <p className="readiness-summary-copy">
                    Future readiness is unknown; check in on the day.
                  </p>
                  <p className="fine-print">
                    DayPlan does not project sleep or subjective readiness onto future days. Seven-day scheduling for upcoming days uses configured availability, deadlines, and task difficulty.
                  </p>
                </div>
              )}

              <p className="readiness-disclaimer">
                Heuristic estimate based on self-reported inputs. Not a medical or cognitive measurement.
              </p>
            </article>

            {/* Panel 2: Daily Check-In Form */}
            <article className="panel readiness-form-panel">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">PERSISTENT CHECK-IN</p>
                  <h2>Daily readiness check-in</h2>
                </div>
                <div style={{ display: 'flex', gap: '8px', alignItems: 'center' }}>
                  <span className="subtle-pill">{readinessData?.has_checkin ? 'Logged in SQLite' : 'New check-in'}</span>
                  <span className="subtle-pill">Manual entry (No wearable connected)</span>
                </div>
              </div>

              <form className="readiness-form form-stack" onSubmit={handleReadinessSubmit}>
                <label className="field-label">
                  Check-in date (wake date)
                  <input
                    type="date"
                    required
                    value={readinessForm.date}
                    onChange={(e) => {
                      const newDate = e.target.value
                      setReadinessForm((prev) => {
                        const newInterval = getDefaultSleepInterval(newDate)
                        return {
                          ...prev,
                          date: newDate,
                          sleep_start: newInterval.sleep_start,
                          sleep_end: newInterval.sleep_end,
                        }
                      })
                    }}
                  />
                  <span className="input-unit">Check-ins record your actual wake-up state for today or past days. Future energy is not predicted.</span>
                </label>

                <div className="field-label">
                  Energy level (1–5) · required
                  <div className="choice-row" role="group" aria-label="Energy level choice">
                    {[1, 2, 3, 4, 5].map((lvl) => (
                      <button
                        key={lvl}
                        type="button"
                        className={`choice-chip ${Number(readinessForm.energy) === lvl ? 'selected' : ''}`}
                        aria-pressed={Number(readinessForm.energy) === lvl}
                        onClick={() => {
                          setReadinessForm({ ...readinessForm, energy: lvl })
                          if (readinessForm.date === pageDate) {
                            handleEnergySet(lvl)
                          }
                        }}
                      >
                        {lvl}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="two-fields">
                  <label className="field-label">
                    Sleep start time (local) · optional
                    <input
                      type="datetime-local"
                      value={readinessForm.sleep_start}
                      onChange={(e) => setReadinessForm({ ...readinessForm, sleep_start: e.target.value })}
                    />
                  </label>

                  <label className="field-label">
                    Wake-up time (local) · optional
                    <input
                      type="datetime-local"
                      value={readinessForm.sleep_end}
                      onChange={(e) => {
                        const newEnd = e.target.value
                        let newDate = readinessForm.date
                        if (newEnd) {
                          try {
                            const d = new Date(newEnd)
                            if (!Number.isNaN(d.getTime())) {
                              const pad = (n) => String(n).padStart(2, '0')
                              newDate = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
                            }
                          } catch { /* keep current date */ }
                        }
                        setReadinessForm({ ...readinessForm, sleep_end: newEnd, date: newDate })
                      }}
                    />
                  </label>
                </div>

                {derivedSleepDuration !== null ? (
                  isWakeInFuture ? (
                    <div className="derived-sleep-badge text-warning">
                      <span>Wake-up time cannot be in the future. Check-ins record completed sleep.</span>
                    </div>
                  ) : (
                    <div className="derived-sleep-badge">
                      <span>Calculated sleep duration: <strong>{derivedSleepDuration}h</strong></span>
                      <span className="badge-sub">Associated with wake date: <strong>{derivedWakeDate}</strong></span>
                    </div>
                  )
                ) : (readinessForm.sleep_start && readinessForm.sleep_end) ? (
                  <div className="derived-sleep-badge text-warning">
                    <span>Invalid time interval: wake-up time must be after sleep start time (max 24h).</span>
                  </div>
                ) : null}

                <div className="field-label">
                  Sleep quality (1–5) · optional
                  <div className="choice-row quality-choices" role="group" aria-label="Sleep quality choice">
                    {[1, 2, 3, 4, 5].map((q) => (
                      <button
                        key={q}
                        type="button"
                        className={`choice-chip ${readinessForm.sleep_quality === String(q) ? 'selected' : ''}`}
                        aria-pressed={readinessForm.sleep_quality === String(q)}
                        onClick={() => setReadinessForm({
                          ...readinessForm,
                          sleep_quality: readinessForm.sleep_quality === String(q) ? '' : String(q)
                        })}
                      >
                        {q}★
                      </button>
                    ))}
                  </div>
                </div>

                <button
                  className="button button-primary button-wide"
                  type="submit"
                  disabled={Boolean(busy)}
                >
                  {busy === 'readiness-checkin' ? 'Saving check-in…' : 'Save Daily Check-in'}
                </button>

                <p className="fine-print">
                  Self-reported check-in saved directly to SQLite. No wearable device or health tracking service is currently connected; manual entry is required. Updates today’s scheduling preferences without violating deadlines, manual placements, or availability constraints.
                </p>
              </form>
            </article>
          </section>

          <section className="content-grid energy-grid" id="energy">
            <article className="panel energy-panel">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">ESTIMATED PATTERN</p>
                  <h2>Energy through the day</h2>
                </div>
                <span className="subtle-pill">Heuristic estimate · 1–5</span>
              </div>
              <div className="chart-wrap">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={chartData} margin={{ top: 12, right: 14, left: -18, bottom: 0 }}>
                    <defs>
                      <linearGradient id="energyFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="0%" stopColor="#18D6C1" stopOpacity={0.3} />
                        <stop offset="100%" stopColor="#18D6C1" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid vertical={false} stroke="rgba(143,166,174,.12)" />
                    <XAxis dataKey="hour" type="number" domain={[0, 23]} ticks={[0, 3, 6, 9, 12, 15, 18, 21]} tickFormatter={hourLabel} axisLine={false} tickLine={false} />
                    <YAxis domain={[1, 5]} ticks={[1, 2, 3, 4, 5]} axisLine={false} tickLine={false} />
                    <Tooltip labelFormatter={(hour) => hourLabel(Number(hour))} formatter={(value) => [`${value}/5`, 'Estimated readiness']} contentStyle={{ background: '#122A35', border: '1px solid #29424C', borderRadius: 8, color: '#E8F1F3' }} />
                    {activeIsToday ? (
                      <ReferenceLine x={currentHour} stroke="#F2B84B" strokeDasharray="4 4" label={{ value: 'NOW', fill: '#F2B84B', fontSize: 10, position: 'insideTopRight' }} />
                    ) : null}
                    <Area type="monotone" dataKey="energy" stroke="#18D6C1" strokeWidth={2.5} fill="url(#energyFill)" activeDot={{ r: 4, fill: '#18D6C1' }} />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
              <div className="chart-legend">
                <span><i className="legend-line" />Estimated energy</span>
                {activeIsToday ? <span><i className="legend-now" />Current time</span> : null}
                <span>Based on existing hour-of-day rules</span>
              </div>
              <div className="manual-energy-row">
                <span>Manual energy</span>
                <div role="group" aria-label="Set manual energy from one to five">
                  {[1, 2, 3, 4, 5].map((level) => (
                    <button className={biologicalState?.manual_energy === level ? 'energy-choice selected' : 'energy-choice'} type="button" key={level} aria-pressed={biologicalState?.manual_energy === level} onClick={() => handleEnergySet(level)} disabled={Boolean(busy)}>{level}</button>
                  ))}
                </div>
              </div>
            </article>

            <article className="panel recommendation-panel">
              <div className="recommendation-icon" aria-hidden="true">↗</div>
              <p className="eyebrow">DAYPLAN RECOMMENDATION</p>
              <h2>Make room for what matters.</h2>
              <p className="recommendation-copy">{recommendation}</p>
              <div className="recommendation-meta">
                <span>Energy match</span>
                <strong>{currentEnergy}/5 estimated</strong>
              </div>
              <button className="button button-primary button-wide" type="button" onClick={handleSchedule} disabled={Boolean(busy)}>
                {busy === 'schedule' ? 'Aligning…' : 'Auto-align 7 days'}<span aria-hidden="true">→</span>
              </button>
              <p className="fine-print">Distributes tasks across your 7-day horizon respecting energy, deadlines, and availability.</p>
            </article>
          </section>

          <section className="content-grid setup-grid" id="tasks">
            <article className="panel task-panel">
              <div className="panel-heading">
                <div><p className="eyebrow">TASK INTAKE</p><h2>Add a task</h2></div>
                <span className="subtle-pill">{activeTasks.length} in queue</span>
              </div>
              <form className="form-stack" onSubmit={handleTaskSubmit}>
                <label className="field-label">Task name<input required minLength="1" maxLength="120" value={taskForm.name} onChange={(event) => setTaskForm({ ...taskForm, name: event.target.value })} placeholder="e.g. Prepare project brief" /></label>
                <div className="two-fields">
                  <label className="field-label">Duration <span className="input-unit">minutes</span><input type="number" min="1" step="15" required value={taskForm.duration} onChange={(event) => setTaskForm({ ...taskForm, duration: event.target.value })} /></label>
                  <label className="field-label">Deadline <span className="input-unit">optional</span><input type="date" value={taskForm.deadline} onChange={(event) => setTaskForm({ ...taskForm, deadline: event.target.value })} /></label>
                </div>
                <div className="two-fields">
                  <label className="field-label">Difficulty<output>{taskForm.difficulty}/5</output><input type="range" min="1" max="5" value={taskForm.difficulty} onChange={(event) => setTaskForm({ ...taskForm, difficulty: Number(event.target.value) })} /></label>
                  <label className="field-label">Importance<output>{taskForm.importance}/5</output><input type="range" min="1" max="5" value={taskForm.importance} onChange={(event) => setTaskForm({ ...taskForm, importance: Number(event.target.value) })} /></label>
                </div>
                <button className="button button-secondary" type="submit" disabled={Boolean(busy)}>{busy === 'task' ? 'Adding task…' : 'Add to task list'}</button>
              </form>
            </article>

            <article className="panel availability-panel">
              <div className="panel-heading">
                <div><p className="eyebrow">TIME THAT’S YOURS</p><h2>Availability & fit ({selectedDay.short_date || activeDate})</h2></div>
                <span className="subtle-pill">Cutoff {settings.end_of_day}</span>
              </div>
              <div className="capacity-summary">
                <div><span>Available</span><strong>{formatMinutes(availableMinutes)}</strong></div>
                <div><span>Scheduled</span><strong>{formatMinutes(scheduledMinutes)}</strong></div>
                <div><span>Unused</span><strong>{formatMinutes(unusedMinutes)}</strong></div>
              </div>
              <p className={`fit-status ${unscheduledEntries.length ? 'fit-warning' : taskEntries.length ? 'fit-good' : ''}`}>
                {selectedDayAvailability.length === 0
                  ? `No availability configured for ${selectedDay.short_date || activeDate}.`
                  : taskEntries.length === 0 && unscheduledEntries.length === 0
                    ? `No tasks scheduled on ${selectedDay.short_date || activeDate}.`
                    : unscheduledEntries.length
                      ? `${unscheduledEntries.length} task${unscheduledEntries.length === 1 ? '' : 's'} could not be scheduled.`
                      : `All tasks assigned to ${selectedDay.short_date || activeDate} fit comfortably.`}
              </p>
              <div className="window-list">
                {selectedDayAvailability.length ? selectedDayAvailability.map((window, index) => (
                  <div className="window-row" key={`${window.date}-${window.start_time}-${window.end_time}-${index}`}>
                    <span className="window-date">{window.date}</span>
                    <strong>{window.start_time} <span>–</span> {window.end_time}</strong>
                    <button className="icon-button" type="button" aria-label={`Remove window ${window.start_time} to ${window.end_time}`} onClick={() => handleAvailabilityDelete(window)} disabled={Boolean(busy)} title="Remove window">×</button>
                  </div>
                )) : <p className="empty-note">No availability windows configured for {selectedDay.short_date || activeDate}.</p>}
                {selectedDayBusyBlocks.length ? (
                  <div className="busy-blocks-sublist" style={{ marginTop: '10px', paddingTop: '8px', borderTop: '1px dashed #253945' }}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
                      <span style={{ fontSize: '11px', fontWeight: 600, color: '#fca5a5', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                        Busy / External Events ({selectedDayBusyBlocks.length})
                      </span>
                      {timeBlocks.length > 0 && (
                        <button
                          type="button"
                          className="text-link"
                          style={{ color: '#f87171', fontSize: '10px' }}
                          onClick={handleClearAllBusyBlocks}
                          disabled={Boolean(busy)}
                          title="Clear all busy blocks across the horizon"
                        >
                          Clear all busy
                        </button>
                      )}
                    </div>
                    {selectedDayBusyBlocks.map((block, index) => (
                      <div className="window-row busy-block-row" key={`busy-disp-${block.date}-${block.start_time}-${block.end_time}-${index}`}>
                        <span className="window-date" style={{ color: '#ef4444' }}>⛔ Busy {block.is_recurring ? '(Weekly)' : ''}</span>
                        <strong>{block.start_time} <span>–</span> {block.end_time}</strong>
                        {block.is_recurring ? (
                          <div style={{ display: 'flex', gap: '4px' }}>
                            <button
                              className="button button-quiet button-small"
                              style={{ minHeight: '24px', padding: '0 6px', fontSize: '10px', color: '#fca5a5' }}
                              type="button"
                              aria-label={`Remove occurrence of busy block on ${block.date}`}
                              onClick={() => handleBusyBlockDelete(block)}
                              disabled={Boolean(busy)}
                              title="Remove only this day's occurrence"
                            >
                              This day
                            </button>
                            <button
                              className="button button-quiet button-small"
                              style={{ minHeight: '24px', padding: '0 6px', fontSize: '10px', color: '#ef4444' }}
                              type="button"
                              aria-label="Remove recurring busy series"
                              onClick={() => handleRecurringBusyRuleDelete(block.recurring_rule_id)}
                              disabled={Boolean(busy)}
                              title="Remove recurring series for all weekdays"
                            >
                              Series
                            </button>
                          </div>
                        ) : (
                          <button
                            className="icon-button"
                            type="button"
                            aria-label={`Remove busy block ${block.start_time} to ${block.end_time}`}
                            onClick={() => handleBusyBlockDelete(block)}
                            disabled={Boolean(busy)}
                            title="Remove busy block"
                          >
                            ×
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                ) : null}
              </div>
              {/* Availability Mode Toggle */}
              <div className="availability-mode-toggle" role="tablist" aria-label="Availability mode">
                <button
                  type="button"
                  className={`mode-tab ${availabilityMode === 'single' ? 'active' : ''}`}
                  onClick={() => setAvailabilityMode('single')}
                  role="tab"
                  aria-selected={availabilityMode === 'single'}
                >
                  Single day window
                </button>
                <button
                  type="button"
                  className={`mode-tab ${availabilityMode === 'weekly' ? 'active' : ''}`}
                  onClick={() => setAvailabilityMode('weekly')}
                  role="tab"
                  aria-selected={availabilityMode === 'weekly'}
                >
                  Add weekly availability
                </button>
                <button
                  type="button"
                  className={`mode-tab ${availabilityMode === 'busy' ? 'active' : ''}`}
                  onClick={() => setAvailabilityMode('busy')}
                  role="tab"
                  aria-selected={availabilityMode === 'busy'}
                >
                  Mark busy
                </button>
              </div>

              {availabilityMode === 'single' ? (
                <form className="availability-form" onSubmit={handleAvailabilitySubmit}>
                  <label className="field-label">Date<input type="date" required value={availabilityForm.date} onChange={(event) => setAvailabilityForm({ ...availabilityForm, date: event.target.value })} /></label>
                  <label className="field-label">From<input type="time" required value={availabilityForm.start_time} onChange={(event) => setAvailabilityForm({ ...availabilityForm, start_time: event.target.value })} /></label>
                  <label className="field-label">To<input type="time" required value={availabilityForm.end_time} onChange={(event) => setAvailabilityForm({ ...availabilityForm, end_time: event.target.value })} /></label>
                  <button className="button button-small" type="submit" disabled={Boolean(busy)}>{busy === 'availability' ? 'Adding…' : 'Add window'}</button>
                </form>
              ) : availabilityMode === 'busy' ? (
                <div>
                  <div className="busy-type-toggle" style={{ display: 'flex', gap: '8px', marginBottom: '12px' }}>
                    <button
                      type="button"
                      className={`mode-tab ${busyTypeMode === 'single' ? 'active' : ''}`}
                      onClick={() => setBusyTypeMode('single')}
                      style={{ padding: '4px 10px', fontSize: '12px' }}
                    >
                      Single date
                    </button>
                    <button
                      type="button"
                      className={`mode-tab ${busyTypeMode === 'weekly' ? 'active' : ''}`}
                      onClick={() => setBusyTypeMode('weekly')}
                      style={{ padding: '4px 10px', fontSize: '12px' }}
                    >
                      Weekly recurring
                    </button>
                  </div>

                  {busyTypeMode === 'single' ? (
                    <form className="busy-block-form" onSubmit={handleBusyBlockSubmit}>
                      <div className="three-fields">
                        <label className="field-label">
                          Date
                          <input
                            type="date"
                            required
                            value={busyBlockForm.date}
                            onChange={(event) => setBusyBlockForm({ ...busyBlockForm, date: event.target.value })}
                          />
                        </label>
                        <label className="field-label">
                          From
                          <input
                            type="time"
                            required
                            value={busyBlockForm.start_time}
                            onChange={(event) => setBusyBlockForm({ ...busyBlockForm, start_time: event.target.value })}
                          />
                        </label>
                        <label className="field-label">
                          To
                          <input
                            type="time"
                            required
                            value={busyBlockForm.end_time}
                            onChange={(event) => setBusyBlockForm({ ...busyBlockForm, end_time: event.target.value })}
                          />
                        </label>
                      </div>
                      <div style={{ display: 'flex', gap: '8px', marginTop: '10px' }}>
                        <button className="button button-small" type="submit" disabled={Boolean(busy)}>
                          {busy === 'busy-block' ? 'Marking busy…' : 'Mark busy block'}
                        </button>
                        <button
                          className="button button-quiet button-small"
                          type="button"
                          onClick={() => setAvailabilityMode('single')}
                          disabled={Boolean(busy)}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  ) : (
                    <form className="weekly-busy-form" onSubmit={handleWeeklyBusyBlockSubmit}>
                      <div className="weekday-picker-header">
                        <span className="field-title">Select weekdays for recurring busy block</span>
                        <div className="preset-links">
                          <button type="button" className="text-link" onClick={() => setSelectedBusyWeekdays(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'])}>Mon–Fri</button>
                          <button type="button" className="text-link" onClick={() => setSelectedBusyWeekdays(['Saturday', 'Sunday'])}>Sat–Sun</button>
                          <button type="button" className="text-link" onClick={() => setSelectedBusyWeekdays(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'])}>All</button>
                        </div>
                      </div>
                      <div className="weekday-checkbox-group" role="group" aria-label="Recurring busy days">
                        {WEEKDAYS.map((w) => {
                          const isSelected = selectedBusyWeekdays.includes(w.key)
                          return (
                            <label
                              key={`busy-wd-${w.key}`}
                              className={`weekday-chip ${isSelected ? 'selected checked' : ''}`}
                            >
                              <input
                                type="checkbox"
                                className="weekday-chip-input"
                                aria-label={w.key}
                                checked={isSelected}
                                onChange={(e) => {
                                  if (e.target.checked) {
                                    setSelectedBusyWeekdays([...selectedBusyWeekdays, w.key])
                                  } else {
                                    setSelectedBusyWeekdays(selectedBusyWeekdays.filter((d) => d !== w.key))
                                  }
                                }}
                              />
                              <span className="weekday-chip-indicator" aria-hidden="true">
                                {isSelected ? '✓' : ''}
                              </span>
                              <span className="weekday-chip-label">{w.short}</span>
                            </label>
                          )
                        })}
                      </div>
                      <div className="two-fields" style={{ marginTop: '10px' }}>
                        <label className="field-label">
                          From
                          <input
                            type="time"
                            required
                            value={busyBlockForm.start_time}
                            onChange={(event) => setBusyBlockForm({ ...busyBlockForm, start_time: event.target.value })}
                          />
                        </label>
                        <label className="field-label">
                          To
                          <input
                            type="time"
                            required
                            value={busyBlockForm.end_time}
                            onChange={(event) => setBusyBlockForm({ ...busyBlockForm, end_time: event.target.value })}
                          />
                        </label>
                      </div>
                      <div style={{ display: 'flex', gap: '8px', marginTop: '10px' }}>
                        <button className="button button-small" type="submit" disabled={Boolean(busy)}>
                          {busy === 'weekly-busy-block' ? 'Marking weekly…' : 'Mark weekly busy block'}
                        </button>
                        <button
                          className="button button-quiet button-small"
                          type="button"
                          onClick={() => setAvailabilityMode('single')}
                          disabled={Boolean(busy)}
                        >
                          Cancel
                        </button>
                      </div>
                    </form>
                  )}
                </div>
              ) : (
                <form className="weekly-availability-form" onSubmit={handleWeeklyAvailabilitySubmit}>
                  <div className="weekday-picker-header">
                    <span className="field-title">Select weekdays (within 7-day horizon)</span>
                    <div className="preset-links">
                      <button type="button" className="text-link" onClick={() => setSelectedWeekdays(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'])}>Mon–Fri</button>
                      <button type="button" className="text-link" onClick={() => setSelectedWeekdays(['Saturday', 'Sunday'])}>Sat–Sun</button>
                      <button type="button" className="text-link" onClick={() => setSelectedWeekdays(WEEKDAYS.map((w) => w.key))}>All</button>
                    </div>
                  </div>

                  <div className="weekday-chips" role="group" aria-label="Select weekdays">
                    {WEEKDAYS.map((w) => {
                      const isSelected = selectedWeekdays.includes(w.key)
                      return (
                        <button
                          key={w.key}
                          type="button"
                          className={`choice-chip ${isSelected ? 'selected' : ''}`}
                          aria-pressed={isSelected}
                          onClick={() => toggleWeekday(w.key)}
                        >
                          {w.short}
                        </button>
                      )
                    })}
                  </div>

                  <div className="two-fields">
                    <label className="field-label">
                      From
                      <input
                        type="time"
                        required
                        value={weeklyForm.start_time}
                        onChange={(e) => setWeeklyForm({ ...weeklyForm, start_time: e.target.value })}
                      />
                    </label>
                    <label className="field-label">
                      To
                      <input
                        type="time"
                        required
                        value={weeklyForm.end_time}
                        onChange={(e) => setWeeklyForm({ ...weeklyForm, end_time: e.target.value })}
                      />
                    </label>
                  </div>

                  {/* Preview of matching dates within 7-day horizon */}
                  <div className="weekly-preview-container">
                    <div className="weekly-preview-header">
                      <span className="preview-label">Matching dates preview:</span>
                      <span className="preview-summary-stat">
                        <strong>{willAddCount}</strong> to add · <strong>{alreadyExistsCount}</strong> existing
                      </span>
                    </div>

                    <div className="weekly-preview-list">
                      {weeklyPreview.length ? (
                        weeklyPreview.map((item) => (
                          <div key={item.date} className={`weekly-preview-item ${item.exists ? 'is-existing' : 'is-new'}`}>
                            <div className="preview-item-info">
                              <strong>{item.is_today ? 'Today' : item.day_name}</strong>
                              <span className="preview-date-sub">{item.short_date || item.date}</span>
                            </div>
                            {item.exists ? (
                              <span className="preview-badge duplicate" title="Window already configured">
                                Already exists
                              </span>
                            ) : (
                              <span className="preview-badge will-add">
                                Will add {weeklyForm.start_time}–{weeklyForm.end_time}
                              </span>
                            )}
                          </div>
                        ))
                      ) : (
                        <p className="empty-preview-note">No weekdays selected. Choose one or more weekdays above.</p>
                      )}
                    </div>
                  </div>

                  <button
                    className="button button-primary button-wide"
                    type="submit"
                    disabled={Boolean(busy) || selectedWeekdays.length === 0 || willAddCount === 0}
                  >
                    {busy === 'weekly-availability'
                      ? 'Creating windows…'
                      : willAddCount === 0
                        ? 'All selected windows already exist'
                        : `Add weekly availability (${willAddCount} ${willAddCount === 1 ? 'window' : 'windows'})`}
                  </button>
                </form>
              )}
              <form className="cutoff-row" onSubmit={handleEndOfDaySubmit}>
                <label className="field-label">End of day<input type="time" min="17:00" max="23:59" step="60" value={endOfDayDraft} onChange={(event) => setEndOfDayDraft(event.target.value)} /></label>
                <button className="button button-small button-quiet" type="submit" disabled={Boolean(busy) || endOfDayDraft === settings.end_of_day}>{busy === 'settings' ? 'Saving…' : 'Save cutoff'}</button>
              </form>
            </article>
          </section>

          <section className="panel task-list-panel">
            <div className="panel-heading">
              <div><p className="eyebrow">YOUR TASKS</p><h2>Task list</h2></div>
              <span className="subtle-pill">{activeTasks.length} pending · {completedTasks.length} completed</span>
            </div>
            {activeTasks.length ? <div className="task-list">{activeTasks.map((task) => (
              <div className="task-row" key={task.id}>
                <div className="task-main">
                  <span className="task-number">{String(task.id).padStart(2, '0')}</span>
                  <div>
                    <strong>{task.name}</strong>
                    <span>{task.duration} min · Difficulty {task.difficulty}/5 · Importance {task.importance}/5</span>
                  </div>
                </div>
                <div className="task-row-end">
                  {task.deadline ? <span className="deadline-tag">Due {task.deadline}</span> : null}
                  <button className="text-button" type="button" onClick={() => handleToggleTaskCompletion(task.id, true)} disabled={Boolean(busy)}>Complete</button>
                  <button className="text-button" type="button" onClick={() => handleOpenEdit(task)} disabled={Boolean(busy)}>Edit</button>
                  <button className="text-button danger-text" type="button" onClick={() => handleTaskDelete(task)} disabled={Boolean(busy)}>Remove</button>
                </div>
              </div>
            ))}</div> : <p className="empty-note">{completedTasks.length ? 'All tasks completed!' : 'Your task list is empty.'}</p>}

            {completedTasks.length ? (
              <div className="completed-tasks-section">
                <div className="completed-tasks-heading">Completed tasks ({completedTasks.length})</div>
                <div className="task-list">{completedTasks.map((task) => (
                  <div className="task-row task-row-completed" key={task.id}>
                    <div className="task-main">
                      <span className="task-number">{String(task.id).padStart(2, '0')}</span>
                      <div>
                        <strong>{task.name}</strong>
                        <span>{task.duration} min · Completed</span>
                      </div>
                    </div>
                    <div className="task-row-end">
                      <button className="text-button" type="button" onClick={() => handleToggleTaskCompletion(task.id, false)} disabled={Boolean(busy)}>Reopen</button>
                      <button className="text-button" type="button" onClick={() => handleOpenEdit(task)} disabled={Boolean(busy)}>Edit</button>
                      <button className="text-button danger-text" type="button" onClick={() => handleTaskDelete(task)} disabled={Boolean(busy)}>Remove</button>
                    </div>
                  </div>
                ))}</div>
              </div>
            ) : null}
          </section>

          <section className="panel timeline-panel">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">{activeIsToday ? 'TODAY' : selectedDay.day_name?.toUpperCase()} · {activeDate} · CUTOFF {settings.end_of_day}</p>
                <h2>Planned chrono-schedule</h2>
              </div>
              <button className="button button-quiet" type="button" onClick={handleSchedule} disabled={Boolean(busy)}>
                {busy === 'schedule' ? 'Refreshing…' : 'Refresh plan'}
              </button>
            </div>
            <div className="timeline-summary">
              <span><i className="legend-dot task-dot" />{taskEntries.length} tasks</span>
              <span><i className="legend-dot break-dot" />{breakEntries.length} breaks</span>
              <span><i className="legend-dot unscheduled-dot" />{unscheduledEntries.length} unplaced</span>
              {selectedDayBusyBlocks.length ? <span><i className="legend-dot busy-dot" />{selectedDayBusyBlocks.length} busy</span> : null}
            </div>
            {schedule.length ? (
              <div className="timeline-list">
                {schedule.map((entry, index) => (
                  <article className={`timeline-item ${entry.type} ${entry.duration >= 90 ? 'long-task' : ''}`} key={`${entry.type}-${entry.task}-${entry.start_time ?? index}`}>
                    <div className="timeline-time">
                      {entry.start_time ? (
                        <>
                          <strong>{entry.start_time}</strong>
                          <span>{entry.end_time}</span>
                        </>
                      ) : <span className="time-open">No slot</span>}
                    </div>
                    <span className="timeline-marker" aria-hidden="true" />
                    <div className="timeline-content">
                      <div className="timeline-title-row">
                        <div style={{ display: 'flex', alignItems: 'center', gap: '8px', flexWrap: 'wrap' }}>
                          <span className="type-label">{entry.type === 'task' ? 'TASK' : entry.type === 'break' ? 'BREAK' : 'UNSCHEDULED'}</span>
                          <h3>{entry.task}</h3>
                          {entry.session_count > 1 ? (
                            <span className="session-pill" style={{ fontSize: '11px', background: '#1e293b', border: '1px solid #334155', color: '#93c5fd', padding: '2px 7px', borderRadius: '4px', fontWeight: 600 }}>
                              Part {entry.session_index} of {entry.session_count}
                            </span>
                          ) : null}
                          {entry.task_id != null ? (
                            <>
                              <button
                                className="complete-task-btn"
                                type="button"
                                title={entry.session_count > 1 ? `Complete entire task (${entry.session_count} parts)` : 'Complete task'}
                                aria-label={entry.session_count > 1 ? `Complete entire task ${entry.original_task_name || entry.task}` : `Complete ${entry.task}`}
                                onClick={() => handleToggleTaskCompletion(entry.task_id, true, entry)}
                                disabled={Boolean(busy)}
                              >
                                {entry.session_count > 1 ? '✓ Complete entire task' : '✓ Complete task'}
                              </button>
                              <button
                                className="edit-task-btn"
                                type="button"
                                title="Edit task"
                                aria-label={`Edit ${entry.task}`}
                                onClick={() => {
                                  const rawTask = tasks.find((t) => t.id === entry.task_id)
                                  if (rawTask) handleOpenEdit(rawTask)
                                }}
                                disabled={Boolean(busy)}
                              >
                                Edit
                              </button>
                            </>
                          ) : null}
                        </div>
                        {entry.duration ? (
                          <span className="duration-tag">
                            {formatMinutes(entry.duration)}
                            {entry.total_duration && entry.total_duration !== entry.duration ? ` (of ${formatMinutes(entry.total_duration)})` : ''}
                          </span>
                        ) : null}
                      </div>
                      {entry.type === 'task' ? (
                        <div className="task-attributes">
                          <span>Difficulty {entry.difficulty}/5</span>
                          <span>Importance {entry.importance}/5</span>
                          {entry.predicted_success != null ? <span>Completion likelihood {Math.round(entry.predicted_success * 100)}%</span> : null}
                          {completionStatusFor(entry, feedback) ? <span>Feedback: {completionStatusFor(entry, feedback).replace('_', ' ')}</span> : null}
                        </div>
                      ) : null}
                      {entry.explanation ? (
                        <div className="timeline-explanation">
                          <strong className="explanation-title">Why this time?</strong>
                          <p className="explanation-copy">{entry.explanation}</p>
                        </div>
                      ) : null}
                      {Array.isArray(entry.reason) ? (
                        <p className="reason-text">{entry.reason.join(' · ')}</p>
                      ) : entry.reason ? (
                        <p className="reason-text">{entry.reason}</p>
                      ) : null}
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <div className="empty-schedule">
                <span className="empty-orbit">＋</span>
                <strong>No tasks scheduled for {selectedDay.short_date || activeDate}</strong>
                <p>{availableMinutes > 0 ? `${formatMinutes(availableMinutes)} available capacity on this date.` : 'No availability configured on this date.'}</p>
                <button className="button button-primary" type="button" onClick={handleSchedule} disabled={Boolean(busy)}>Re-align 7-day schedule</button>
              </div>
            )}
          </section>

          <section className="content-grid insights-grid" id="insights">
            <article className="panel insight-panel productivity-panel">
              <div className="panel-heading">
                <div>
                  <p className="eyebrow">PRODUCTIVITY INSIGHTS</p>
                  <h2>Effectiveness & outcomes</h2>
                </div>
                <span className="subtle-pill">
                  {activeInsights.total_outcomes === 0
                    ? 'No data'
                    : activeInsights.sample_size_adequate
                      ? `N = ${activeInsights.total_outcomes} (sample adequate)`
                      : `N = ${activeInsights.total_outcomes} (preliminary)`}
                </span>
              </div>
              <div className="insight-stats">
                <div>
                  <strong>{activeInsights.completion_rate != null ? `${activeInsights.completion_rate}%` : '—'}</strong>
                  <span>completion ({activeInsights.completed_count}/{activeInsights.total_outcomes})</span>
                </div>
                <div>
                  <strong>{activeInsights.on_time_rate != null ? `${activeInsights.on_time_rate}%` : '—'}</strong>
                  <span>on-time ({activeInsights.on_time_count}/{activeInsights.on_time_recorded_count || 0})</span>
                </div>
                <div>
                  <strong>{activeInsights.average_rating != null ? `${activeInsights.average_rating}` : '—'}</strong>
                  <span>avg rating ({activeInsights.rating_recorded_count} rated)</span>
                </div>
              </div>

              {/* Planned vs. Actual Duration */}
              <div className="insight-section-block">
                <span className="insight-block-title">Planned vs. Actual Duration</span>
                {activeInsights.duration_metrics.sample_size > 0 ? (
                  <p className="insight-block-desc">
                    Planned avg: <strong>{activeInsights.duration_metrics.avg_planned_duration}m</strong> · Actual avg: <strong>{activeInsights.duration_metrics.avg_actual_duration}m</strong>{' '}
                    <span className={activeInsights.duration_metrics.duration_diff_minutes > 0 ? 'dur-tag over' : 'dur-tag under'}>
                      ({activeInsights.duration_metrics.duration_diff_minutes > 0 ? `+${activeInsights.duration_metrics.duration_diff_minutes}m` : `${activeInsights.duration_metrics.duration_diff_minutes}m`}, N={activeInsights.duration_metrics.sample_size})
                    </span>
                  </p>
                ) : (
                  <p className="insight-block-desc text-muted">
                    No actual duration recorded yet (N=0). Provide actual minutes during check-in to track.
                  </p>
                )}
              </div>

              {/* Completion by Energy Compatibility */}
              <div className="insight-section-block">
                <span className="insight-block-title">Completion by Energy Compatibility</span>
                {activeInsights.sample_size_adequate ? (
                  <div className="compatibility-row">
                    <div className="compat-chip">
                      <span className="compat-label">Energy matched (Δ ≤ 1)</span>
                      <strong>
                        {activeInsights.compatibility_comparison.matched.completion_rate != null
                          ? `${activeInsights.compatibility_comparison.matched.completion_rate}% (${activeInsights.compatibility_comparison.matched.completed_count}/${activeInsights.compatibility_comparison.matched.sample_size})`
                          : '— (N=0)'}
                      </strong>
                    </div>
                    <div className="compat-chip">
                      <span className="compat-label">Mismatched (Δ &gt; 1)</span>
                      <strong>
                        {activeInsights.compatibility_comparison.mismatched.completion_rate != null
                          ? `${activeInsights.compatibility_comparison.mismatched.completion_rate}% (${activeInsights.compatibility_comparison.mismatched.completed_count}/${activeInsights.compatibility_comparison.mismatched.sample_size})`
                          : '— (N=0)'}
                      </strong>
                    </div>
                  </div>
                ) : (
                  <p className="insight-block-desc text-muted">
                    {activeInsights.total_outcomes > 0
                      ? `Preliminary sample (N=${activeInsights.total_outcomes}). Need ≥5 recorded outcomes to assess whether energy matching correlates with completion.`
                      : 'No task check-ins recorded yet.'}
                  </p>
                )}
              </div>

              {/* Daily Readiness & Sleep Patterns */}
              <div className="insight-section-block">
                <span className="insight-block-title">Daily Readiness & Sleep Patterns</span>
                {activeInsights.readiness_summary?.checkins_recorded > 0 ? (
                  <div className="readiness-insight-metrics">
                    <div className="insight-stat-chip">
                      <span className="stat-label">Check-ins recorded</span>
                      <strong>{activeInsights.readiness_summary.checkins_recorded}</strong>
                      <small>({activeInsights.readiness_summary.complete_checkins_count} complete, N={activeInsights.readiness_summary.checkins_recorded})</small>
                    </div>
                    <div className="insight-stat-chip">
                      <span className="stat-label">Avg. Sleep Duration</span>
                      <strong>
                        {activeInsights.readiness_summary.avg_sleep_hours != null
                          ? `${activeInsights.readiness_summary.avg_sleep_hours}h`
                          : '—'}
                      </strong>
                      <small>
                        {activeInsights.readiness_summary.sleep_duration_sample_size > 0
                          ? `(N=${activeInsights.readiness_summary.sleep_duration_sample_size})`
                          : '(Omitted/optional)'}
                      </small>
                    </div>
                    <div className="insight-stat-chip">
                      <span className="stat-label">Avg. Sleep Quality</span>
                      <strong>
                        {activeInsights.readiness_summary.avg_sleep_quality != null
                          ? `${activeInsights.readiness_summary.avg_sleep_quality}/5`
                          : '—'}
                      </strong>
                      <small>
                        {activeInsights.readiness_summary.sleep_quality_sample_size > 0
                          ? `(N=${activeInsights.readiness_summary.sleep_quality_sample_size})`
                          : '(Omitted/optional)'}
                      </small>
                    </div>
                    <div className="insight-stat-chip">
                      <span className="stat-label">Avg. Readiness Score</span>
                      <strong>
                        {activeInsights.readiness_summary.avg_readiness_score != null
                          ? `${activeInsights.readiness_summary.avg_readiness_score}/100`
                          : '—'}
                      </strong>
                      <small>(N={activeInsights.readiness_summary.checkins_recorded})</small>
                    </div>
                  </div>
                ) : (
                  <p className="insight-block-desc text-muted">
                    No daily check-ins recorded yet (N=0). Check in with sleep and energy in the Planner to track readiness patterns.
                  </p>
                )}
                {activeInsights.readiness_summary?.note ? (
                  <p className="readiness-insight-note">{activeInsights.readiness_summary.note}</p>
                ) : null}
              </div>

              <div className="completion-breakdown">
                <span>Completed <strong>{completedFeedback.length}</strong></span>
                <span>Partial <strong>{partialFeedback.length}</strong></span>
                <span>Skipped <strong>{skippedFeedback.length}</strong></span>
                <span>Ratings <strong>{activeInsights.rating_recorded_count}</strong></span>
              </div>

              <div className="insights-caution-box">
                <p className="caution-summary">{activeInsights.summary}</p>
                <p className="caution-note">{activeInsights.cautionary_note}</p>
              </div>
            </article>

            <article className="panel insight-panel">
              <div className="panel-heading">
                <div><p className="eyebrow">FEEDBACK LOOP</p><h2>Quick task check-in</h2></div>
                <span className="subtle-pill">10–15 sec</span>
              </div>
              <form className="feedback-form" onSubmit={handleFeedbackSubmit}>
                <label className="field-label">
                  Task
                  <select required value={feedbackForm.taskId} onChange={(event) => setFeedbackForm({ ...feedbackForm, taskId: event.target.value })}>
                    <option value="">Choose a task</option>
                    {tasks.map((task) => <option key={task.id} value={task.id}>{task.name}</option>)}
                  </select>
                </label>
                {[
                  ['completion_status', 'How did it go?'],
                  ['on_time', 'Completed on time? · optional'],
                  ['difficulty_feedback', 'How did the difficulty feel?'],
                  ['timing_feedback', 'How was the timing?'],
                  ['rating', 'Task satisfaction rating · optional'],
                  ['energy_impact', 'Energy impact · optional'],
                ].map(([field, label]) => (
                  <fieldset className="feedback-group" key={field}>
                    <legend>{label}</legend>
                    <div className="choice-row">
                      {feedbackChoices[field].map(([value, text]) => (
                        <button className={`choice-chip ${feedbackForm[field] === value ? 'selected' : ''}`} type="button" key={value} aria-pressed={feedbackForm[field] === value} onClick={() => setFeedbackForm({ ...feedbackForm, [field]: feedbackForm[field] === value ? '' : value })}>{text}</button>
                      ))}
                    </div>
                  </fieldset>
                ))}
                <label className="field-label">
                  Actual duration (minutes) · optional
                  <input
                    type="number"
                    min="1"
                    max="720"
                    placeholder={selectedFeedbackTask ? `Planned: ${selectedFeedbackTask.duration}m` : 'Minutes spent'}
                    value={feedbackForm.actual_duration}
                    onChange={(event) => setFeedbackForm({ ...feedbackForm, actual_duration: event.target.value })}
                  />
                </label>
                <div className="feedback-footer">
                  <span>{feedback.length ? `${feedback.length} check-in(s) persisted in database` : 'Answers are stored persistently.'}</span>
                  <button className="button button-primary" type="submit" disabled={Boolean(busy) || !tasks.length}>{busy === 'feedback' ? 'Saving…' : 'Save check-in'}</button>
                </div>
              </form>
            </article>
          </section>
          <p className="model-note">Feedback is stored with task features. The current logistic model uses energy, difficulty, duration, and the completed/not-completed signal; newer categorical answers are saved but are not yet model inputs.</p>
        </main>
      ) : (
        /* CALENDAR VIEW */
        <main className="dashboard calendar-dashboard" id="calendar">
          <section className="page-heading">
            <div>
              <p className="eyebrow">SEVEN-DAY TIME GRID</p>
              <h1>Weekly calendar</h1>
              <p className="heading-copy">
                {horizonDays[0]?.date} to {horizonDays[6]?.date} · Drag tasks into available slots or select a task to reschedule.
              </p>
            </div>
            <div className="calendar-actions">
              <div className="live-status"><span className="status-dot" />{statusMessage}</div>
              <button
                className="button button-secondary"
                type="button"
                onClick={() => {
                  setBusyBlockForm((prev) => ({ ...prev, date: activeDate }))
                  setIsBusyModalOpen(true)
                }}
                disabled={Boolean(busy)}
              >
                + Mark busy
              </button>
              <button className="button button-quiet" type="button" onClick={handleSchedule} disabled={Boolean(busy)}>
                {busy === 'schedule' ? 'Refreshing…' : 'Refresh plan'}
              </button>
            </div>
          </section>
          {error ? <div className="error-banner" role="alert">{error}</div> : null}

          <div className="calendar-layout">
            {/* Main Time-Grid */}
            <div className="calendar-grid-container">
              <div className="calendar-scroll-wrapper">
                <div className="calendar-grid">
                  {/* Top-left corner cell */}
                  <div className="calendar-corner-cell">
                    <span className="corner-label">Time</span>
                  </div>

                  {/* 7 Day Column Headers */}
                  {horizonDays.map((day) => (
                    <div key={`header-${day.date}`} className={`calendar-day-header ${day.is_today ? 'is-today' : ''}`}>
                      <span className="cal-day-name">{day.is_today ? 'Today' : day.day_name.slice(0, 3)}</span>
                      <strong className="cal-day-date">{day.short_date || day.date}</strong>
                      <span className="cal-day-stat">
                        {formatMinutes(day.scheduled_minutes)} / {formatMinutes(day.available_minutes)}
                      </span>
                    </div>
                  ))}

                  {/* Vertical Time Axis */}
                  <div className="calendar-time-axis" style={{ height: `${GRID_HEIGHT}px` }}>
                    {GRID_HOURS.map((hour) => (
                      <div key={hour} className="time-axis-label" style={{ top: `${(hour - GRID_START_HOUR) * 60 * PIXELS_PER_MINUTE}px` }}>
                        <span>{String(hour).padStart(2, '0')}:00</span>
                      </div>
                    ))}
                  </div>

                  {/* 7 Day Tracks */}
                  {horizonDays.map((day) => {
                    const dayAvail = availability.filter((w) => w.date === day.date)
                    const dayTasks = (day.schedule || []).filter((e) => e.type === 'task')
                    const dayBreaks = (day.schedule || []).filter((e) => e.type === 'break')

                    return (
                      <div
                        key={`track-${day.date}`}
                        className={`calendar-day-track ${day.is_today ? 'track-today' : ''} ${dragOverDate === day.date ? 'drag-over' : ''}`}
                        style={{ height: `${GRID_HEIGHT}px` }}
                        onDragOver={(e) => handleDragOver(e, day.date)}
                        onDragLeave={handleDragLeave}
                        onDrop={(e) => handleDrop(e, day.date)}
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
                                title={`Busy / Committed ${b.start_time} - ${b.end_time}`}
                              >
                                <span className="busy-label">⛔ Busy {b.start_time}–{b.end_time}</span>
                              </div>
                            )
                          })
                        })()}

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
                              title={`Available ${win.start_time} - ${win.end_time}`}
                            >
                              <span className="avail-label">Available {win.start_time}–{win.end_time}</span>
                            </div>
                          )
                        })}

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
                              title={`Break ${b.start_time} - ${b.end_time}`}
                            >
                              <span>☕ Break ({bDur}m)</span>
                            </div>
                          )
                        })}

                        {/* Scheduled Task blocks */}
                        {dayTasks.map((task) => {
                          const tStart = task.start_minute != null ? task.start_minute : timeToMinutes(task.start_time)
                          const tDur = task.duration
                          const top = (tStart - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE
                          const height = Math.max(34, tDur * PIXELS_PER_MINUTE)
                          const isSelected = selectedTaskDetails?.task_id === task.task_id

                          return (
                            <div
                              key={task.session_index != null ? `cal-task-${task.task_id}-${task.session_index}` : (task.task_id || task.task)}
                              className={`calendar-task-block ${isSelected ? 'selected' : ''}`}
                              style={{ top: `${Math.max(0, top)}px`, height: `${height}px` }}
                              title={`${task.task} (${task.duration}m${task.total_duration && task.total_duration !== task.duration ? ` of ${task.total_duration}m total` : ''})`}
                              draggable={!busy}
                              onDragStart={(e) => handleDragStart(e, task, day.date)}
                              onDragEnd={handleDragEnd}
                              onClick={() => openTaskDetails(task, day.date)}
                              role="button"
                              tabIndex={0}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' || e.key === ' ') {
                                  openTaskDetails(task, day.date)
                                }
                              }}
                            >
                              <div className="task-block-header">
                                <span className="task-block-time">{task.start_time}–{task.end_time}</span>
                                <span className="task-block-dur">{task.duration}m</span>
                              </div>
                              <strong className="task-block-name">{task.task}</strong>
                              <div className="task-block-tags">
                                {task.difficulty ? <span>Diff {task.difficulty}/5</span> : null}
                                {task.deadline ? <span className="task-due-tag">Due {task.deadline}</span> : null}
                              </div>
                            </div>
                          )
                        })}
                      </div>
                    )
                  })}
                </div>
              </div>
            </div>

            {/* Sidebar: Unscheduled Tasks & Task Details */}
            <aside className="calendar-sidebar">
              {/* Task Details / Reschedule Panel (When a task is selected) */}
              {selectedTaskDetails ? (
                <div className="panel task-details-panel">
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

                  <div className="details-grid">
                    <div>
                      <span>Duration</span>
                      <strong>
                        {formatMinutes(selectedTaskDetails.duration)}
                        {selectedTaskDetails.total_duration && selectedTaskDetails.total_duration !== selectedTaskDetails.duration
                          ? ` (of ${formatMinutes(selectedTaskDetails.total_duration)} total)`
                          : ''}
                      </strong>
                    </div>
                    <div><span>Difficulty</span><strong>{selectedTaskDetails.difficulty}/5</strong></div>
                    <div><span>Importance</span><strong>{selectedTaskDetails.importance}/5</strong></div>
                    <div><span>Deadline</span><strong>{selectedTaskDetails.deadline || 'None'}</strong></div>
                    <div><span>Scheduled Date</span><strong>{selectedTaskDetails.date || 'Unscheduled'}</strong></div>
                    <div><span>Scheduled Time</span><strong>{selectedTaskDetails.start_time ? `${selectedTaskDetails.start_time} – ${selectedTaskDetails.end_time}` : 'No slot'}</strong></div>
                  </div>

                  {selectedTaskDetails.explanation ? (
                    <div className="details-explanation">
                      <span className="explanation-heading">Why this time?</span>
                      <p className="explanation-text">{selectedTaskDetails.explanation}</p>
                    </div>
                  ) : null}

                  {selectedTaskDetails.reason ? (
                    <div className="details-reason">
                      <span>Status / Factors:</span>
                      <p className="reason-text">
                        {Array.isArray(selectedTaskDetails.reason)
                          ? selectedTaskDetails.reason.join(' · ')
                          : selectedTaskDetails.reason}
                      </p>
                    </div>
                  ) : null}

                  {(() => {
                    const rawId = selectedTaskDetails.task_id != null ? selectedTaskDetails.task_id : selectedTaskDetails.id
                    const rawTask = tasks.find((t) => t.id === rawId)
                    return rawTask ? (
                      <>
                        {selectedTaskDetails.session_count > 1 ? (
                          <div style={{ fontSize: '11px', color: '#93c5fd', marginBottom: '10px', background: 'rgba(30, 41, 59, 0.6)', border: '1px solid #334155', borderRadius: '5px', padding: '6px 9px', lineHeight: 1.4 }}>
                            <strong>Split session:</strong> Part {selectedTaskDetails.session_index} of {selectedTaskDetails.session_count} ({formatMinutes(selectedTaskDetails.duration)}). Completing will mark all {selectedTaskDetails.session_count} parts finished.
                          </div>
                        ) : null}
                        <div style={{ display: 'flex', gap: '8px', marginBottom: '14px' }}>
                          <button
                            className={rawTask.completed ? 'button button-quiet reopen-task-btn' : 'button button-quiet complete-task-btn'}
                            type="button"
                            onClick={() => handleToggleTaskCompletion(rawId, !rawTask.completed, selectedTaskDetails)}
                            disabled={Boolean(busy)}
                          >
                            {rawTask.completed ? 'Reopen task' : selectedTaskDetails.session_count > 1 ? '✓ Complete entire task' : '✓ Complete task'}
                          </button>
                          <button
                            className="button button-secondary"
                            type="button"
                            onClick={() => handleOpenEdit(rawTask)}
                            disabled={Boolean(busy)}
                          >
                            Edit Task Attributes…
                          </button>
                        </div>
                      </>
                    ) : null
                  })()}

                  {/* Explicit Reschedule Form */}
                  <form className="reschedule-form" onSubmit={handleExplicitReschedule}>
                    <span className="reschedule-form-title">Explicit Reschedule Action</span>
                    <label className="field-label">
                      Target Date
                      <select
                        value={rescheduleForm.date}
                        onChange={(e) => setRescheduleForm({ ...rescheduleForm, date: e.target.value })}
                        required
                      >
                        {horizonDays.map((d) => (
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
                      className="button button-primary button-wide"
                      type="submit"
                      disabled={Boolean(busy)}
                    >
                      {busy === 'reschedule' ? 'Validating move…' : 'Reschedule Task'}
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
                    {trashFeedback === 'success' ? '✓' : trashFeedback === 'error' ? '⚠' : '🗑'}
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
                    <p className="eyebrow">UNSCHEDULED</p>
                    <h2>Unplaced tasks</h2>
                  </div>
                  <span className="subtle-pill">{unscheduledTasksList.length} total</span>
                </div>
                <p className="unscheduled-sidebar-desc">
                  Drag any task into an available column or click to open explicit reschedule.
                </p>

                <div className="unscheduled-scroll-list">
                  {unscheduledTasksList.length ? (
                    unscheduledTasksList.map((item) => {
                      const isSelected = selectedTaskDetails?.task_id === item.task_id
                      return (
                        <article
                          key={item.task_id || item.task}
                          className={`unscheduled-card ${isSelected ? 'selected' : ''}`}
                          draggable={!busy}
                          onDragStart={(e) => handleDragStart(e, item, null)}
                          onDragEnd={handleDragEnd}
                          onClick={() => openTaskDetails(item, null)}
                          role="button"
                          tabIndex={0}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter' || e.key === ' ') {
                              openTaskDetails(item, null)
                            }
                          }}
                        >
                          <div className="unscheduled-card-head">
                            <strong>{item.task}</strong>
                            <span className="duration-tag">{formatMinutes(item.duration)}</span>
                          </div>
                          <div className="unscheduled-card-meta">
                            <span>Diff {item.difficulty}/5</span>
                            <span>Imp {item.importance}/5</span>
                            {item.deadline ? <span className="deadline-tag">Due {item.deadline}</span> : null}
                          </div>
                          <p className="reason-text">{item.reason || 'No suitable slot found within the 7-day planning horizon.'}</p>
                          <button
                            className="button button-small button-quiet"
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation()
                              openTaskDetails(item, null)
                            }}
                          >
                            Reschedule…
                          </button>
                        </article>
                      )
                    })
                  ) : (
                    <div className="empty-unscheduled-note">
                      <span className="fit-good">✓ All tasks scheduled</span>
                      <p>Every task in your list has a confirmed slot within the 7-day horizon.</p>
                    </div>
                  )}
                </div>
              </div>
            </aside>
          </div>
        </main>
      )}

      {/* Modal Dialog for Mark Busy Time */}
      {isBusyModalOpen ? (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="busy-modal-title">
          <div className="modal-card">
            <h3 id="busy-modal-title">Mark busy time block</h3>
            <p className="modal-description" style={{ fontSize: '13px', color: '#94a3b8', marginBottom: '14px' }}>
              Reserve time for external appointments or commitments. The scheduler will not place tasks during this time.
            </p>
            {error ? <div className="error-banner" role="alert" style={{ marginBottom: '14px' }}>{error}</div> : null}
            <form onSubmit={handleBusyBlockSubmit} className="form-stack">
              <label className="field-label">
                Date
                <input
                  type="date"
                  required
                  value={busyBlockForm.date}
                  onChange={(e) => setBusyBlockForm({ ...busyBlockForm, date: e.target.value })}
                />
              </label>
              <div className="two-fields">
                <label className="field-label">
                  From
                  <input
                    type="time"
                    required
                    value={busyBlockForm.start_time}
                    onChange={(e) => setBusyBlockForm({ ...busyBlockForm, start_time: e.target.value })}
                  />
                </label>
                <label className="field-label">
                  To
                  <input
                    type="time"
                    required
                    value={busyBlockForm.end_time}
                    onChange={(e) => setBusyBlockForm({ ...busyBlockForm, end_time: e.target.value })}
                  />
                </label>
              </div>
              <div className="modal-actions">
                <button
                  className="button button-primary"
                  type="submit"
                  disabled={Boolean(busy)}
                >
                  {busy === 'busy-block' ? 'Marking busy…' : 'Mark busy block'}
                </button>
                <button
                  className="button button-quiet"
                  type="button"
                  onClick={() => { setIsBusyModalOpen(false); setError(''); }}
                  disabled={Boolean(busy)}
                >
                  Cancel
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      {/* Modal Dialog for In-Place Task Editing */}
      {editingTask ? (
        <div className="modal-overlay" role="dialog" aria-modal="true" aria-labelledby="edit-task-title">
          <div className="modal-card">
            <div className="panel-heading">
              <div>
                <p className="eyebrow">TASK EDITING · ID #{editingTask.id}</p>
                <h2 id="edit-task-title">Edit Task</h2>
              </div>
              <button
                className="icon-button"
                type="button"
                aria-label="Close edit dialog"
                onClick={() => { setEditingTask(null); setError(''); }}
                disabled={Boolean(busy)}
              >
                ×
              </button>
            </div>

            {error ? <div className="error-banner" role="alert" style={{ marginTop: '12px' }}>{error}</div> : null}

            <form className="form-stack edit-task-form" onSubmit={handleEditTaskSubmit}>
              <label className="field-label">
                Task name
                <input
                  required
                  minLength={1}
                  maxLength={120}
                  value={editTaskForm.name}
                  onChange={(e) => setEditTaskForm({ ...editTaskForm, name: e.target.value })}
                  placeholder="e.g. Prepare project brief"
                />
              </label>
              <div className="two-fields">
                <label className="field-label">
                  Duration <span className="input-unit">minutes</span>
                  <input
                    type="number"
                    min="1"
                    step="15"
                    required
                    value={editTaskForm.duration}
                    onChange={(e) => setEditTaskForm({ ...editTaskForm, duration: e.target.value })}
                  />
                </label>
                <label className="field-label">
                  Deadline <span className="input-unit">optional</span>
                  <input
                    type="date"
                    value={editTaskForm.deadline}
                    onChange={(e) => setEditTaskForm({ ...editTaskForm, deadline: e.target.value })}
                  />
                </label>
              </div>
              <div className="two-fields">
                <label className="field-label">
                  Difficulty
                  <output>{editTaskForm.difficulty}/5</output>
                  <input
                    type="range"
                    min="1"
                    max="5"
                    value={editTaskForm.difficulty}
                    onChange={(e) => setEditTaskForm({ ...editTaskForm, difficulty: Number(e.target.value) })}
                  />
                </label>
                <label className="field-label">
                  Importance
                  <output>{editTaskForm.importance}/5</output>
                  <input
                    type="range"
                    min="1"
                    max="5"
                    value={editTaskForm.importance}
                    onChange={(e) => setEditTaskForm({ ...editTaskForm, importance: Number(e.target.value) })}
                  />
                </label>
              </div>
              <div className="modal-actions">
                <button
                  className="button button-primary"
                  type="submit"
                  disabled={Boolean(busy)}
                >
                  {busy === 'edit-task' ? 'Saving changes…' : 'Save changes'}
                </button>
                <button
                  className="button button-quiet"
                  type="button"
                  onClick={() => { setEditingTask(null); setError(''); }}
                  disabled={Boolean(busy)}
                >
                  Cancel
                </button>
              </div>
            </form>
          </div>
        </div>
      ) : null}

      <footer className="page-footer">
        <span>DAYPLAN · 7-DAY CHRONO-PLANNER</span>
        <span>Planning horizon: {horizonDays[0]?.date} to {horizonDays[6]?.date} (exactly 7 calendar dates)</span>
        <span>End of day {settings.end_of_day}</span>
      </footer>
    </div>
  )
}

export default App