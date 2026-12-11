const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')
const TOKEN_KEY = 'dayplan_access_token'
const REFRESH_TOKEN_KEY = 'dayplan_refresh_token'

let onAuthErrorCallback = null
let isRefreshing = false
let refreshPromise = null

function getToken() {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(TOKEN_KEY) : null
  } catch {
    return null
  }
}

function setToken(token) {
  try {
    if (typeof sessionStorage !== 'undefined') {
      if (token) {
        sessionStorage.setItem(TOKEN_KEY, token)
      } else {
        sessionStorage.removeItem(TOKEN_KEY)
      }
    }
  } catch {}
}

function getRefreshToken() {
  try {
    return typeof sessionStorage !== 'undefined' ? sessionStorage.getItem(REFRESH_TOKEN_KEY) : null
  } catch {
    return null
  }
}

function setRefreshToken(token) {
  try {
    if (typeof sessionStorage !== 'undefined') {
      if (token) {
        sessionStorage.setItem(REFRESH_TOKEN_KEY, token)
      } else {
        sessionStorage.removeItem(REFRESH_TOKEN_KEY)
      }
    }
  } catch {}
}

function clearRefreshToken() {
  setRefreshToken(null)
}

function clearToken() {
  setToken(null)
  setRefreshToken(null)
}

function setOnAuthError(callback) {
  onAuthErrorCallback = callback
}

function describeError(payload, status) {
  const detail = payload?.detail
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((item) => item.msg || JSON.stringify(item)).join('; ')
  }
  if (detail) return JSON.stringify(detail)
  if (payload?.message) return payload.message
  return `Request failed with status ${status}`
}

async function request(path, options = {}) {
  let response

  const token = getToken()
  const authHeaders = token ? { Authorization: `Bearer ${token}` } : {}

  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      headers: {
        Accept: 'application/json',
        ...(options.body ? { 'Content-Type': 'application/json' } : {}),
        ...authHeaders,
        ...options.headers,
      },
      ...options,
    })
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error(`Cannot reach the DayPlan API at ${API_BASE_URL}. Confirm that FastAPI is running and CORS allows this frontend origin.`)
    }
    throw error
  }

  const contentType = response.headers.get('content-type') || ''
  const payload = contentType.includes('application/json')
    ? await response.json()
    : await response.text()

  if (response.status === 401 && !options._retry && path !== '/auth/login' && path !== '/auth/register' && path !== '/auth/refresh') {
    const rToken = getRefreshToken()
    if (rToken) {
      try {
        if (!isRefreshing) {
          isRefreshing = true
          refreshPromise = fetch(`${API_BASE_URL}/auth/refresh`, {
            method: 'POST',
            headers: {
              Accept: 'application/json',
              'Content-Type': 'application/json',
            },
            body: JSON.stringify({ refresh_token: rToken }),
          }).then(async (res) => {
            if (!res.ok) {
              const errPayload = await res.json().catch(() => ({}))
              throw new Error(errPayload.detail || 'Session refresh failed')
            }
            return res.json()
          }).finally(() => {
            isRefreshing = false
            refreshPromise = null
          })
        }

        const refreshData = await refreshPromise
        if (refreshData?.access_token) {
          setToken(refreshData.access_token)
          if (refreshData.refresh_token) {
            setRefreshToken(refreshData.refresh_token)
          }
          return request(path, {
            ...options,
            _retry: true,
          })
        }
      } catch {
        clearToken()
        if (typeof onAuthErrorCallback === 'function') {
          onAuthErrorCallback()
        }
        throw new Error(describeError(payload, 401))
      }
    } else {
      clearToken()
      if (typeof onAuthErrorCallback === 'function') {
        onAuthErrorCallback()
      }
    }
  }

  if (!response.ok) {
    if (response.status === 401) {
      clearToken()
      if (typeof onAuthErrorCallback === 'function') {
        onAuthErrorCallback()
      }
    }
    const httpErr = new Error(describeError(payload, response.status))
    httpErr.status = response.status
    throw httpErr
  }

  return payload
}

