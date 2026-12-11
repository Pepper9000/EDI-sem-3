import { useCallback, useEffect, useEffectEvent, useRef, useState } from 'react'
import { api, clearToken, getToken, setOnAuthError, setRefreshToken, setToken } from './services/api.js'
import { computeProductivityInsights } from './services/insights.js'
import { consolidateDeadlineWarnings } from './utils/deadlineWarnings.js'
import {
  nextThemePreference,
  persistThemePreference,
  readThemePreference,
  resolveTheme,
} from './utils/theme.js'
import { NavigationWheel } from './components/NavigationWheel'
import { Header } from './components/Header'
import { TodayPage } from './components/pages/TodayPage'
import { CalendarPage } from './components/pages/CalendarPage'
import { TasksPage } from './components/pages/TasksPage'
import { AvailabilityPage } from './components/pages/AvailabilityPage'
import { ReadinessPage } from './components/pages/ReadinessPage'
import { InsightsPage } from './components/pages/InsightsPage'
import { FeedbackPage } from './components/pages/FeedbackPage'
import { SettingsPage } from './components/pages/SettingsPage'
import { HomePage } from './components/pages/HomePage'
import dayplanLogo from './assets/dayplan-logo.png'
import { CursorAuraLayer } from './components/editorial/CursorAuraLayer'
import { WorkspaceAccentSVG } from './components/editorial/ArtworkOrnaments'
import { RecurrenceFields } from './components/RecurrenceFields'
import { ModalDialog } from './components/ModalDialog'
import { buildPathForPage, parseAppLocation } from './utils/navigation.js'
import {
  EMPTY_WEARABLE_DRAFT,
  normalizeWearableResponse,
  validateWearableDraft,
  wearableSnapshotToDraft,
} from './utils/wearable.js'