const api = {
  getTasks: () => request('/tasks'),
  getTaskHistory: () => request('/tasks/history'),
  createTask: (task) => request('/tasks', { method: 'POST', body: JSON.stringify(task) }),
  updateTask: (taskId, task) => request(`/tasks/${taskId}`, { method: 'PUT', body: JSON.stringify(task) }),
  updateTaskSeries: (taskId, task) => request(`/tasks/${taskId}/series`, { method: 'PUT', body: JSON.stringify(task) }),
  deleteTask: (taskId) => request(`/tasks/${taskId}`, { method: 'DELETE' }),
  deleteTaskSeries: (taskId) => request(`/tasks/${taskId}/series`, { method: 'DELETE' }),
  setTaskCompletion: (taskId, completed) => request(`/tasks/${taskId}/completion`, { method: 'PATCH', body: JSON.stringify({ completed }) }),
  getTimeBlocks: () => request('/time-blocks'),
  addTimeBlock: async (block) => {
    const payload = await request('/time-blocks', {
      method: 'POST',
      body: JSON.stringify(block),
    })
    if (!payload?.block) throw new Error(payload?.message || 'The time block was rejected.')
    return payload
  },
  deleteTimeBlock: (block) => {
    const query = new URLSearchParams({
      date: block.date,
      start_time: block.start_time,
      end_time: block.end_time,
    })
    return request(`/time-blocks/block?${query}`, { method: 'DELETE' })
  },
  addWeeklyTimeBlocks: (payload) => request('/time-blocks/weekly', {
    method: 'POST',
    body: JSON.stringify(payload),
  }),
  deleteWeeklyTimeBlock: (ruleId) => request(`/time-blocks/weekly/${ruleId}`, { method: 'DELETE' }),
  clearTimeBlocks: () => request('/time-blocks', { method: 'DELETE' }),
  getAvailability: () => request('/availability'),
  addAvailability: async (window) => {
    const payload = await request('/availability', {
      method: 'POST',
      body: JSON.stringify(window),
    })
    if (!payload?.window) throw new Error(payload?.message || 'The availability window was rejected.')
    return payload
  },
  deleteAvailability: (window) => {
    const query = new URLSearchParams({
      date: window.date,
      start_time: window.start_time,
      end_time: window.end_time,
    })
    return request(`/availability/window?${query}`, { method: 'DELETE' })
  },
  getEnergy: () => request('/energy'),
  setEnergy: (level) => request('/energy', { method: 'POST', body: JSON.stringify({ level }) }),
  getWearableData: () => request('/wearable-data'),
  saveWearableData: (data) => request('/wearable-data', { method: 'POST', body: JSON.stringify(data) }),
  clearWearableData: () => request('/wearable-data', { method: 'DELETE' }),
  getBiologicalState: () => request('/biological-state'),
  getReadiness: (date) => request(date ? `/readiness?date=${encodeURIComponent(date)}` : '/readiness'),
  saveReadiness: (checkin) => request('/readiness', { method: 'POST', body: JSON.stringify(checkin) }),
  getReadinessHistory: () => request('/readiness/history'),
  getSchedule: (date) => request(date ? `/schedule?date=${encodeURIComponent(date)}` : '/schedule'),
  getSettings: () => request('/settings'),
  updateSettings: (settings) => request('/settings', {
    method: 'PUT',
    body: JSON.stringify(typeof settings === 'string' ? { end_of_day: settings } : settings),
  }),
  getFeedback: () => request('/feedback'),
  submitFeedback: (feedback) => request('/feedback', { method: 'POST', body: JSON.stringify(feedback) }),
  getMlStatus: () => request('/ml-status'),
  getMlEvaluation: () => request('/ml/evaluation'),
  getProductivityInsights: () => request('/productivity-insights'),
  rescheduleTask: (taskId, { date, start_time, move_scope, section_index, source_date, source_start_time }) => request(`/tasks/${taskId}/reschedule`, {
    method: 'POST',
    body: JSON.stringify({ date, start_time, move_scope, section_index, source_date, source_start_time }),
  }),
  unlockTaskPlacement: (taskId) => request(`/tasks/${taskId}/reschedule`, { method: 'DELETE' }),
  previewWeeklyAvailability: (payload) => request('/availability/weekly/preview', {
    method: 'POST',
    body: JSON.stringify(payload),
  }),
  addWeeklyAvailability: (payload) => request('/availability/weekly', {
    method: 'POST',
    body: JSON.stringify(payload),
  }),
  login: async (credentials) => {
    const data = await request('/auth/login', {
      method: 'POST',
      body: JSON.stringify(credentials),
    })
    if (data?.access_token) setToken(data.access_token)
    if (data?.refresh_token) setRefreshToken(data.refresh_token)
    return data
  },
  refreshToken: async (token) => {
    const rToken = token || getRefreshToken()
    if (!rToken) throw new Error('No refresh token available')
    const res = await request('/auth/refresh', {
      method: 'POST',
      body: JSON.stringify({ refresh_token: rToken }),
    })
    if (res?.access_token) setToken(res.access_token)
    if (res?.refresh_token) setRefreshToken(res.refresh_token)
    return res
  },
  logout: async () => {
    try {
      return await request('/auth/logout', { method: 'POST' })
    } finally {
      clearToken()
    }
  },
  register: async (userData) => {
    const data = await request('/auth/register', {
      method: 'POST',
      body: JSON.stringify(userData),
    })
    if (data?.access_token) setToken(data.access_token)
    if (data?.refresh_token) setRefreshToken(data.refresh_token)
    return data
  },
  getMe: () => request('/auth/me'),
  updateProfilePicture: (imageData) => request('/auth/profile-picture', {
    method: 'PUT',
    body: JSON.stringify({ image_data: imageData }),
  }),
  deleteProfilePicture: () => request('/auth/profile-picture', { method: 'DELETE' }),
  getGoogleCalendarStatus: () => request('/auth/google-calendar/status'),
  startGoogleCalendarAuth: (returnOrigin) => request('/auth/google-calendar/authorize', {
    method: 'POST',
    body: JSON.stringify({ return_origin: returnOrigin || null }),
  }),
  syncGoogleCalendar: ({ force = true } = {}) => request('/auth/google-calendar/sync', {
    method: 'POST',
    body: JSON.stringify({ force }),
  }),
  disconnectGoogleCalendar: () => request('/auth/google-calendar', { method: 'DELETE' }),
  getHealth: () => request('/health'),
}

export { API_BASE_URL, api, clearToken, getToken, getRefreshToken, setRefreshToken, clearRefreshToken, setOnAuthError, setToken }