const defaultSettings = {
  start_of_day: '06:00',
  end_of_day: '22:00',
  continuous_work_minutes: 90,
  recovery_break_minutes: 15,
  email_reminders: false,
  timezone: 'UTC',
}
const defaultRecurrence = {
  frequency: 'daily',
  interval_value: 1,
  interval_unit: 'days',
  weekdays: [],
  end_condition: 'never',
  end_date: null,
  max_occurrences: null,
}
const pageLoadedAt = new Date()
const pageDate = new Date(pageLoadedAt.getTime() - pageLoadedAt.getTimezoneOffset() * 60_000).toISOString().slice(0, 10)
const defaultTaskForm = {
  name: '',
  difficulty: 3,
  duration: 60,
  importance: 3,
  task_mode: 'active',
  deadline: pageDate,
  notes: '',
  repeat_enabled: false,
  recurrence: defaultRecurrence,
}
const pageLoadedHour = pageLoadedAt.getHours()
const defaultAvailabilityForm = { date: pageDate, start_time: '09:00', end_time: '12:00' }
const defaultWeeklyForm = { start_time: '09:00', end_time: '12:00' }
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
const timeToMinutes = (str = '00:00') => {
  const [h, m] = str.split(':').map(Number)
  return h * 60 + m
}
const minutesToTime = (minutes = 0) => {
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`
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

const DEFAULT_GRID_START_HOUR = 6
const DEFAULT_GRID_END_HOUR = 23
const PIXELS_PER_MINUTE = 1

function syncBrowserUrl(targetPath, replace = false) {
  if (typeof window === 'undefined' || !window.history) return
  const current = `${window.location.pathname}${window.location.search}`
  if (current === targetPath && !window.location.hash) return
  const method = replace ? 'replaceState' : 'pushState'
  window.history[method](null, '', targetPath)
}

function App() {
  const [initialRoute] = useState(() => (
    typeof window !== 'undefined'
      ? parseAppLocation(window.location.pathname, window.location.search, window.location.hash)
      : { view: 'overview', page: 'today', subTab: 'active' }
  ))
  const [activePage, setActivePage] = useState(initialRoute.page)
  const [taskHistory, setTaskHistory] = useState([])
  const [historyLoading, setHistoryLoading] = useState(false)
  const [themePreference, setThemePreference] = useState(readThemePreference)
  const [systemPrefersDark, setSystemPrefersDark] = useState(() => (
    typeof window !== 'undefined'
    && typeof window.matchMedia === 'function'
    && window.matchMedia('(prefers-color-scheme: dark)').matches
  ))
  const theme = resolveTheme(themePreference, systemPrefersDark)

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    persistThemePreference(themePreference)
  }, [theme, themePreference])

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined
    const preference = window.matchMedia('(prefers-color-scheme: dark)')
    const updateSystemTheme = (event) => setSystemPrefersDark(event.matches)
    if (typeof preference.addEventListener === 'function') {
      preference.addEventListener('change', updateSystemTheme)
      return () => preference.removeEventListener('change', updateSystemTheme)
    }
    preference.addListener(updateSystemTheme)
    return () => preference.removeListener(updateSystemTheme)
  }, [])

  const handleToggleTheme = () => {
    setThemePreference(nextThemePreference(theme))
  }
  const [motionReduced, setMotionReduced] = useState(() => {
    try {
      return typeof localStorage !== 'undefined' && localStorage.getItem('dayplan_motion') === 'reduced'
    } catch {
      return false
    }
  })

  useEffect(() => {
    document.documentElement.classList.toggle('reduced-motion', motionReduced)
    try {
      if (typeof localStorage !== 'undefined') {
        localStorage.setItem('dayplan_motion', motionReduced ? 'reduced' : 'on')
      }
    } catch {}
  }, [motionReduced])

  const handleToggleMotion = () => {
    setMotionReduced((prev) => !prev)
  }

  const [publicView, setPublicView] = useState(initialRoute.view === 'overview' ? 'home' : 'auth')
  const [showingOverview, setShowingOverview] = useState(initialRoute.view === 'overview')
  const publicViewRef = useRef(publicView)
  const showingOverviewRef = useRef(showingOverview)
  useEffect(() => {
    publicViewRef.current = publicView
    showingOverviewRef.current = showingOverview
  }, [publicView, showingOverview])
  const [tasksSubTab, setTasksSubTab] = useState(initialRoute.subTab)
  const navigateToPage = useCallback((pageId) => {
    setShowingOverview(false)
    if (pageId === 'history') {
      setTasksSubTab('history')
      setActivePage('tasks')
      syncBrowserUrl('/tasks?tab=history')
      return
    }
    if (pageId === 'help') {
      setActivePage('today')
      syncBrowserUrl('/today')
      return
    }
    if (pageId === 'tasks') {
      setActivePage('tasks')
      syncBrowserUrl(buildPathForPage('tasks', tasksSubTab))
      return
    }
    setActivePage(pageId)
    syncBrowserUrl(buildPathForPage(pageId))
  }, [tasksSubTab])

  const handleTasksSubTabChange = useCallback((nextTab) => {
    setTasksSubTab(nextTab)
    if (activePage === 'tasks' && !showingOverview) {
      syncBrowserUrl(buildPathForPage('tasks', nextTab), true)
    }
  }, [activePage, showingOverview])
  const [tasks, setTasks] = useState([])
  const [availability, setAvailability] = useState([])
  const [feedback, setFeedback] = useState([])
  const [scheduleData, setScheduleData] = useState(null)
  const [selectedDate] = useState(pageDate)
  const [biologicalState, setBiologicalState] = useState(null)
const GOOGLE_CALENDAR_REASON_MESSAGES = {
  access_denied: 'Google Calendar permission was declined.',
  expired_state: 'Your Google Calendar authorization session expired. Please try again.',
  reused_state: 'This authorization request was already completed or invalid. Please start again.',
  invalid_state: 'Invalid Google Calendar authorization state. Please try again.',
  email_mismatch: 'The selected Google account email does not match your DayPlan account email.',
  missing_scope: 'Required read-only Google Calendar Events & Tasks permissions were not granted.',
  token_exchange_failed: 'Google authorization code exchange failed. Please try again.',
  refresh_token_missing: 'Google did not issue offline calendar access. Please try connecting again.',
  missing_config: 'Google Calendar OAuth is not configured on the backend server.',
  network_error: 'Could not reach Google while finishing the connection.',
  missing_user_email: 'Your DayPlan account needs a matching email address before connecting.',
}

function readInitialGoogleCalendarNotice() {
  if (typeof window === 'undefined') return null
  const params = new URLSearchParams(window.location.search)
  const outcome = params.get('google_calendar')
  if (!outcome) return null
  if (outcome === 'connected') {
    return { type: 'success', text: 'Google Calendar connected cleanly.' }
  }
  const reason = params.get('reason') || ''
  return {
    type: 'error',
    text: GOOGLE_CALENDAR_REASON_MESSAGES[reason] || 'Could not complete Google Calendar connection.',
  }
}

  const [wearableData, setWearableData] = useState(null)
  const [wearableDraft, setWearableDraft] = useState(EMPTY_WEARABLE_DRAFT)
  const [googleCalendarStatus, setGoogleCalendarStatus] = useState(null)
  const [googleCalendarNotice, setGoogleCalendarNotice] = useState(() => readInitialGoogleCalendarNotice())
  const gcalSyncInFlightRef = useRef(null)
  const gcalWorkspaceSyncedUserRef = useRef(null)
  const [settings, setSettings] = useState(defaultSettings)
  const [settingsDraft, setSettingsDraft] = useState(defaultSettings)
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
  const [mlStatusState, setMlStatusState] = useState(null)
  const [mlEvaluationState, setMlEvaluationState] = useState(null)
  const [readinessData, setReadinessData] = useState(null)
  const [initialSleep] = useState(() => getDefaultSleepInterval(pageDate))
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
  const [editingSeries, setEditingSeries] = useState(false)
  const [recurrencePrompt, setRecurrencePrompt] = useState(null)
  const [rescheduleForm, setRescheduleForm] = useState({ date: pageDate, start_time: '09:00' })
  const [draggedTask, setDraggedTask] = useState(null)
  const [dragOverDate, setDragOverDate] = useState(null)
  const [isTrashOver, setIsTrashOver] = useState(false)
  const [trashFeedback, setTrashFeedback] = useState(null)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [statusMessage, setStatusMessage] = useState('Loading seven-day plan…')

  const refreshDashboard = async () => {
    setHistoryLoading(true)
    try {
      const [taskData, schedule, windows, blocks, energy, bio, wearableRes, gcalStatusRes, feedbackData, settingData, insightsData, readinessRes, historyRes, mlStatusRes, mlEvalRes] = await Promise.all([
      api.getTasks(), api.getSchedule(), api.getAvailability(), api.getTimeBlocks().catch(() => []), api.getEnergy(),
      api.getBiologicalState(), api.getWearableData().catch(() => null), api.getGoogleCalendarStatus().catch(() => null), api.getFeedback(), api.getSettings(),
      api.getProductivityInsights().catch(() => null),
      api.getReadiness().catch(() => null),
      api.getTaskHistory().catch(() => ({ history: [] })),
      api.getMlStatus().then((data) => ({ data, error: null })).catch((err) => ({ data: null, error: err?.message || 'Unable to load ML model status.' })),
      api.getMlEvaluation().then((data) => ({ data, error: null })).catch((err) => ({ data: null, error: err?.message || 'Unable to load ML evaluation.' })),
    ])
    setTasks(taskData)
    setTaskHistory(historyRes?.history || [])
    setScheduleData(schedule)
    setAvailability(windows)
    setTimeBlocks(blocks || [])
    setBiologicalState({ ...bio, current_energy: energy.energy, manual_energy: energy.energy })
    const normalizedWearable = normalizeWearableResponse(wearableRes)
    setWearableData(normalizedWearable)
    setWearableDraft(wearableSnapshotToDraft(normalizedWearable))
    setGoogleCalendarStatus(gcalStatusRes)
    setFeedback(feedbackData)
    const nextSettings = {
      start_of_day: settingData.start_of_day || defaultSettings.start_of_day,
      end_of_day: settingData.end_of_day || defaultSettings.end_of_day,
      continuous_work_minutes: settingData.continuous_work_minutes ?? defaultSettings.continuous_work_minutes,
      recovery_break_minutes: settingData.recovery_break_minutes ?? defaultSettings.recovery_break_minutes,
      email_reminders: settingData.email_reminders ?? false,
      timezone: settingData.timezone || 'UTC',
    }
    setSettings(nextSettings)
    setSettingsDraft(nextSettings)
    setInsights(insightsData)
    setMlStatusState(mlStatusRes)
    setMlEvaluationState(mlEvalRes)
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
    return schedule
    } finally {
      setHistoryLoading(false)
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

  const clearSensitiveState = useCallback((statusMsg = '') => {
    clearToken()
    setCurrentUser(null)
    setTasks([])
    setTaskHistory([])
    setAvailability([])
    setTimeBlocks([])
    setFeedback([])
    setScheduleData(null)
    setBiologicalState(null)
    setWearableData(null)
    setWearableDraft(EMPTY_WEARABLE_DRAFT)
    setGoogleCalendarStatus(null)
    setGoogleCalendarNotice(null)
    gcalSyncInFlightRef.current = null
    gcalWorkspaceSyncedUserRef.current = null
    setInsights(null)
    setMlStatusState(null)
    setMlEvaluationState(null)
    setReadinessData(null)
    setSettings(defaultSettings)
    setSettingsDraft(defaultSettings)
    setTaskForm(defaultTaskForm)
    setAvailabilityForm(defaultAvailabilityForm)
    setWeeklyForm(defaultWeeklyForm)
    setActivePage('today')
    setTasksSubTab('active')
    setBusyBlockForm({ date: pageDate, start_time: '12:00', end_time: '13:00' })
    setSelectedBusyWeekdays(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'])
    setSelectedWeekdays(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday'])
    setIsBusyModalOpen(false)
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
    setReadinessForm({
      date: pageDate,
      energy: 3,
      sleep_hours: '',
      sleep_quality: '',
      sleep_start: initialSleep.sleep_start,
      sleep_end: initialSleep.sleep_end,
    })
    setSelectedTaskDetails(null)
    setEditingTask(null)
    setEditTaskForm(defaultTaskForm)
    setEditingSeries(false)
    setRecurrencePrompt(null)
    setRescheduleForm({ date: pageDate, start_time: '09:00' })
    setDraggedTask(null)
    setDragOverDate(null)
    setIsTrashOver(false)
    setTrashFeedback(null)
    setBusy('')
    setError('')
    setAuthError('')
    if (statusMsg) {
      setStatusMessage(statusMsg)
    }
  }, [initialSleep.sleep_start, initialSleep.sleep_end])

  useEffect(() => {
    setOnAuthError(() => {
      const wasOnOverview = showingOverviewRef.current && publicViewRef.current === 'home'
      clearSensitiveState('Session expired. Please sign in again.')
      if (wasOnOverview) {
        setShowingOverview(true)
        setPublicView('home')
      } else {
        setShowingOverview(false)
        setPublicView('auth')
      }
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
        clearSensitiveState()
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
  }, [clearSensitiveState])

  useEffect(() => {
    const handlePopState = () => {
      const route = parseAppLocation(window.location.pathname, window.location.search, window.location.hash)
      if (route.view === 'overview') {
        setShowingOverview(true)
        setPublicView('home')
        return
      }
      if (route.view === 'auth') {
        setShowingOverview(false)
        setPublicView('auth')
        return
      }
      setActivePage(route.page)
      setTasksSubTab(route.subTab)
      setShowingOverview(false)
      setPublicView('auth')
    }

    window.addEventListener('popstate', handlePopState)
    return () => window.removeEventListener('popstate', handlePopState)
  }, [])

  useEffect(() => {
    if (currentUser) {
      const loadId = window.setTimeout(loadDashboard, 0)
      return () => window.clearTimeout(loadId)
    }
  }, [currentUser])

  useEffect(() => {
    if (authLoading || typeof window === 'undefined') return
    const params = new URLSearchParams(window.location.search)
    if (!params.has('google_calendar') && !params.has('reason')) return
    params.delete('google_calendar')
    params.delete('reason')
    const cleanQuery = params.toString()
    const cleanUrl = `${window.location.pathname}${cleanQuery ? `?${cleanQuery}` : ''}${window.location.hash || ''}`
    window.history.replaceState({}, '', cleanUrl)
  }, [authLoading])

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
      const intendedRoute = typeof window !== 'undefined'
        ? parseAppLocation(window.location.pathname, window.location.search, window.location.hash)
        : { view: 'overview', page: 'today', subTab: 'active' }
      clearSensitiveState()
      setToken(result.access_token)
      if (result.refresh_token) {
        setRefreshToken(result.refresh_token)
      }
      if (intendedRoute.view === 'workspace') {
        setActivePage(intendedRoute.page)
        setTasksSubTab(intendedRoute.subTab)
        setShowingOverview(false)
      } else {
        setActivePage('today')
        setTasksSubTab('active')
        setShowingOverview(false)
        syncBrowserUrl('/today')
      }
      setCurrentUser(result.user)
      setAuthForm({ username: '', password: '', email: '' })
      setStatusMessage(authMode === 'login' ? `Welcome back, ${result.user.username}!` : `Account created. Welcome, ${result.user.username}!`)
    } catch (err) {
      setAuthError(err.message || 'Authentication failed.')
    } finally {
      setAuthSubmitting(false)
    }
  }

  const handleLogout = async () => {
    try {
      await api.logout().catch(() => {})
    } finally {
      clearSensitiveState('Signed out successfully.')
      setShowingOverview(false)
      setPublicView('auth')
      setAuthMode('login')
      syncBrowserUrl('/', true)
    }
  }

  const handleProfilePictureSave = async (imageData) => {
    setBusy('avatar')
    setError('')
    try {
      const updatedUser = await api.updateProfilePicture(imageData)
      setCurrentUser(updatedUser)
      setStatusMessage('Profile picture updated.')
      return updatedUser
    } catch (actionError) {
      setError(actionError.message || 'Could not save profile picture.')
      setStatusMessage('That action could not be completed.')
      throw actionError
    } finally {
      setBusy('')
    }
  }

  const handleProfilePictureRemove = async () => {
    await runAction('avatar', async () => {
      const updatedUser = await api.deleteProfilePicture()
      setCurrentUser(updatedUser)
      setStatusMessage('Profile picture removed.')
    })
  }

  const handleConnectGoogleCalendar = async () => {
    setBusy('google_calendar')
    setError('')
    setGoogleCalendarNotice(null)
    try {
      const origin = typeof window !== 'undefined' ? window.location.origin : null
      const result = await api.startGoogleCalendarAuth(origin)
      if (!result?.authorization_url) {
        throw new Error('Could not initialize Google Calendar authorization.')
      }
      window.location.assign(result.authorization_url)
    } catch (actionError) {
      const msg = actionError.message || 'Could not start Google Calendar connection.'
      setGoogleCalendarNotice({ type: 'error', text: msg })
      setError(msg)
      setBusy('')
    }
  }

  const executeGoogleCalendarSync = useCallback(async ({ force = false, quiet = false } = {}) => {
    if (gcalSyncInFlightRef.current) {
      if (!force) return null
      await gcalSyncInFlightRef.current.catch(() => null)
    }
    if (!quiet) {
      setBusy('google_calendar_sync')
      setError('')
      setGoogleCalendarNotice(null)
    }
    const runSync = async () => {
      try {
        const syncRes = await api.syncGoogleCalendar({ force })
        setGoogleCalendarStatus(syncRes)
        if (syncRes?.synced) {
          const [nextTasks, nextHistory, nextSchedule, nextBlocks] = await Promise.all([
            api.getTasks().catch(() => null),
            api.getTaskHistory().catch(() => null),
            api.getSchedule(),
            api.getTimeBlocks().catch(() => null),
          ])
          if (nextTasks) setTasks(nextTasks)
          if (nextHistory?.history) setTaskHistory(nextHistory.history)
          setScheduleData(nextSchedule)
          if (nextBlocks) setTimeBlocks(nextBlocks)
        }
        if (!quiet) {
          if (syncRes?.last_sync_status === 'error' && syncRes?.last_sync_error) {
            setGoogleCalendarNotice({ type: 'error', text: syncRes.last_sync_error })
          } else if (syncRes?.synced) {
            const intervalCount = syncRes.synced_intervals_count ?? syncRes.busy_interval_count ?? 0
            const taskCount = syncRes.synced_tasks_count ?? syncRes.imported_tasks_count ?? 0
            setGoogleCalendarNotice({
              type: 'success',
              text: `Synced ${intervalCount} busy event${intervalCount === 1 ? '' : 's'} and ${taskCount} Google task${taskCount === 1 ? '' : 's'} for the next 30 days.`,
            })
            setStatusMessage('Google Calendar & Tasks synced.')
          }
        }
        return syncRes
      } catch (syncError) {
        if (!quiet) {
          const isMissingSyncRoute = syncError?.status === 404 || syncError?.message === 'Not Found'
          const msg = isMissingSyncRoute
            ? 'Google sync route (/auth/google-calendar/sync) returned HTTP 404. Restart the backend API server so the latest routes are loaded.'
            : (syncError.message || 'Could not sync Google Calendar.')
          setGoogleCalendarNotice({ type: 'error', text: msg })
          setError(msg)
        }
        return null
      } finally {
        if (!quiet) {
          setBusy('')
        }
      }
    }
    const pendingPromise = runSync()
    gcalSyncInFlightRef.current = pendingPromise
    try {
      return await pendingPromise
    } finally {
      if (gcalSyncInFlightRef.current === pendingPromise) {
        gcalSyncInFlightRef.current = null
      }
    }
  }, [])

  const runBackgroundGoogleSync = useEffectEvent(() => {
    void executeGoogleCalendarSync({ force: false, quiet: true })
  })

  const isGoogleCalendarConnected = Boolean(currentUser && googleCalendarStatus?.connected)
  const activeUserId = currentUser?.id ?? null
  useEffect(() => {
    if (!isGoogleCalendarConnected || !activeUserId) return undefined
    if (gcalWorkspaceSyncedUserRef.current !== activeUserId) {
      gcalWorkspaceSyncedUserRef.current = activeUserId
      runBackgroundGoogleSync()
    }
    const intervalId = window.setInterval(() => {
      runBackgroundGoogleSync()
    }, 10 * 60 * 1000)
    return () => window.clearInterval(intervalId)
  }, [isGoogleCalendarConnected, activeUserId])

  const handleDisconnectGoogleCalendar = async () => {
    setGoogleCalendarNotice(null)
    await runAction('google_calendar', async () => {
      const updatedStatus = await api.disconnectGoogleCalendar()
      setGoogleCalendarStatus(updatedStatus)
      const [nextTasks, nextHistory, nextSchedule, nextBlocks] = await Promise.all([
        api.getTasks().catch(() => null),
        api.getTaskHistory().catch(() => null),
        api.getSchedule(),
        api.getTimeBlocks().catch(() => null),
      ])
      if (nextTasks) setTasks(nextTasks)
      if (nextHistory?.history) setTaskHistory(nextHistory.history)
      setScheduleData(nextSchedule)
      if (nextBlocks) setTimeBlocks(nextBlocks)
      setGoogleCalendarNotice({ type: 'success', text: 'Google Calendar disconnected.' })
      setStatusMessage('Google Calendar disconnected.')
    })
  }

  const handleSyncGoogleCalendarNow = async () => {
    await executeGoogleCalendarSync({ force: true, quiet: false })
  }

  const runAction = async (key, action) => {
    setBusy(key)
    setError('')
    try {
      const result = await action()
      return { success: true, result }
    } catch (actionError) {
      setError(actionError.message)
      setStatusMessage('That action could not be completed.')
      return { success: false, error: actionError.message }
    } finally {
      setBusy('')
    }
  }

  const handleTaskSubmit = async (event) => {
    event.preventDefault()
    const dur = Number(taskForm.duration)
    if (!Number.isFinite(dur) || dur <= 0) {
      setError('Duration must be greater than 0 minutes.')
      return
    }
    if (taskForm.deadline && taskForm.deadline < pageDate) {
      setError('Task deadline cannot be in the past.')
      return
    }
    if (taskForm.notes && taskForm.notes.length > 500) {
      setError('Task notes must not exceed 500 characters.')
      return
    }
    await runAction('task', async () => {
      const payload = {
        ...taskForm,
        duration: Number(taskForm.duration),
        deadline: taskForm.deadline || null,
        notes: taskForm.notes ? taskForm.notes.trim() : null,
        recurrence: taskForm.repeat_enabled
          ? {
              ...taskForm.recurrence,
              end_date: taskForm.recurrence.end_condition === 'date'
                ? taskForm.recurrence.end_date || null
                : null,
              max_occurrences: taskForm.recurrence.end_condition === 'count'
                ? Number(taskForm.recurrence.max_occurrences)
                : null,
            }
          : null,
      }
      delete payload.repeat_enabled
      const result = await api.createTask(payload)
      setTaskForm(defaultTaskForm)
      setStatusMessage(result.message)
      await refreshDashboard()
    })
  }

  const openEditTask = (task, editSeries = false) => {
    setEditingTask(task)
    setEditingSeries(editSeries)
    setEditTaskForm({
      name: task.name,
      difficulty: task.difficulty,
      duration: task.duration,
      importance: task.importance,
      task_mode: task.task_mode || 'active',
      deadline: editSeries && task.series_id
        ? task.recurrence_first_deadline || ''
        : task.deadline || '',
      notes: task.notes || '',
      repeat_enabled: editSeries && Boolean(task.series_id),
      recurrence: task.recurrence || defaultRecurrence,
    })
    setError('')
  }

  const handleOpenEdit = (task) => {
    if (task.series_id) {
      setRecurrencePrompt({ task, action: 'edit' })
      return
    }
    openEditTask(task)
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
    if (editTaskForm.deadline && editTaskForm.deadline < pageDate) {
      setError('Task deadline cannot be in the past.')
      return
    }
    if (editTaskForm.notes && editTaskForm.notes.length > 500) {
      setError('Task notes must not exceed 500 characters.')
      return
    }

    await runAction('edit-task', async () => {
      const payload = {
        name: trimmedName,
        difficulty: Number(editTaskForm.difficulty),
        duration: dur,
        importance: Number(editTaskForm.importance),
        task_mode: editTaskForm.task_mode || 'active',
        deadline: editTaskForm.deadline || null,
        notes: editTaskForm.notes ? editTaskForm.notes.trim() : null,
        recurrence: editingSeries || editTaskForm.repeat_enabled
          ? {
              ...editTaskForm.recurrence,
              end_date: editTaskForm.recurrence.end_condition === 'date'
                ? editTaskForm.recurrence.end_date || null
                : null,
              max_occurrences: editTaskForm.recurrence.end_condition === 'count'
                ? Number(editTaskForm.recurrence.max_occurrences)
                : null,
            }
          : null,
      }
      const result = editingSeries
        ? await api.updateTaskSeries(editingTask.id, payload)
        : await api.updateTask(editingTask.id, payload)
      const freshSchedule = await refreshDashboard()
      if (selectedTaskDetails && (selectedTaskDetails.task_id === editingTask.id || selectedTaskDetails.id === editingTask.id)) {
        const freshScheduled = (freshSchedule?.days || [])
          .flatMap((d) => d.schedule || [])
          .find((e) => e.type === 'task' && e.task_id === editingTask.id)
        const freshUnplaced = (freshSchedule?.unscheduled_tasks || [])
          .find((e) => e.task_id === editingTask.id)
        const freshItem = freshScheduled || freshUnplaced
        setSelectedTaskDetails((prev) => ({
          ...prev,
          ...(freshItem || {}),
          task: freshItem?.task || result.task?.name || payload.name,
          name: result.task?.name || payload.name,
          duration: freshItem?.duration ?? payload.duration,
          difficulty: payload.difficulty,
          importance: payload.importance,
          task_mode: payload.task_mode,
          deadline: payload.deadline,
        }))
      }
      setEditingTask(null)
      setEditingSeries(false)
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
        if (completed) {
          setSelectedTaskDetails(null)
        } else {
          setSelectedTaskDetails((prev) => ({
            ...prev,
            completed: result.task?.completed ?? completed,
          }))
        }
      }
      setStatusMessage(result.message || (completed ? 'Task completed.' : 'Task reopened.'))
    })
  }

  const deleteTask = async (task, deleteSeries = false, fromCalendar = false) => {
    await runAction(`delete-task-${task.id}`, async () => {
      try {
        const result = deleteSeries
          ? await api.deleteTaskSeries(task.id)
          : await api.deleteTask(task.id)
        if (selectedTaskDetails?.task_id === task.id) {
          setSelectedTaskDetails(null)
        }
        setRecurrencePrompt(null)
        if (fromCalendar) {
          setTrashFeedback('success')
          setTimeout(() => setTrashFeedback(null), 2500)
        }
        setStatusMessage(result.message)
        await refreshDashboard()
      } catch (deleteError) {
        if (fromCalendar) {
          setTrashFeedback('error')
          setTimeout(() => setTrashFeedback(null), 3000)
        }
        throw deleteError
      }
    })
  }

  const handleTaskDelete = async (task) => {
    if (task.series_id) {
      setRecurrencePrompt({ task, action: 'delete' })
      return
    }
    if (!window.confirm(`Remove “${task.name}” from your task list?`)) return
    await deleteTask(task)
  }

  const handleRecurrenceScope = (applyToSeries) => {
    const prompt = recurrencePrompt
    if (!prompt) return
    setRecurrencePrompt(null)
    if (prompt.action === 'edit') {
      openEditTask(prompt.task, applyToSeries)
    } else {
      void deleteTask(prompt.task, applyToSeries, prompt.fromCalendar)
    }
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
      if (selectedTaskDetails) {
        const tid = selectedTaskDetails.task_id || selectedTaskDetails.id
        const freshScheduled = (result?.days || [])
          .flatMap((d) => d.schedule || [])
          .find((e) => e.type === 'task' && e.task_id === tid)
        const freshUnplaced = (result?.unscheduled_tasks || [])
          .find((e) => e.task_id === tid)
        const freshItem = freshScheduled || freshUnplaced
        if (freshItem) {
          setSelectedTaskDetails((prev) => ({ ...prev, ...freshItem }))
        }
      }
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


  const handleSettingsSubmit = async (event) => {
    event.preventDefault()
    if (settingsDraft.start_of_day < '00:00' || settingsDraft.start_of_day > '16:59') {
      setError('Choose a start-of-day time between 00:00 and 16:59.')
      return
    }
    if (settingsDraft.end_of_day < '17:00' || settingsDraft.end_of_day > '23:59') {
      setError('Choose an end-of-day time between 17:00 and 23:59.')
      return
    }
    if (settingsDraft.start_of_day >= settingsDraft.end_of_day) {
      setError('Start of day must be earlier than the planning cutoff.')
      return
    }
    if (
      settingsDraft.continuous_work_minutes < 30
      || settingsDraft.continuous_work_minutes > 240
      || settingsDraft.recovery_break_minutes < 5
      || settingsDraft.recovery_break_minutes > 60
    ) {
      setError('Continuous work must be 30–240 minutes and recovery breaks must be 5–60 minutes.')
      return
    }
    await runAction('settings', async () => {
      const result = await api.updateSettings(settingsDraft)
      const nextSettings = {
        start_of_day: result.start_of_day || defaultSettings.start_of_day,
        end_of_day: result.end_of_day,
        continuous_work_minutes: result.continuous_work_minutes,
        recovery_break_minutes: result.recovery_break_minutes,
        email_reminders: result.email_reminders ?? false,
        timezone: result.timezone || 'UTC',
      }
      setSettings(nextSettings)
      setSettingsDraft(nextSettings)
      setStatusMessage('Scheduling settings saved.')
      await refreshDashboard()
    })
  }

  const handleWearableSubmit = async (event) => {
    event.preventDefault()
    const validation = validateWearableDraft(wearableDraft)
    if (!validation.valid) {
      setError(validation.error)
      return
    }
    await runAction('wearable', async () => {
      await api.saveWearableData(validation.payload)
      await refreshDashboard()
      setStatusMessage('Manual wearable snapshot saved.')
    })
  }

  const handleWearableClear = async () => {
    await runAction('wearable-clear', async () => {
      await api.clearWearableData()
      await refreshDashboard()
      setStatusMessage('Manual wearable snapshot cleared.')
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

      const matchedSlot = horizonDays
        .flatMap((day) => day.schedule || [])
        .find((item) => item.type === 'task' && item.task_id === selectedFeedbackTask.id)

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
        scheduled_start_time: matchedSlot?.start_time || null,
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
      const [updatedFeedback, updatedInsights, mlStatusRes, mlEvalRes] = await Promise.all([
        api.getFeedback(),
        api.getProductivityInsights().catch(() => null),
        api.getMlStatus().then((data) => ({ data, error: null })).catch((err) => ({ data: null, error: err?.message || 'Unable to load ML model status.' })),
        api.getMlEvaluation().then((data) => ({ data, error: null })).catch((err) => ({ data: null, error: err?.message || 'Unable to load ML evaluation.' })),
      ])
      setFeedback(updatedFeedback)
      setInsights(updatedInsights)
      setMlStatusState(mlStatusRes)
      setMlEvaluationState(mlEvalRes)
    })
  }

  // Exactly seven consecutive days in horizon
  const horizonDays = scheduleData?.days && scheduleData.days.length === 7
    ? scheduleData.days
    : computeFallbackHorizon(pageDate)

  const selectedDay = horizonDays.find((d) => d.date === selectedDate) || horizonDays[0]
  const activeDate = selectedDay.date
  const activeIsToday = selectedDay.is_today


  // Availability windows and busy blocks on the selected date

  // Weekly availability preview across 7-day horizon


  // Collect authoritative unscheduled tasks list across horizon
  const activeTasks = tasks.filter((t) => !t.completed)

  const scheduledTaskIds = new Set(
    horizonDays.flatMap((d) => (d.schedule || []).filter((e) => e.type === 'task').map((e) => e.task_id))
  )
  const unscheduledTasksList = Array.isArray(scheduleData?.unscheduled_tasks)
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

  const deadlineWarnings = consolidateDeadlineWarnings(scheduleData, tasks)

  const activeInsights = insights || computeProductivityInsights(feedback)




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
  const handleExplicitReschedule = async (event, explicitParams = null) => {
    if (event && typeof event.preventDefault === 'function') {
      event.preventDefault()
    }
    const taskId = explicitParams?.taskId ?? selectedTaskDetails?.task_id
    const targetDate = explicitParams?.date ?? rescheduleForm.date
    const targetStartTime = explicitParams?.start_time ?? rescheduleForm.start_time
    if (!taskId) return
    return runAction('reschedule', async () => {
      const result = await api.rescheduleTask(taskId, {
        date: targetDate,
        start_time: targetStartTime,
        ...(explicitParams?.move_scope === 'section' ? {
          move_scope: 'section',
          section_index: explicitParams.section_index,
          source_date: explicitParams.source_date,
          source_start_time: explicitParams.source_start_time,
        } : {}),
      })
      setStatusMessage(result.message)
      setSelectedTaskDetails(null)
      await refreshDashboard()
    })
  }

  const handleUnlockTaskPlacement = async (taskId) => {
    await runAction('reschedule', async () => {
      const result = await api.unlockTaskPlacement(taskId)
      setSelectedTaskDetails(null)
      setStatusMessage(result.message)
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

    const task = tasks.find((item) => item.id === taskToDelete.task_id)
    if (task?.series_id) {
      setRecurrencePrompt({ task, action: 'delete', fromCalendar: true })
      return
    }

    const taskName = task?.name || taskToDelete.task || 'this task'
    const confirmed = window.confirm(`Remove “${taskName}” from your task list?`)
    if (!confirmed) {
      return
    }

    await deleteTask(task || { id: taskToDelete.task_id }, false, true)
  }

  const handleDragLeave = () => {
    setDragOverDate(null)
  }

  const startOfDayMinutes = timeToMinutes(settings.start_of_day || defaultSettings.start_of_day)
  const cutoffMinutes = timeToMinutes(settings.end_of_day || defaultSettings.end_of_day)
  const calendarGridStartHour = Math.min(DEFAULT_GRID_START_HOUR, Math.floor(startOfDayMinutes / 60))
  const calendarGridEndHour = Math.max(DEFAULT_GRID_END_HOUR, Math.ceil(cutoffMinutes / 60))
  const calendarGridHeight = (calendarGridEndHour - calendarGridStartHour) * 60 * PIXELS_PER_MINUTE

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
    const minuteFromGridStart = Math.min(calendarGridHeight, offsetY)
    const rawMinutes = calendarGridStartHour * 60 + minuteFromGridStart
    // 15-minute snap
    const snappedMinutes = Math.floor(rawMinutes / 15) * 15
    const duration = taskToMove.total_duration || taskToMove.duration || 60
    const continuousLimit = Number(settings.continuous_work_minutes) || 90
    const recoveryBreak = Number(settings.recovery_break_minutes) || 15
    const elapsedDuration = duration + Math.max(0, Math.ceil(duration / continuousLimit) - 1) * recoveryBreak
    const maxStart = Math.min(cutoffMinutes, calendarGridEndHour * 60) - elapsedDuration
    const clampedMinutes = Math.max(startOfDayMinutes, Math.min(snappedMinutes, maxStart))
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

  const startOfDayTop = (startOfDayMinutes - calendarGridStartHour * 60) * PIXELS_PER_MINUTE
  const cutoffTop = (cutoffMinutes - calendarGridStartHour * 60) * PIXELS_PER_MINUTE

  if (authLoading) {
    return (
      <div className="app-shell" style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', minHeight: '100vh' }}>
        <div style={{ color: 'var(--muted)', fontSize: '13px' }}>Loading session…</div>
      </div>
    )
  }

  if (!currentUser) {
    if (publicView === 'home') {
      return (
        <HomePage
          theme={theme}
          onToggleTheme={handleToggleTheme}
          motionReduced={motionReduced}
          onToggleMotion={handleToggleMotion}
          isAuthenticated={false}
          onEnterWorkspace={() => {
            setShowingOverview(false)
            setPublicView('auth')
          }}
        />
      )
    }

    return (
      <div className="auth-shell poster-grid-bg">
        <CursorAuraLayer motionReduced={motionReduced} />
        <div className="auth-card editorial-auth-card">
          <div className="auth-top-utility">
            <button
              type="button"
              className="link-button auth-overview-back"
              onClick={() => {
                setPublicView('home')
                setShowingOverview(true)
                syncBrowserUrl('/')
              }}
            >
              ← Editorial Overview
            </button>
            <button
              type="button"
              className="editorial-icon-btn"
              onClick={handleToggleTheme}
              aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            >
              {theme === 'dark' ? '☀' : '☾'}
            </button>
          </div>
          <div className="auth-brand">
            <img src={dayplanLogo} alt="" className="brand-logo-img" width="30" height="30" />
            <span className="brand-text">DayPlan<span className="brand-period">.</span></span>
          </div>

          <div className="auth-header">
            <span className="eyebrow" style={{ display: 'block', textAlign: 'center', marginBottom: '4px' }}>DAYPLAN ACCESS</span>
            <h1>{authMode === 'login' ? 'Sign in to DayPlan' : 'Create an Account'}</h1>
            <p className="heading-copy">
              {authMode === 'login'
                ? 'Access your personal schedule and daily flow.'
                : 'Start planning with your own isolated workspace.'}
            </p>
          </div>

          {authError && (
            <div className="error-banner" role="alert" style={{ marginBottom: '16px' }}>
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
              style={{ marginTop: '8px' }}
              disabled={authSubmitting}
            >
              {authSubmitting
                ? 'Please wait…'
                : authMode === 'login'
                  ? 'Sign In'
                  : 'Create Account'}
            </button>
          </form>

          <div className="auth-switch-footer">
            {authMode === 'login' ? (
              <span>
                Don’t have an account?{' '}
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    setAuthMode('register')
                    setAuthError('')
                  }}
                >
                  Create one
                </button>
              </span>
            ) : (
              <span>
                Already have an account?{' '}
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    setAuthMode('login')
                    setAuthError('')
                  }}
                >
                  Sign in
                </button>
              </span>
            )}
          </div>
        </div>
      </div>
    )
  }

  if (showingOverview) {
    return (
      <HomePage
        theme={theme}
        onToggleTheme={handleToggleTheme}
        motionReduced={motionReduced}
        onToggleMotion={handleToggleMotion}
        isAuthenticated={true}
        onEnterWorkspace={() => {
          setActivePage('today')
          setTasksSubTab('active')
          setShowingOverview(false)
          syncBrowserUrl('/today')
        }}
      />
    )
  }

  return (
    <div className="app-shell-layout poster-grid-bg">
      <CursorAuraLayer motionReduced={motionReduced} />
      <NavigationWheel
        activePage={activePage}
        onSelectPage={navigateToPage}
        motionReduced={motionReduced}
      />
      <div className="app-main-content">
        <Header
          activePage={activePage}
          activeDate={activeDate}
          activeIsToday={activeIsToday}
          statusMessage={statusMessage}
          error={error}
          theme={theme}
          themePreference={themePreference}
          setThemePreference={setThemePreference}
          onToggleTheme={handleToggleTheme}
          motionReduced={motionReduced}
          onToggleMotion={handleToggleMotion}
          suppressTitleHeading={activePage === 'today'}
          onNewTask={() => {
            setTasksSubTab('active')
            setActivePage('tasks')
            setShowingOverview(false)
            syncBrowserUrl('/tasks')
          }}
          onOpenOverview={() => {
            setShowingOverview(true)
            setPublicView('home')
            syncBrowserUrl('/')
          }}
          onNavigate={navigateToPage}
          currentUser={currentUser}
          onLogout={handleLogout}
        />
        <main className="page-content-area">
          {activePage !== 'today' && (
            <div className="workspace-editorial-accent-bar" aria-hidden="true">
              <span className="editorial-grid-tag">EDI REFLOW · WORKSPACE</span>
              <WorkspaceAccentSVG />
            </div>
          )}
          {activePage === 'today' && (
            <TodayPage
              todayIso={pageDate}
              scheduleData={scheduleData}
              tasks={tasks}
              readinessData={readinessData}
              biologicalState={biologicalState}
              settings={settings}
              currentUser={currentUser}
              deadlineWarnings={deadlineWarnings}
              onToggleTaskCompletion={handleToggleTaskCompletion}
              onQuickEnergySet={handleEnergySet}
              onNavigate={navigateToPage}
              busy={busy}
              error={error}
            />
          )}
          {activePage === 'calendar' && (
            <CalendarPage
              horizonDays={horizonDays}
              availability={availability}
              timeBlocks={timeBlocks}
              settings={settings}
              tasks={tasks}
              deadlineWarnings={deadlineWarnings}
              selectedTaskDetails={selectedTaskDetails}
              setSelectedTaskDetails={setSelectedTaskDetails}
              openTaskDetails={openTaskDetails}
              rescheduleForm={rescheduleForm}
              setRescheduleForm={setRescheduleForm}
              handleExplicitReschedule={handleExplicitReschedule}
              onUnlockTaskPlacement={handleUnlockTaskPlacement}
              handleToggleTaskCompletion={handleToggleTaskCompletion}
              handleOpenEdit={handleOpenEdit}
              draggedTask={draggedTask}
              dragOverDate={dragOverDate}
              handleDragStart={handleDragStart}
              handleDragOver={handleDragOver}
              handleDragLeave={handleDragLeave}
              handleDragEnd={handleDragEnd}
              handleDrop={handleDrop}
              isTrashOver={isTrashOver}
              trashFeedback={trashFeedback}
              handleTrashDragOver={handleTrashDragOver}
              handleTrashDragLeave={handleTrashDragLeave}
              handleTrashDrop={handleTrashDrop}
              unscheduledTasksList={unscheduledTasksList}
              onOpenBusyModal={() => {
                setBusyBlockForm((prev) => ({ ...prev, date: activeDate }))
                setIsBusyModalOpen(true)
              }}
              handleSchedule={handleSchedule}
              busy={busy}
              error={error}
              statusMessage={statusMessage}
              gridStartHour={calendarGridStartHour}
              gridEndHour={calendarGridEndHour}
              startOfDayMinutes={startOfDayMinutes}
              startOfDayTop={startOfDayTop}
              cutoffMinutes={cutoffMinutes}
              cutoffTop={cutoffTop}
              boundaryConflicts={scheduleData?.boundary_conflicts || []}
            />
          )}
          {activePage === 'tasks' && (
            <TasksPage
              tasks={tasks}
              taskForm={taskForm}
              setTaskForm={setTaskForm}
              handleTaskSubmit={handleTaskSubmit}
              handleToggleTaskCompletion={handleToggleTaskCompletion}
              handleOpenEdit={handleOpenEdit}
              handleTaskDelete={handleTaskDelete}
              history={taskHistory}
              historyLoading={historyLoading}
              todayIso={pageDate}
              onNavigate={navigateToPage}
              activeSubTab={tasksSubTab}
              onSubTabChange={handleTasksSubTabChange}
              busy={busy}
              error={error}
            />
          )}
          {activePage === 'availability' && (
            <AvailabilityPage
              horizonDays={horizonDays}
              availability={availability}
              availabilityForm={availabilityForm}
              setAvailabilityForm={setAvailabilityForm}
              availabilityMode={availabilityMode}
              setAvailabilityMode={setAvailabilityMode}
              weeklyForm={weeklyForm}
              setWeeklyForm={setWeeklyForm}
              selectedWeekdays={selectedWeekdays}
              toggleWeekday={toggleWeekday}
              handleWeeklyAvailabilitySubmit={handleWeeklyAvailabilitySubmit}
              handleAvailabilitySubmit={handleAvailabilitySubmit}
              handleAvailabilityDelete={handleAvailabilityDelete}
              timeBlocks={timeBlocks}
              busyBlockForm={busyBlockForm}
              setBusyBlockForm={setBusyBlockForm}
              busyTypeMode={busyTypeMode}
              setBusyTypeMode={setBusyTypeMode}
              selectedBusyWeekdays={selectedBusyWeekdays}
              toggleBusyWeekday={(dayKey) => {
                setSelectedBusyWeekdays((prev) =>
                  prev.includes(dayKey) ? prev.filter((d) => d !== dayKey) : [...prev, dayKey]
                )
              }}
              handleBusyBlockSubmit={handleBusyBlockSubmit}
              handleWeeklyBusyBlockSubmit={handleWeeklyBusyBlockSubmit}
              handleBusyBlockDelete={handleBusyBlockDelete}
              handleRecurringBusyRuleDelete={handleRecurringBusyRuleDelete}
              handleClearAllBusyBlocks={handleClearAllBusyBlocks}
              busy={busy}
              error={error}
              statusMessage={statusMessage}
            />
          )}
          {activePage === 'readiness' && (
            <ReadinessPage
              currentHour={pageLoadedHour}
              biologicalState={biologicalState}
              wearableData={wearableData}
              readinessData={readinessData}
              readinessForm={readinessForm}
              setReadinessForm={setReadinessForm}
              handleEnergySet={handleEnergySet}
              handleReadinessSubmit={handleReadinessSubmit}
              energyForHour={energyForHour}
              onNavigate={navigateToPage}
              busy={busy}
              error={error}
              statusMessage={statusMessage}
            />
          )}
          {activePage === 'insights' && (
            <InsightsPage
              insights={activeInsights}
              scheduleData={scheduleData}
              feedback={feedback}
              tasks={tasks}
              readinessData={readinessData}
              mlStatusState={mlStatusState}
              mlEvaluationState={mlEvaluationState}
            />
          )}
          {activePage === 'feedback' && (
            <FeedbackPage
              tasks={tasks}
              feedback={feedback}
              feedbackForm={feedbackForm}
              setFeedbackForm={setFeedbackForm}
              handleFeedbackSubmit={handleFeedbackSubmit}
              busy={busy}
              error={error}
              statusMessage={statusMessage}
            />
          )}
          {activePage === 'settings' && (
            <SettingsPage
              themePreference={themePreference}
              setThemePreference={setThemePreference}
              settings={settings}
              settingsDraft={settingsDraft}
              setSettingsDraft={setSettingsDraft}
              handleSettingsSubmit={handleSettingsSubmit}
              wearableData={wearableData}
              wearableDraft={wearableDraft}
              setWearableDraft={setWearableDraft}
              handleWearableSubmit={handleWearableSubmit}
              handleWearableClear={handleWearableClear}
              biologicalState={biologicalState}
              currentUser={currentUser}
              onSaveProfilePicture={handleProfilePictureSave}
              onRemoveProfilePicture={handleProfilePictureRemove}
              googleCalendarStatus={googleCalendarStatus}
              googleCalendarNotice={googleCalendarNotice}
              onConnectGoogleCalendar={handleConnectGoogleCalendar}
              onSyncGoogleCalendar={handleSyncGoogleCalendarNow}
              onDisconnectGoogleCalendar={handleDisconnectGoogleCalendar}
              onLogout={handleLogout}
              busy={busy}
              error={error}
            />
          )}
        </main>
        <footer className="page-footer">
          <span>DAYPLAN · 7-DAY CHRONO-PLANNER</span>
          <span>Planning horizon: {horizonDays[0]?.date} to {horizonDays[6]?.date} (exactly 7 calendar dates)</span>
          <span>End of day {settings.end_of_day}</span>
        </footer>
      </div>
      {/* Modal Dialog for Mark Busy Time */}
      <ModalDialog
        isOpen={isBusyModalOpen}
        onClose={() => { setIsBusyModalOpen(false); setError(''); }}
        labelledBy="busy-modal-title"
        canClose={!busy}
      >
            <div className="panel-heading">
              <div>
                <p className="eyebrow">TIME COMMITMENT</p>
                <h2 id="busy-modal-title">Mark Busy Block</h2>
              </div>
              <button
                className="icon-button"
                type="button"
                aria-label="Close dialog"
                onClick={() => { setIsBusyModalOpen(false); setError(''); }}
                disabled={Boolean(busy)}
              >
                &times;
              </button>
            </div>
            <p className="panel-desc">
              Reserve time for external appointments or commitments. The scheduler will not place tasks during this window.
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

              <label className="field-label">
                Task style
                <select
                  value={editTaskForm.task_mode || 'active'}
                  onChange={(e) => setEditTaskForm({ ...editTaskForm, task_mode: e.target.value })}
                >
                  <option value="active">Active — needs focused attention</option>
                  <option value="passive">Passive — can run alongside one light task</option>
                </select>
              </label>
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
      </ModalDialog>

      <ModalDialog
        isOpen={Boolean(recurrencePrompt)}
        onClose={() => setRecurrencePrompt(null)}
        labelledBy="recurrence-scope-title"
        canClose={!busy}
      >
        {recurrencePrompt ? (
          <>
            <div className="panel-heading">
              <div>
                <p className="eyebrow">{recurrencePrompt.action === 'edit' ? 'EDIT RECURRING TASK' : 'DELETE RECURRING TASK'}</p>
                <h2 id="recurrence-scope-title">Choose what to {recurrencePrompt.action}</h2>
              </div>
              <button
                className="icon-button"
                type="button"
                aria-label="Close dialog"
                onClick={() => setRecurrencePrompt(null)}
                disabled={Boolean(busy)}
              >
                ×
              </button>
            </div>
            <p className="panel-desc">
              {recurrencePrompt.task.completed && recurrencePrompt.action === 'delete'
                ? `Completed occurrence ${recurrencePrompt.task.occurrence_date || ''} will remain in history.`
                : `${recurrencePrompt.task.name} · occurrence of ${recurrencePrompt.task.occurrence_date || 'this series'}`}
            </p>
            <div className="modal-actions recurrence-scope-actions">
              {!(recurrencePrompt.task.completed && recurrencePrompt.action === 'delete') && (
                <button
                  className={recurrencePrompt.action === 'delete' ? 'button button-danger-quiet' : 'button button-quiet'}
                  type="button"
                  onClick={() => handleRecurrenceScope(false)}
                  disabled={Boolean(busy)}
                >
                  {recurrencePrompt.action === 'delete' ? 'Delete this occurrence' : 'Edit this occurrence'}
                </button>
              )}
              <button
                className={recurrencePrompt.action === 'delete' ? 'button button-danger-quiet' : 'button button-primary'}
                type="button"
                onClick={() => handleRecurrenceScope(true)}
                disabled={Boolean(busy)}
              >
                {recurrencePrompt.action === 'delete'
                  ? recurrencePrompt.task.completed ? 'Delete future occurrences' : 'Delete this and future'
                  : 'Edit this and future'}
              </button>
            </div>
            <button
              className="button button-quiet"
              type="button"
              onClick={() => setRecurrencePrompt(null)}
              disabled={Boolean(busy)}
            >
              Cancel
            </button>
          </>
        ) : null}
      </ModalDialog>

      {/* Modal Dialog for In-Place Task Editing */}
      <ModalDialog
        isOpen={Boolean(editingTask)}
        onClose={() => { setEditingTask(null); setEditingSeries(false); setError(''); }}
        labelledBy="edit-task-title"
        canClose={!busy}
      >
        {editingTask ? (
          <>
            <div className="panel-heading">
              <div>
                <p className="eyebrow">TASK EDITING · ID #{editingTask.id}</p>
                <h2 id="edit-task-title">Edit Task</h2>
              </div>
              <button
                className="icon-button"
                type="button"
                aria-label="Close edit dialog"
                onClick={() => { setEditingTask(null); setEditingSeries(false); setError(''); }}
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
                    step="1"
                    required
                    value={editTaskForm.duration}
                    onChange={(e) => setEditTaskForm({ ...editTaskForm, duration: e.target.value })}
                  />
                </label>
                <label className="field-label">
                  Deadline <span className="input-unit">optional</span>
                  <input
                    type="date"
                    min={pageDate}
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
                    step="1"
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
                    step="1"
                    value={editTaskForm.importance}
                    onChange={(e) => setEditTaskForm({ ...editTaskForm, importance: Number(e.target.value) })}
                  />
                </label>
              </div>

              <label className="field-label">
                <div className="field-label-row">
                  <span>Notes <span className="input-unit">optional</span></span>
                  <span className={`char-counter ${(editTaskForm.notes?.length || 0) >= 490 ? 'char-counter-warn' : ''}`}>
                    {editTaskForm.notes?.length || 0} / 500
                  </span>
                </div>
                <textarea
                  rows="3"
                  maxLength={500}
                  placeholder="Context, links, or instructions (max 500 characters)..."
                  value={editTaskForm.notes || ''}
                  onChange={(e) => setEditTaskForm({ ...editTaskForm, notes: e.target.value })}
                />
              </label>
              {editingTask.series_id && !editingSeries ? (
                <p className="field-hint">Only this occurrence will be changed. Completed history and the rest of the series will stay unchanged.</p>
              ) : (
                <RecurrenceFields
                  form={editTaskForm}
                  setForm={setEditTaskForm}
                  disabled={Boolean(busy)}
                  locked={editingSeries}
                  minDate={pageDate}
                />
              )}
              <div className="modal-actions">
                <button
                  className="button button-primary"
                  type="submit"
                  disabled={Boolean(busy)}
                >
                  {busy === 'edit-task' ? 'Saving changes…' : editingSeries ? 'Save series changes' : 'Save changes'}
                </button>
                <button
                  className="button button-quiet"
                  type="button"
                  onClick={() => { setEditingTask(null); setEditingSeries(false); setError(''); }}
                  disabled={Boolean(busy)}
                >
                  Cancel
                </button>
              </div>
            </form>
          </>
        ) : null}
      </ModalDialog>

    </div>
  )
}

export default App
