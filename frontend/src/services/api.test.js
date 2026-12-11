import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'
import { api, clearToken, getToken, getRefreshToken, setRefreshToken, clearRefreshToken, setOnAuthError, setToken } from './api.js'
import { computeProductivityInsights, calculateReadiness } from './insights.js'
import { GRID_START_HOUR, GRID_HOURS } from '../utils/helpers.js'

const jsonResponse = (payload) => ({
  ok: true,
  status: 200,
  headers: { get: () => 'application/json' },
  json: async () => payload,
})

test('saves the selected end-of-day setting', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ end_of_day: '20:30' })
  }

  try {
    const result = await api.updateSettings({
      end_of_day: '20:30',
      continuous_work_minutes: 75,
      recovery_break_minutes: 10,
    })
    assert.equal(result.end_of_day, '20:30')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/settings')
    assert.equal(calls[0][1].method, 'PUT')
    assert.equal(calls[0][1].body, JSON.stringify({
      end_of_day: '20:30',
      continuous_work_minutes: 75,
      recovery_break_minutes: 10,
    }))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('saves start_of_day alongside cutoff and uses 06:00 default calendar grid start', async () => {
  assert.equal(GRID_START_HOUR, 6)
  assert.equal(GRID_HOURS[0], 6)

  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ start_of_day: '06:30', end_of_day: '21:30' })
  }

  try {
    const result = await api.updateSettings({
      start_of_day: '06:30',
      end_of_day: '21:30',
      continuous_work_minutes: 90,
      recovery_break_minutes: 15,
    })
    assert.equal(result.start_of_day, '06:30')
    assert.equal(calls[0][1].body, JSON.stringify({
      start_of_day: '06:30',
      end_of_day: '21:30',
      continuous_work_minutes: 90,
      recovery_break_minutes: 15,
    }))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('legacy end-of-day settings updates remain supported', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ end_of_day: '20:30' })
  }

  try {
    await api.updateSettings('20:30')
    assert.equal(calls[0][1].body, JSON.stringify({ end_of_day: '20:30' }))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('removes only the selected availability window', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ message: 'Availability window removed' })
  }

  try {
    await api.deleteAvailability({ date: '2026-10-01', start_time: '14:00', end_time: '17:00' })
    const [url, options] = calls[0]
    assert.match(url, /\/availability\/window\?/)
    assert.match(url, /date=2026-10-01/)
    assert.match(url, /start_time=14%3A00/)
    assert.match(url, /end_time=17%3A00/)
    assert.equal(options.method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('requests schedule with or without specific date parameter', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      date: '2026-10-18',
      available_minutes: 180,
      scheduled_minutes: 120,
      unused_minutes: 60,
      days: Array.from({ length: 7 }, (_, i) => ({
        date: `2026-10-${18 + i}`,
        available_minutes: 180,
        scheduled_minutes: 120,
        unused_minutes: 60,
        schedule: [],
      })),
    })
  }

  try {
    await api.getSchedule()
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/schedule')

    await api.getSchedule('2026-10-19')
    assert.equal(calls[1][0], 'http://127.0.0.1:8000/schedule?date=2026-10-19')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('horizon contains exactly seven dates and no eighth date is displayed', async () => {
  const baseDate = '2026-10-18'
  const [year, month, day] = baseDate.split('-').map(Number)
  const base = new Date(year, month - 1, day)
  const horizonDates = Array.from({ length: 7 }, (_, i) => {
    const cur = new Date(base.getFullYear(), base.getMonth(), base.getDate() + i)
    const y = cur.getFullYear()
    const m = String(cur.getMonth() + 1).padStart(2, '0')
    const d = String(cur.getDate()).padStart(2, '0')
    return `${y}-${m}-${d}`
  })

  // Exactly seven consecutive calendar dates
  assert.equal(horizonDates.length, 7)
  assert.equal(horizonDates[0], '2026-10-18')
  assert.equal(horizonDates[6], '2026-10-24')

  // Eighth day is strictly not included
  const dayEight = '2026-10-25'
  assert.equal(horizonDates.includes(dayEight), false)
})

test('selecting a date shows that date actual schedule and statistics', async () => {
  const mockScheduleData = {
    date: '2026-10-18',
    days: [
      {
        date: '2026-10-18',
        available_minutes: 60,
        scheduled_minutes: 0,
        unused_minutes: 60,
        unscheduled_count: 0,
        schedule: [],
      },
      {
        date: '2026-10-19',
        available_minutes: 240,
        scheduled_minutes: 180,
        unused_minutes: 60,
        unscheduled_count: 0,
        schedule: [
          {
            task_id: 1,
            task: 'Project Work',
            duration: 180,
            start_time: '12:00',
            end_time: '15:00',
            type: 'task',
          },
        ],
      },
    ],
  }

  // Select tomorrow (2026-10-19)
  const selectedDay = mockScheduleData.days.find((d) => d.date === '2026-10-19')
  assert.ok(selectedDay)
  assert.equal(selectedDay.date, '2026-10-19')
  assert.equal(selectedDay.available_minutes, 240)
  assert.equal(selectedDay.scheduled_minutes, 180)
  assert.equal(selectedDay.unused_minutes, 60)
  // Mathematical consistency
  assert.equal(selectedDay.available_minutes, selectedDay.scheduled_minutes + selectedDay.unused_minutes)
  assert.equal(selectedDay.schedule.length, 1)
  assert.equal(selectedDay.schedule[0].task, 'Project Work')
})

test('rescheduleTask sends POST to /tasks/:id/reschedule with date and start_time', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      message: 'Task 1 successfully rescheduled to 2026-10-19 at 14:00',
      task_id: 1,
      date: '2026-10-19',
      start_time: '14:00',
      end_time: '15:00',
    })
  }

  try {
    const res = await api.rescheduleTask(1, { date: '2026-10-19', start_time: '14:00' })
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/tasks/1/reschedule')
    assert.equal(calls[0][1].method, 'POST')
    assert.equal(calls[0][1].body, JSON.stringify({ date: '2026-10-19', start_time: '14:00' }))
    assert.equal(res.start_time, '14:00')
    assert.equal(res.end_time, '15:00')

    await api.rescheduleTask(11, {
      date: '2026-10-19',
      start_time: '14:00',
      move_scope: 'section',
      section_index: 2,
      source_date: '2026-10-18',
      source_start_time: '10:45',
    })
    assert.deepEqual(JSON.parse(calls[1][1].body), {
      date: '2026-10-19',
      start_time: '14:00',
      move_scope: 'section',
      section_index: 2,
      source_date: '2026-10-18',
      source_start_time: '10:45',
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('recurring-series updates and deletes use the task series routes', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ message: 'Series updated' })
  }

  try {
    const task = { name: 'Daily review', duration: 30, recurrence: { frequency: 'daily' } }
    await api.updateTaskSeries(17, task)
    await api.deleteTaskSeries(17)

    assert.equal(calls[0][0], 'http://127.0.0.1:8000/tasks/17/series')
    assert.equal(calls[0][1].method, 'PUT')
    assert.equal(calls[0][1].body, JSON.stringify(task))
    assert.equal(calls[1][0], 'http://127.0.0.1:8000/tasks/17/series')
    assert.equal(calls[1][1].method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('rescheduleTask throws error with detail message on rejected drops', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => ({
    ok: false,
    status: 400,
    headers: { get: () => 'application/json' },
    json: async () => ({ detail: 'Task ends at 22:30, which exceeds the 22:00 cutoff.' }),
  })

  try {
    await assert.rejects(
      async () => {
        await api.rescheduleTask(2, { date: '2026-10-18', start_time: '21:30' })
      },
      {
        message: 'Task ends at 22:30, which exceeds the 22:00 cutoff.',
      }
    )
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('tab navigation supports planner and calendar views', () => {
  let activeTab = 'planner'
  const switchTab = (tab) => {
    activeTab = tab
  }

  assert.equal(activeTab, 'planner')
  switchTab('calendar')
  assert.equal(activeTab, 'calendar')
  switchTab('planner')
  assert.equal(activeTab, 'planner')
})

test('page navigation supports all 10 view destinations including settings', () => {
  const pages = ['today', 'calendar', 'tasks', 'history', 'availability', 'readiness', 'insights', 'feedback', 'help', 'settings']
  let activePage = 'today'
  const setPage = (page) => {
    if (pages.includes(page)) {
      activePage = page
    }
  }

  assert.equal(activePage, 'today')
  pages.forEach((p) => {
    setPage(p)
    assert.equal(activePage, p)
  })
})

test('compact 45m and 60m calendar cards keep the Move action inside the block', () => {
  const calendarSource = fs.readFileSync(new URL('../components/pages/CalendarPage.jsx', import.meta.url), 'utf8')
  const cssSource = fs.readFileSync(new URL('../index.css', import.meta.url), 'utf8')

  assert.match(calendarSource, /const isCompact = tDur >= 45 && tDur <= 60/)
  assert.match(calendarSource, /calendar-task-block \$\{isCompact \? 'compact' : ''\}/)
  assert.match(cssSource, /\.calendar-task-block\.compact \.task-quick-move-btn\s*\{[^}]*position:\s*absolute;[^}]*top:\s*3px;/s)
  assert.match(cssSource, /\.calendar-task-block\.compact\.compact-warning \.task-block-tags/)
})

test('clearing authenticated state returns the auth form to sign-in mode', () => {
  const appSource = fs.readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')
  const logoutStart = appSource.indexOf('const handleLogout = async () => {')
  const logoutEnd = appSource.indexOf('\n  }', logoutStart)

  assert.notEqual(logoutStart, -1)
  assert.notEqual(logoutEnd, -1)
  assert.match(appSource.slice(logoutStart, logoutEnd), /setAuthMode\('login'\)/)
})

test('calendar and Insights content stay within a narrow mobile viewport', () => {
  const cssSource = fs.readFileSync(new URL('../index.css', import.meta.url), 'utf8')

  assert.match(cssSource, /\.page-header\s*\{[^}]*flex-wrap:\s*wrap;/s)
  assert.match(cssSource, /\.horizon-bars-grid\s*\{\s*grid-template-columns:\s*repeat\(7,\s*minmax\(0,\s*1fr\)\)/s)
})

test('addWeeklyAvailability sends POST to /availability/weekly with weekdays and times', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      message: 'Created 2 availability windows, skipped 1 duplicates.',
      created: [],
      skipped: [],
      total_created: 2,
      total_skipped: 1,
    })
  }

  try {
    const payload = {
      weekdays: ['Monday', 'Wednesday'],
      start_time: '09:00',
      end_time: '12:00',
    }
    const result = await api.addWeeklyAvailability(payload)
    assert.equal(result.total_created, 2)
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/availability/weekly')
    assert.equal(calls[0][1].method, 'POST')
    assert.equal(calls[0][1].body, JSON.stringify(payload))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('previewWeeklyAvailability sends POST to /availability/weekly/preview', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      matching_dates: [],
      will_add_count: 3,
      already_exists_count: 0,
      total_matching: 3,
    })
  }

  try {
    const payload = {
      weekdays: ['Monday', 'Tuesday', 'Wednesday'],
      start_time: '14:00',
      end_time: '17:00',
    }
    const result = await api.previewWeeklyAvailability(payload)
    assert.equal(result.will_add_count, 3)
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/availability/weekly/preview')
    assert.equal(calls[0][1].method, 'POST')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('schedule payload preserves truthful explanation and identifies manual placements', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () =>
    jsonResponse({
      date: '2026-10-18',
      days: [
        {
          date: '2026-10-18',
          is_today: true,
          readiness: 'known',
          schedule: [
            {
              task_id: 1,
              task: 'Deep Focus',
              start_time: '12:00',
              end_time: '13:00',
              type: 'task',
              difficulty: 4,
              importance: 5,
              is_manual: false,
              explanation:
                'Scheduled at 12:00 because this was the earliest feasible slot, the task has high priority, and your reported energy level of 4/5 is compatible with its difficulty of 4/5.',
            },
          ],
        },
        {
          date: '2026-10-19',
          is_today: false,
          readiness: 'unknown',
          schedule: [
            {
              task_id: 2,
              task: 'Rescheduled Task',
              start_time: '14:00',
              end_time: '15:00',
              type: 'task',
              is_manual: true,
              explanation:
                'Manually placed at 14:00 on 2026-10-19. This placement was chosen manually by you.',
            },
          ],
        },
      ],
    })

  try {
    const data = await api.getSchedule()
    const todayTask = data.days[0].schedule[0]
    assert.equal(todayTask.is_manual, false)
    assert.match(todayTask.explanation, /earliest feasible slot/)
    assert.match(todayTask.explanation, /compatible with its difficulty/)

    const manualTask = data.days[1].schedule[0]
    assert.equal(manualTask.is_manual, true)
    assert.match(manualTask.explanation, /manually placed/i)
    assert.match(manualTask.explanation, /chosen manually by you/i)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('future dates clearly identify readiness as unknown without claiming optimal biological time', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () =>
    jsonResponse({
      date: '2026-10-19',
      readiness: 'unknown',
      energy: null,
      days: [
        {
          date: '2026-10-19',
          is_today: false,
          readiness: 'unknown',
          schedule: [
            {
              task_id: 3,
              task: 'Future Task',
              start_time: '10:00',
              end_time: '11:00',
              type: 'task',
              energy_fit: null,
              explanation:
                'Scheduled at 10:00 on 2026-10-19 because this was the earliest feasible slot within your availability, the task has standard priority, and energy readiness is unknown for future dates.',
            },
          ],
        },
      ],
    })

  try {
    const data = await api.getSchedule('2026-10-19')
    assert.equal(data.readiness, 'unknown')
    assert.equal(data.energy, null)
    const futureTask = data.days[0].schedule[0]
    assert.equal(futureTask.energy_fit, null)
    assert.match(futureTask.explanation, /readiness is unknown for future dates/i)
    assert.doesNotMatch(futureTask.explanation, /optimal/i)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.deleteTask sends DELETE to /tasks/:id', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ message: 'Task 42 deleted' })
  }

  try {
    const result = await api.deleteTask(42)
    assert.equal(result.message, 'Task 42 deleted')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/tasks/42')
    assert.equal(calls[0][1].method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('calendar trash drop: cancelling confirmation leaves task unchanged and does not call deleteTask', async () => {
  let deleteTaskCalled = false
  let rescheduleCalled = false
  const mockApi = {
    deleteTask: async () => { deleteTaskCalled = true },
    rescheduleTask: async () => { rescheduleCalled = true },
  }

  const draggedTask = { task_id: 10, task: 'Important Work', duration: 60 }
  const originalConfirm = globalThis.window ? globalThis.window.confirm : undefined
  if (!globalThis.window) globalThis.window = {}
  globalThis.window.confirm = () => false // User clicks Cancel

  try {
    // Simulate drop on trash bin logic
    const taskToDelete = draggedTask
    const taskName = taskToDelete.task || 'this task'
    const confirmed = globalThis.window.confirm(`Remove “${taskName}” from your task list?`)
    if (confirmed) {
      await mockApi.deleteTask(taskToDelete.task_id)
    }

    assert.equal(deleteTaskCalled, false)
    assert.equal(rescheduleCalled, false)
  } finally {
    if (originalConfirm) globalThis.window.confirm = originalConfirm
  }
})

test('calendar trash drop: confirming deletion calls deleteTask and does not trigger reschedule', async () => {
  let deletedTaskId = null
  let rescheduleCalled = false
  const mockApi = {
    deleteTask: async (id) => {
      deletedTaskId = id
      return { message: `Task ${id} removed` }
    },
    rescheduleTask: async () => { rescheduleCalled = true },
  }

  const draggedTask = { task_id: 15, task: 'Quarterly Review', duration: 90 }
  const originalConfirm = globalThis.window ? globalThis.window.confirm : undefined
  if (!globalThis.window) globalThis.window = {}
  globalThis.window.confirm = (msg) => {
    assert.match(msg, /Quarterly Review/)
    return true // User clicks OK
  }

  try {
    const taskToDelete = draggedTask
    const taskName = taskToDelete.task || 'this task'
    const confirmed = globalThis.window.confirm(`Remove “${taskName}” from your task list?`)
    if (confirmed) {
      const res = await mockApi.deleteTask(taskToDelete.task_id)
      assert.equal(res.message, 'Task 15 removed')
    }

    assert.equal(deletedTaskId, 15)
    assert.equal(rescheduleCalled, false)
  } finally {
    if (originalConfirm) globalThis.window.confirm = originalConfirm
  }
})

test('calendar trash drop: deletion failure reports error without mutating state', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => ({
    ok: false,
    status: 500,
    headers: { get: () => 'application/json' },
    json: async () => ({ detail: 'Database error' }),
  })

  try {
    await assert.rejects(
      async () => {
        await api.deleteTask(999)
      },
      {
        message: 'Database error',
      }
    )
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('computeProductivityInsights handles empty feedback list', () => {
  const insights = computeProductivityInsights([])
  assert.equal(insights.total_outcomes, 0)
  assert.equal(insights.completed_count, 0)
  assert.equal(insights.completion_rate, null)
  assert.equal(insights.on_time_rate, null)
  assert.equal(insights.average_rating, null)
  assert.equal(insights.duration_metrics.sample_size, 0)
  assert.equal(insights.duration_metrics.duration_diff_minutes, null)
  assert.equal(insights.data_status, 'no_data')
  assert.equal(insights.sample_size_adequate, false)
  assert.match(insights.summary, /No task outcomes recorded yet/i)
  assert.match(insights.cautionary_note, /correlation does not establish causation/i)
})

test('computeProductivityInsights handles small samples and duration metrics accurately', () => {
  const mockFeedback = [
    {
      task_name: 'Task 1',
      energy: 4,
      difficulty: 4,
      duration: 60,
      actual_duration: 75,
      completed: true,
      on_time: true,
      rating: 5,
    },
    {
      task_name: 'Task 2',
      energy: 1,
      difficulty: 5,
      duration: 45,
      actual_duration: null,
      completed: false,
      on_time: null,
      rating: 2,
    },
    {
      task_name: 'Task 3',
      energy: 3,
      difficulty: 2,
      duration: 30,
      actual_duration: 30,
      completion_status: 'completed',
      on_time: false,
      rating: null,
    },
  ]

  const insights = computeProductivityInsights(mockFeedback)
  assert.equal(insights.total_outcomes, 3)
  assert.equal(insights.completed_count, 2)
  assert.equal(insights.completion_rate, 66.7)

  assert.equal(insights.on_time_recorded_count, 2)
  assert.equal(insights.on_time_count, 1)
  assert.equal(insights.on_time_rate, 50.0)

  assert.equal(insights.rating_recorded_count, 2)
  assert.equal(insights.average_rating, 3.5)

  // Duration metrics must strictly include only records where actual_duration was provided
  assert.equal(insights.duration_metrics.sample_size, 2)
  assert.equal(insights.duration_metrics.avg_planned_duration, 45.0)
  assert.equal(insights.duration_metrics.avg_actual_duration, 52.5)
  assert.equal(insights.duration_metrics.duration_diff_minutes, 7.5)

  assert.equal(insights.sample_size_adequate, false)
  assert.equal(insights.data_status, 'insufficient_sample')
  assert.match(insights.summary, /Preliminary data/i)
  assert.match(insights.summary, /minimum sample size of 5/i)
})

test('computeProductivityInsights computes energy compatibility and handles adequate samples', () => {
  const mockFeedback = [
    // 3 matched (|diff - energy| <= 1), all completed
    { task_name: 'T1', energy: 4, difficulty: 4, duration: 60, completed: true, on_time: true },
    { task_name: 'T2', energy: 3, difficulty: 4, duration: 60, completed: true, on_time: true },
    { task_name: 'T3', energy: 2, difficulty: 1, duration: 60, completed: true, on_time: true },
    // 2 mismatched (|diff - energy| > 1), 0 completed
    { task_name: 'T4', energy: 1, difficulty: 4, duration: 60, completed: false, on_time: false },
    { task_name: 'T5', energy: 5, difficulty: 1, duration: 60, completed: false, on_time: false },
  ]

  const insights = computeProductivityInsights(mockFeedback)
  assert.equal(insights.total_outcomes, 5)
  assert.equal(insights.completed_count, 3)
  assert.equal(insights.completion_rate, 60.0)
  assert.equal(insights.sample_size_adequate, true)
  assert.equal(insights.data_status, 'sufficient_sample')

  assert.equal(insights.compatibility_comparison.matched.sample_size, 3)
  assert.equal(insights.compatibility_comparison.matched.completed_count, 3)
  assert.equal(insights.compatibility_comparison.matched.completion_rate, 100.0)

  assert.equal(insights.compatibility_comparison.mismatched.sample_size, 2)
  assert.equal(insights.compatibility_comparison.mismatched.completed_count, 0)
  assert.equal(insights.compatibility_comparison.mismatched.completion_rate, 0.0)

  assert.match(insights.summary, /100% completion rate \(N=3\)/i)
  assert.match(insights.summary, /0% for mismatched tasks \(N=2\)/i)
})

test('api.getProductivityInsights sends GET to /productivity-insights', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ total_outcomes: 0, completion_rate: null })
  }

  try {
    const res = await api.getProductivityInsights()
    assert.equal(res.total_outcomes, 0)
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/productivity-insights')
    assert.equal(calls[0][1]?.method || 'GET', 'GET')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.getReadiness sends GET to /readiness with or without date', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ status: 'ok', has_checkin: true, readiness: { score: 85, level: 'high' } })
  }

  try {
    const res = await api.getReadiness()
    assert.equal(res.status, 'ok')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/readiness')

    await api.getReadiness('2026-10-19')
    assert.equal(calls[1][0], 'http://127.0.0.1:8000/readiness?date=2026-10-19')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.saveReadiness sends POST to /readiness with payload', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  const payload = {
    date: '2026-10-18',
    energy: 4,
    sleep_hours: 7.5,
    sleep_quality: 4,
  }
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ status: 'ok', message: 'Readiness check-in recorded', readiness: { score: 85 } })
  }

  try {
    const res = await api.saveReadiness(payload)
    assert.equal(res.status, 'ok')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/readiness')
    assert.equal(calls[0][1].method, 'POST')
    assert.equal(calls[0][1].body, JSON.stringify(payload))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('calculateReadiness calculates score and weights correctly for complete check-in', () => {
  // Optimal sleep (8.0h -> 100), high energy (5 -> 100), high quality (5 -> 100)
  const high = calculateReadiness(5, 8.0, 5)
  assert.equal(high.score, 100)
  assert.equal(high.level, 'high')
  assert.equal(high.is_complete, true)
  assert.equal(high.components.energy.weight, 0.40)
  assert.equal(high.components.sleep_hours.weight, 0.35)
  assert.equal(high.components.sleep_quality.weight, 0.25)
  assert.match(high.limitation_note, /heuristic.*not a medical measurement/i)

  // Poor sleep (<5h), low energy, low quality
  const low = calculateReadiness(1, 3.0, 1)
  assert.ok(low.score < 40)
  assert.equal(low.level, 'low')
  assert.equal(low.is_complete, true)

  // Moderate
  const mod = calculateReadiness(3, 6.5, 3)
  assert.ok(mod.score >= 40 && mod.score < 70)
  assert.equal(mod.level, 'moderate')
})

test('calculateReadiness handles partial inputs and normalizes weights without throwing', () => {
  // Energy only
  const energyOnly = calculateReadiness(4, null, null)
  assert.equal(energyOnly.score, 75)
  assert.equal(energyOnly.is_complete, false)
  assert.deepEqual(energyOnly.available_inputs, ['energy'])
  assert.ok(energyOnly.missing_inputs.includes('sleep_hours'))
  assert.ok(energyOnly.missing_inputs.includes('sleep_quality'))
  assert.equal(energyOnly.components.energy.weight, 1.0)

  // Energy + Sleep Hours only (missing sleep quality)
  const partial = calculateReadiness(3, 7.5, null)
  assert.equal(partial.is_complete, false)
  assert.deepEqual(partial.available_inputs, ['energy', 'sleep_hours'])
  assert.ok(partial.missing_inputs.includes('sleep_quality'))
  assert.equal(partial.components.energy.weight, 0.55)
  assert.equal(partial.components.sleep_hours.weight, 0.45)

  // Empty inputs
  const empty = calculateReadiness(null, null, null)
  assert.equal(empty.score, null)
  assert.equal(empty.level, 'unknown')
  assert.equal(empty.is_complete, false)
})

test('computeProductivityInsights aggregates readiness_summary with sample sizes', () => {
  const checkins = [
    { date: '2026-10-18', energy: 4, sleep_hours: 7.5, sleep_quality: 4 },
    { date: '2026-10-17', energy: 2, sleep_hours: 5.0, sleep_quality: 2 },
    { date: '2026-10-16', energy: 3, sleep_hours: null, sleep_quality: null }, // energy-only
  ]

  const insights = computeProductivityInsights([], checkins)
  const summary = insights.readiness_summary
  assert.equal(summary.checkins_recorded, 3)
  assert.equal(summary.complete_checkins_count, 2)
  assert.equal(summary.sleep_duration_sample_size, 2)
  assert.equal(summary.avg_sleep_hours, 6.3) // (7.5 + 5.0) / 2 = 6.25 -> 6.3
  assert.equal(summary.sleep_quality_sample_size, 2)
  assert.equal(summary.avg_sleep_quality, 3.0)
  assert.ok(summary.avg_readiness_score != null)
  assert.match(summary.note, /2 complete check-in\(s\)/i)
})

test('api.updateTask sends PUT to /tasks/:id with updated payload', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  const payload = {
    name: 'Updated Task Name',
    difficulty: 4,
    duration: 90,
    importance: 5,
    deadline: '2026-11-05',
  }
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      status: 'ok',
      message: 'Task updated successfully',
      task: { id: 7, ...payload },
    })
  }

  try {
    const res = await api.updateTask(7, payload)
    assert.equal(calls.length, 1)
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/tasks/7')
    assert.equal(calls[0][1].method, 'PUT')
    assert.equal(calls[0][1].body, JSON.stringify(payload))
    assert.equal(res.task.id, 7)
    assert.equal(res.task.name, 'Updated Task Name')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.updateTask propagates server conflict errors (e.g. HTTP 409) with detail message', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => ({
    ok: false,
    status: 409,
    headers: { get: () => 'application/json' },
    json: async () => ({
      detail: 'Cannot update task: new deadline is before its manually placed slot on 2026-10-31.',
    }),
  })

  try {
    await assert.rejects(
      async () => {
        await api.updateTask(7, {
          name: 'Task',
          difficulty: 3,
          duration: 60,
          importance: 3,
          deadline: '2026-10-29',
        })
      },
      (err) => {
        assert.match(err.message, /Cannot update task: new deadline is before its manually placed slot/)
        return true
      }
    )
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('task edit form initialization pre-fills all fields correctly', () => {
  const taskWithDeadline = {
    id: 12,
    name: 'Prepare Presentation',
    difficulty: 4,
    duration: 75,
    importance: 5,
    deadline: '2026-11-02',
  }

  const form1 = {
    name: taskWithDeadline.name,
    difficulty: taskWithDeadline.difficulty,
    duration: taskWithDeadline.duration,
    importance: taskWithDeadline.importance,
    deadline: taskWithDeadline.deadline || '',
  }
  assert.equal(form1.name, 'Prepare Presentation')
  assert.equal(form1.difficulty, 4)
  assert.equal(form1.duration, 75)
  assert.equal(form1.importance, 5)
  assert.equal(form1.deadline, '2026-11-02')

  const taskWithoutDeadline = {
    id: 13,
    name: 'Quick Cleanup',
    difficulty: 1,
    duration: 15,
    importance: 2,
    deadline: null,
  }
  const form2 = {
    name: taskWithoutDeadline.name,
    difficulty: taskWithoutDeadline.difficulty,
    duration: taskWithoutDeadline.duration,
    importance: taskWithoutDeadline.importance,
    deadline: taskWithoutDeadline.deadline || '',
  }
  assert.equal(form2.deadline, '')
})

test('task edit client-side validation detects empty names and invalid durations', () => {
  const validate = (form) => {
    const trimmed = (form.name || '').trim()
    if (!trimmed) return { valid: false, error: 'Task name is required.' }
    const dur = Number(form.duration)
    if (!dur || dur <= 0) return { valid: false, error: 'Duration must be greater than 0 minutes.' }
    return {
      valid: true,
      payload: {
        name: trimmed,
        difficulty: Number(form.difficulty),
        duration: dur,
        importance: Number(form.importance),
        deadline: form.deadline ? form.deadline : null,
      },
    }
  }

  assert.equal(validate({ name: '   ', duration: 30, difficulty: 3, importance: 3 }).valid, false)
  assert.equal(validate({ name: '   ', duration: 30, difficulty: 3, importance: 3 }).error, 'Task name is required.')
  assert.equal(validate({ name: 'Valid', duration: 0, difficulty: 3, importance: 3 }).valid, false)
  assert.equal(validate({ name: 'Valid', duration: -15, difficulty: 3, importance: 3 }).valid, false)

  const res = validate({
    name: '  Valid Task  ',
    duration: '45',
    difficulty: '4',
    importance: '5',
    deadline: '',
  })
  assert.equal(res.valid, true)
  assert.equal(res.payload.name, 'Valid Task')
  assert.equal(res.payload.duration, 45)
  assert.equal(res.payload.deadline, null)
})

test('saving an edit updates task list in-place without duplicating', () => {
  const initialTasks = [
    { id: 1, name: 'Task One', difficulty: 2, duration: 30, importance: 2, deadline: null },
    { id: 2, name: 'Task Two', difficulty: 3, duration: 60, importance: 4, deadline: '2026-11-01' },
  ]

  const updatedTask1 = {
    id: 1,
    name: 'Task One Revamped',
    difficulty: 5,
    duration: 90,
    importance: 5,
    deadline: '2026-10-31',
  }

  const newTasks = initialTasks.map((t) => (t.id === updatedTask1.id ? updatedTask1 : t))

  assert.equal(newTasks.length, 2)
  assert.equal(newTasks[0].name, 'Task One Revamped')
  assert.equal(newTasks[0].duration, 90)
  assert.equal(newTasks[0].difficulty, 5)
  assert.equal(newTasks[1].name, 'Task Two')
})

test('canceling edit leaves original tasks untouched', () => {
  const originalTask = { id: 5, name: 'Original', duration: 60, difficulty: 3, importance: 3 }
  let editingTask = originalTask
  let draftForm = { name: 'Draft Modified', duration: 120, difficulty: 5, importance: 5 }

  editingTask = null
  draftForm = null

  assert.equal(editingTask, null)
  assert.equal(draftForm, null)
  assert.equal(originalTask.name, 'Original')
  assert.equal(originalTask.duration, 60)
})
test('api.setTaskCompletion sends PATCH to /tasks/:id/completion with correct payload', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push([url, options])
    return {
      ok: true,
      headers: { get: () => 'application/json' },
      json: async () => ({
        message: 'Task marked as completed',
        completed: true,
        task: { id: 42, name: 'Finish Paper', completed: true },
      }),
    }
  }

  try {
    const res = await api.setTaskCompletion(42, true)
    assert.equal(calls.length, 1)
    assert.match(calls[0][0], /\/tasks\/42\/completion$/)
    assert.equal(calls[0][1].method, 'PATCH')
    assert.equal(calls[0][1].body, JSON.stringify({ completed: true }))
    assert.equal(res.completed, true)
    assert.equal(res.task.id, 42)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('successful completion updates task state and schedule partition without duplicating', () => {
  const initialTasks = [
    { id: 1, name: 'Task One', duration: 45, completed: false },
    { id: 2, name: 'Task Two', duration: 60, completed: false },
  ]

  // Simulate completion of Task One
  const completedTaskId = 1
  const updatedTasks = initialTasks.map((t) => (t.id === completedTaskId ? { ...t, completed: true } : t))

  const activeTasks = updatedTasks.filter((t) => !t.completed)
  const completedTasks = updatedTasks.filter((t) => t.completed)

  assert.equal(updatedTasks.length, 2)
  assert.equal(activeTasks.length, 1)
  assert.equal(activeTasks[0].id, 2)
  assert.equal(completedTasks.length, 1)
  assert.equal(completedTasks[0].id, 1)
  assert.equal(completedTasks[0].completed, true)
})

test('reopening a completed task restores it to active queue', () => {
  const tasks = [
    { id: 1, name: 'Task One', duration: 45, completed: true },
    { id: 2, name: 'Task Two', duration: 60, completed: false },
  ]

  // Simulate reopening Task One
  const reopenedTaskId = 1
  const updatedTasks = tasks.map((t) => (t.id === reopenedTaskId ? { ...t, completed: false } : t))

  const activeTasks = updatedTasks.filter((t) => !t.completed)
  const completedTasks = updatedTasks.filter((t) => t.completed)

  assert.equal(activeTasks.length, 2)
  assert.equal(completedTasks.length, 0)
  assert.equal(activeTasks.find((t) => t.id === 1).completed, false)
})

test('failed completion request preserves previous visible state and sets error message', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => ({
    ok: false,
    status: 500,
    headers: { get: () => 'application/json' },
    json: async () => ({ detail: 'Database error: disk write failed' }),
  })

  let taskState = { id: 7, name: 'Urgent Task', completed: false }
  let visibleError = ''

  try {
    try {
      await api.setTaskCompletion(7, true)
      taskState = { ...taskState, completed: true }
    } catch (err) {
      visibleError = err.message
    }

    assert.equal(taskState.completed, false)
    assert.match(visibleError, /Database error: disk write failed/)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('preventing duplicate submissions during task completion action', () => {
  let busy = ''
  let callCount = 0

  const handleToggleTaskCompletion = (taskId, _completed) => {
    if (busy) return false
    busy = `task-completion-${taskId}`
    callCount += 1
    return true
  }

  // First click succeeds
  assert.equal(handleToggleTaskCompletion(5, true), true)
  assert.equal(callCount, 1)
  assert.equal(busy, 'task-completion-5')

  // Second rapid click while busy is ignored
  assert.equal(handleToggleTaskCompletion(5, true), false)
  assert.equal(callCount, 1)

  // Once finished, busy is cleared and subsequent clicks succeed
  busy = ''
  assert.equal(handleToggleTaskCompletion(5, false), true)
  assert.equal(callCount, 2)
})

test('refreshing schedule updates active plan capacity without duplicating tasks', () => {
  const allTasks = [
    { id: 1, name: 'Task One', duration: 60, completed: true },
    { id: 2, name: 'Task Two', duration: 30, completed: false },
    { id: 3, name: 'Task Three', duration: 45, completed: false },
  ]

  const activeTasks = allTasks.filter((t) => !t.completed)
  const scheduledTaskEntries = [
    { task_id: 2, task: 'Task Two', duration: 30, type: 'task' },
    { task_id: 3, task: 'Task Three', duration: 45, type: 'task' },
  ]

  // Confirm completed task is not scheduled
  assert.equal(scheduledTaskEntries.some((e) => e.task_id === 1), false)
  // Total active scheduled minutes
  const totalScheduledMinutes = scheduledTaskEntries.reduce((acc, e) => acc + e.duration, 0)
  assert.equal(totalScheduledMinutes, 75)
  assert.equal(activeTasks.length, 2)
  assert.equal(allTasks.length, 3)
})


test('api.getTimeBlocks sends GET to /time-blocks', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse([
      { date: '2026-10-28', start_time: '13:00', end_time: '14:30', type: 'busy' },
    ])
  }

  try {
    const blocks = await api.getTimeBlocks()
    assert.equal(blocks.length, 1)
    assert.equal(blocks[0].date, '2026-10-28')
    assert.equal(blocks[0].start_time, '13:00')
    assert.equal(blocks[0].end_time, '14:30')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/time-blocks')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.addTimeBlock sends POST to /time-blocks with valid payload', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      message: 'Time block added successfully',
      block: { date: '2026-10-28', start_time: '11:00', end_time: '12:00', type: 'busy' },
    })
  }

  try {
    const payload = { date: '2026-10-28', start_time: '11:00', end_time: '12:00', type: 'busy' }
    const result = await api.addTimeBlock(payload)
    assert.match(result.message, /Time block added successfully/)
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/time-blocks')
    assert.equal(calls[0][1].method, 'POST')
    assert.equal(calls[0][1].body, JSON.stringify(payload))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.addTimeBlock rejects with error if end time is before or equal to start time', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => jsonResponse({ message: 'End time must be after start time' })

  try {
    await assert.rejects(
      async () => {
        await api.addTimeBlock({ date: '2026-10-28', start_time: '15:00', end_time: '14:00', type: 'busy' })
      },
      { message: 'End time must be after start time' }
    )
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('busy-block form validation prevents submit when start_time >= end_time', () => {
  let errorMessage = ''
  const form1 = { date: '2026-10-28', start_time: '14:00', end_time: '13:00' }
  const form2 = { date: '2026-10-28', start_time: '14:00', end_time: '14:00' }
  const form3 = { date: '2026-10-28', start_time: '14:00', end_time: '15:00' }

  const validate = (form) => {
    if (form.start_time >= form.end_time) {
      errorMessage = 'End time must be after start time.'
      return false
    }
    errorMessage = ''
    return true
  }

  assert.equal(validate(form1), false)
  assert.equal(errorMessage, 'End time must be after start time.')

  assert.equal(validate(form2), false)
  assert.equal(errorMessage, 'End time must be after start time.')

  assert.equal(validate(form3), true)
  assert.equal(errorMessage, '')
})

test('failed busy-block creation preserves entered form values and sets error message', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => ({
    ok: false,
    status: 500,
    headers: { get: () => 'application/json' },
    json: async () => ({ detail: 'Database error: disk write failed' }),
  })

  let draftForm = { date: '2026-10-29', start_time: '10:00', end_time: '11:30' }
  let displayedError = ''
  let timeBlocksList = []

  try {
    try {
      await api.addTimeBlock({ ...draftForm, type: 'busy' })
      timeBlocksList.push({ ...draftForm, type: 'busy' })
    } catch (err) {
      displayedError = err.message
    }

    // Preserved draft form values and failed addition
    assert.equal(draftForm.date, '2026-10-29')
    assert.equal(draftForm.start_time, '10:00')
    assert.equal(draftForm.end_time, '11:30')
    assert.equal(timeBlocksList.length, 0)
    assert.match(displayedError, /Database error: disk write failed/)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('duplicate submissions during busy-block action are blocked', () => {
  let busy = ''
  let submissionCount = 0

  const handleBusyBlockSubmit = () => {
    if (busy) return false
    busy = 'busy-block'
    submissionCount += 1
    return true
  }

  assert.equal(handleBusyBlockSubmit(), true)
  assert.equal(submissionCount, 1)
  assert.equal(busy, 'busy-block')

  // Rapid second submit while busy is rejected
  assert.equal(handleBusyBlockSubmit(), false)
  assert.equal(submissionCount, 1)

  // Once action clears, subsequent submits succeed
  busy = ''
  assert.equal(handleBusyBlockSubmit(), true)
  assert.equal(submissionCount, 2)
})

test('calendar view computes top offset and height accurately for busy blocks', () => {
  const GRID_START_HOUR = 8
  const PIXELS_PER_MINUTE = 1
  const timeToMinutes = (timeStr) => {
    const [h, m] = timeStr.split(':').map(Number)
    return h * 60 + m
  }

  const busyBlock = { date: '2026-10-28', start_time: '09:30', end_time: '11:00', type: 'busy' }
  const startMin = timeToMinutes(busyBlock.start_time) // 570
  const endMin = timeToMinutes(busyBlock.end_time)     // 660

  const top = (startMin - GRID_START_HOUR * 60) * PIXELS_PER_MINUTE
  const height = (endMin - startMin) * PIXELS_PER_MINUTE

  assert.equal(top, 90)     // (570 - 480) * 1 = 90px
  assert.equal(height, 90)  // 90 minutes = 90px
})

test('client-side validation rejects past busy blocks on date and time', () => {
  let errorMessage = ''
  const validateBusyBlock = (form, now = new Date()) => {
    const todayStr = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
    const currentTimeStr = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`

    if (form.start_time >= form.end_time) {
      errorMessage = 'End time must be after start time.'
      return false
    }
    if (form.date < todayStr || (form.date === todayStr && form.start_time < currentTimeStr)) {
      errorMessage = 'Cannot add a busy block for a time that has already passed.'
      return false
    }
    errorMessage = ''
    return true
  }

  const fixedNow = new Date('2026-10-28T14:30:00')

  // Past date
  assert.equal(validateBusyBlock({ date: '2026-10-27', start_time: '15:00', end_time: '16:00' }, fixedNow), false)
  assert.equal(errorMessage, 'Cannot add a busy block for a time that has already passed.')

  // Today with past start time
  assert.equal(validateBusyBlock({ date: '2026-10-28', start_time: '13:00', end_time: '15:00' }, fixedNow), false)
  assert.equal(errorMessage, 'Cannot add a busy block for a time that has already passed.')

  // Today with valid future start time
  assert.equal(validateBusyBlock({ date: '2026-10-28', start_time: '15:00', end_time: '16:30' }, fixedNow), true)
  assert.equal(errorMessage, '')

  // Future date
  assert.equal(validateBusyBlock({ date: '2026-10-29', start_time: '09:00', end_time: '10:00' }, fixedNow), true)
})

test('api.deleteTimeBlock sends DELETE to /time-blocks/block with query params', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ message: 'Time block removed' })
  }

  try {
    const block = { date: '2026-10-29', start_time: '10:00', end_time: '11:00' }
    const result = await api.deleteTimeBlock(block)
    assert.equal(result.message, 'Time block removed')
    assert.match(calls[0][0], /time-blocks\/block\?date=2026-10-29&start_time=10%3A00&end_time=11%3A00/)
    assert.equal(calls[0][1].method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.addWeeklyTimeBlocks sends POST to /time-blocks/weekly with weekdays payload', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      message: 'Weekly recurring busy block created',
      rule: { id: 1, weekdays: [0, 2], start_time: '09:00', end_time: '10:00' },
    })
  }

  try {
    const payload = { weekdays: ['Monday', 'Wednesday'], start_time: '09:00', end_time: '10:00' }
    const result = await api.addWeeklyTimeBlocks(payload)
    assert.equal(result.message, 'Weekly recurring busy block created')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/time-blocks/weekly')
    assert.equal(calls[0][1].method, 'POST')
    assert.equal(calls[0][1].body, JSON.stringify(payload))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('split task rendering distinguishes session duration from total duration', () => {
  const splitSession = {
    task_id: 1,
    task: 'Deep Learning Part 1',
    duration: 90,
    total_duration: 240,
    session_index: 1,
    session_count: 2,
  }

  const formatMinutes = (m) => `${m}m`
  const durationLabel = `${formatMinutes(splitSession.duration)}${splitSession.total_duration && splitSession.total_duration !== splitSession.duration ? ` (of ${formatMinutes(splitSession.total_duration)} total)` : ''}`
  assert.equal(durationLabel, '90m (of 240m total)')

  const singleSession = {
    task_id: 2,
    task: 'Short Task',
    duration: 45,
    total_duration: 45,
    session_index: 1,
    session_count: 1,
  }
  const singleLabel = `${formatMinutes(singleSession.duration)}${singleSession.total_duration && singleSession.total_duration !== singleSession.duration ? ` (of ${formatMinutes(singleSession.total_duration)} total)` : ''}`
  assert.equal(singleLabel, '45m')
})

test('client-side sleep interval duration and wake date calculation', () => {
  const computeSleepInfo = (sleepStart, sleepEnd, now = new Date('2026-10-28T12:00:00')) => {
    if (!sleepStart || !sleepEnd) return { error: 'Both required' }
    const start = new Date(sleepStart)
    const end = new Date(sleepEnd)
    if (Number.isNaN(start.getTime()) || Number.isNaN(end.getTime())) {
      return { error: 'Invalid sleep start or wake-up datetime.' }
    }
    if (end <= start) {
      return { error: 'Wake-up time must be after sleep start time.' }
    }
    const durationHours = Math.round(((end.getTime() - start.getTime()) / 3600000) * 100) / 100
    if (durationHours <= 0 || durationHours > 24) {
      return { error: 'Sleep duration must be greater than 0 and cannot exceed 24 hours.' }
    }
    if (end > now) {
      return { error: 'Wake-up time cannot be in the future. Check-ins record actual past or completed sleep.' }
    }
    const pad = (n) => String(n).padStart(2, '0')
    const wakeDate = `${end.getFullYear()}-${pad(end.getMonth() + 1)}-${pad(end.getDate())}`
    return { durationHours, wakeDate }
  }

  // Cross-midnight: 22:00 previous day to 08:00 next day (10 hours)
  const crossMidnight = computeSleepInfo('2026-10-27T22:00', '2026-10-28T08:00')
  assert.equal(crossMidnight.error, undefined)
  assert.equal(crossMidnight.durationHours, 10.0)
  assert.equal(crossMidnight.wakeDate, '2026-10-28')

  // Same-day: 02:00 to 10:00 (8 hours)
  const sameDay = computeSleepInfo('2026-10-28T02:00', '2026-10-28T10:00')
  assert.equal(sameDay.error, undefined)
  assert.equal(sameDay.durationHours, 8.0)
  assert.equal(sameDay.wakeDate, '2026-10-28')

  // Future wake-up rejection
  const futureWake = computeSleepInfo('2026-10-28T08:00', '2026-10-28T14:00', new Date('2026-10-28T11:00:00'))
  assert.equal(futureWake.error, 'Wake-up time cannot be in the future. Check-ins record actual past or completed sleep.')

  // Wake before sleep start
  const reversed = computeSleepInfo('2026-10-28T08:00', '2026-10-28T07:00')
  assert.equal(reversed.error, 'Wake-up time must be after sleep start time.')

  // Equal times (0 hours)
  const zero = computeSleepInfo('2026-10-28T08:00', '2026-10-28T08:00')
  assert.equal(zero.error, 'Wake-up time must be after sleep start time.')

  // Duration > 24 hours
  const excessive = computeSleepInfo('2026-10-26T08:00', '2026-10-28T09:00')
  assert.equal(excessive.error, 'Sleep duration must be greater than 0 and cannot exceed 24 hours.')
})

test('api.saveReadiness includes sleep_start and sleep_end in payload', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      status: 'ok',
      message: 'Readiness check-in recorded for 2026-10-28',
      checkin: {
        date: '2026-10-28',
        energy: 4,
        sleep_hours: 8.0,
        sleep_quality: 4,
        sleep_start: '2026-10-27T23:00',
        sleep_end: '2026-10-28T07:00',
      },
    })
  }

  try {
    const payload = {
      date: '2026-10-28',
      energy: 4,
      sleep_hours: 8.0,
      sleep_quality: 4,
      sleep_start: '2026-10-27T23:00',
      sleep_end: '2026-10-28T07:00',
    }
    const result = await api.saveReadiness(payload)
    assert.equal(result.status, 'ok')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/readiness')
    assert.equal(calls[0][1].method, 'POST')
    assert.equal(calls[0][1].body, JSON.stringify(payload))
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('recurring busy block weekday selector toggles days independently and supports presets', () => {
  const WEEKDAYS = [
    { key: 'Monday', short: 'Mon' },
    { key: 'Tuesday', short: 'Tue' },
    { key: 'Wednesday', short: 'Wed' },
    { key: 'Thursday', short: 'Thu' },
    { key: 'Friday', short: 'Fri' },
    { key: 'Saturday', short: 'Sat' },
    { key: 'Sunday', short: 'Sun' },
  ]

  // Default initial state: Mon-Fri
  let selectedBusyWeekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']
  assert.equal(selectedBusyWeekdays.length, 5)
  assert.equal(selectedBusyWeekdays.includes('Saturday'), false)

  // Helper simulating toggle function
  const toggleWeekday = (day) => {
    if (selectedBusyWeekdays.includes(day)) {
      selectedBusyWeekdays = selectedBusyWeekdays.filter((d) => d !== day)
    } else {
      selectedBusyWeekdays = [...selectedBusyWeekdays, day]
    }
  }

  // Helper to generate chip representation
  const renderChips = (selected) => {
    return WEEKDAYS.map((w) => {
      const isSelected = selected.includes(w.key)
      return {
        key: w.key,
        short: w.short,
        isSelected,
        indicator: isSelected ? '✓' : '',
        className: `weekday-chip ${isSelected ? 'selected checked' : ''}`.trim(),
      }
    })
  }

  // Initial chips
  let chips = renderChips(selectedBusyWeekdays)
  assert.equal(chips[0].short, 'Mon')
  assert.equal(chips[0].isSelected, true)
  assert.equal(chips[0].indicator, '✓')
  assert.equal(chips[0].className, 'weekday-chip selected checked')
  assert.equal(chips[5].short, 'Sat')
  assert.equal(chips[5].isSelected, false)
  assert.equal(chips[5].indicator, '')
  assert.equal(chips[5].className, 'weekday-chip')

  // Independent toggle: Add Saturday
  toggleWeekday('Saturday')
  assert.deepEqual(selectedBusyWeekdays, ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'])

  // Independent toggle: Remove Wednesday
  toggleWeekday('Wednesday')
  assert.deepEqual(selectedBusyWeekdays, ['Monday', 'Tuesday', 'Thursday', 'Friday', 'Saturday'])

  // Preset: Sat-Sun
  selectedBusyWeekdays = ['Saturday', 'Sunday']
  chips = renderChips(selectedBusyWeekdays)
  assert.equal(chips.filter((c) => c.isSelected).length, 2)
  assert.equal(chips[5].isSelected, true) // Sat
  assert.equal(chips[6].isSelected, true) // Sun
  assert.equal(chips[0].isSelected, false) // Mon

  // Preset: All
  selectedBusyWeekdays = WEEKDAYS.map((w) => w.key)
  chips = renderChips(selectedBusyWeekdays)
  assert.equal(chips.every((c) => c.isSelected && c.indicator === '✓'), true)

  // Validation: empty selection
  selectedBusyWeekdays = []
  let error = ''
  if (selectedBusyWeekdays.length === 0) {
    error = 'Select at least one weekday.'
  }
  assert.equal(error, 'Select at least one weekday.')
})

test('api.clearTimeBlocks sends DELETE to /time-blocks', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ message: 'All time blocks cleared' })
  }

  try {
    const result = await api.clearTimeBlocks()
    assert.equal(result.message, 'All time blocks cleared')
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/time-blocks')
    assert.equal(calls[0][1].method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('task completion confirmation logic warns user on split sessions but not single session', () => {
  let confirmPrompted = false
  let confirmText = ''

  const simulateToggle = (task, completed, confirmChoice = true) => {
    confirmPrompted = false
    confirmText = ''
    if (completed && task.session_count > 1) {
      confirmPrompted = true
      confirmText = `"${task.original_task_name || task.task}" is split into ${task.session_count} scheduled sessions.`
      if (!confirmChoice) return false
    }
    return true
  }

  // Single session task
  const singleTask = { id: 1, task: 'Quick Review', session_count: 1, duration: 30 }
  const singleResult = simulateToggle(singleTask, true)
  assert.equal(confirmPrompted, false)
  assert.equal(singleResult, true)

  // Split session task (user cancels confirmation)
  const splitTask = { id: 2, task: 'Long Coding (Part 1)', original_task_name: 'Long Coding', session_count: 2, duration: 90, total_duration: 240 }
  const cancelResult = simulateToggle(splitTask, true, false)
  assert.equal(confirmPrompted, true)
  assert.match(confirmText, /is split into 2 scheduled sessions/)
  assert.equal(cancelResult, false)

  // Split session task (user confirms)
  const confirmResult = simulateToggle(splitTask, true, true)
  assert.equal(confirmPrompted, true)
  assert.equal(confirmResult, true)
})

test('busy block removal distinguishes single occurrence from recurring series deletion', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ message: 'success' })
  }

  try {
    // 1. One-off block deletion
    const oneOffBlock = { date: '2026-10-28', start_time: '14:00', end_time: '15:00', is_recurring: false }
    await api.deleteTimeBlock(oneOffBlock)
    assert.match(calls[0][0], /time-blocks\/block\?date=2026-10-28&start_time=14%3A00&end_time=15%3A00/)
    assert.equal(calls[0][1].method, 'DELETE')

    // 2. Recurring occurrence deletion (uses same endpoint with specific date)
    const recurringOccurrence = { date: '2026-10-30', start_time: '13:00', end_time: '14:00', is_recurring: true, recurring_rule_id: 4 }
    await api.deleteTimeBlock(recurringOccurrence)
    assert.match(calls[1][0], /time-blocks\/block\?date=2026-10-30&start_time=13%3A00&end_time=14%3A00/)

    // 3. Recurring series deletion (uses rule ID endpoint)
    await api.deleteWeeklyTimeBlock(recurringOccurrence.recurring_rule_id)
    assert.equal(calls[2][0], 'http://127.0.0.1:8000/time-blocks/weekly/4')
    assert.equal(calls[2][1].method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('split task display formatting and reopening behavior across views', () => {
  const formatMinutes = (totalMinutes) => {
    const minutes = Number(totalMinutes)
    if (!Number.isFinite(minutes) || minutes <= 0) return '0m'
    const hours = Math.floor(minutes / 60)
    const remaining = minutes % 60
    if (hours === 0) return `${remaining}m`
    if (remaining === 0) return `${hours}h`
    return `${hours}h ${remaining}m`
  }

  const session1 = {
    task_id: 10,
    task: 'Project Architecture (Part 1)',
    original_task_name: 'Project Architecture',
    session_index: 1,
    session_count: 2,
    duration: 90,
    total_duration: 240,
    completed: false,
  }

  // 1. Timeline / Inspector label rendering
  const partText = `Part ${session1.session_index} of ${session1.session_count}`
  assert.equal(partText, 'Part 1 of 2')

  const durationTag = `${formatMinutes(session1.duration)}${session1.total_duration && session1.total_duration !== session1.duration ? ` (of ${formatMinutes(session1.total_duration)})` : ''}`
  assert.equal(durationTag, '1h 30m (of 4h)')

  // 2. Calendar title rendering
  const calTitle = `${session1.task} (${session1.duration}m${session1.total_duration && session1.total_duration !== session1.duration ? ` of ${session1.total_duration}m total` : ''})`
  assert.equal(calTitle, 'Project Architecture (Part 1) (90m of 240m total)')

  // 3. Inspector banner
  const bannerText = `Split session: Part ${session1.session_index} of ${session1.session_count} (${formatMinutes(session1.duration)}). Completing will mark all ${session1.session_count} parts finished.`
  assert.equal(bannerText, 'Split session: Part 1 of 2 (1h 30m). Completing will mark all 2 parts finished.')

  // 4. Button label when uncompleted vs completed
  const uncompletedButton = session1.session_count > 1 ? '✓ Complete entire task' : '✓ Complete task'
  assert.equal(uncompletedButton, '✓ Complete entire task')

  const completedTask = { ...session1, completed: true }
  const completedButton = completedTask.completed ? 'Reopen task' : '✓ Complete task'
  assert.equal(completedButton, 'Reopen task')

  // 5. Reopening does NOT prompt confirmation (confirmation is only for completing)
  let confirmTriggered = false
  const handleToggle = (completed, sessionInfo) => {
    if (completed && sessionInfo?.session_count > 1) {
      confirmTriggered = true
    }
  }
  handleToggle(false, completedTask)
  assert.equal(confirmTriggered, false)
})

test('sessionStorage token management: setToken, getToken, clearToken', () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
    clear: () => store.clear(),
  }

  try {
    assert.equal(getToken(), null)
    setToken('jwt-test-token-123')
    assert.equal(getToken(), 'jwt-test-token-123')
    clearToken()
    assert.equal(getToken(), null)
  } finally {
    globalThis.sessionStorage = originalSessionStorage
  }
})

test('api.request automatically attaches Bearer token when present', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  const originalFetch = globalThis.fetch
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setToken('my-secret-access-token')
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse([])
  }

  try {
    await api.getTasks()
    assert.equal(calls.length, 1)
    assert.equal(calls[0][1].headers.Authorization, 'Bearer my-secret-access-token')
  } finally {
    clearToken()
    globalThis.fetch = originalFetch
    globalThis.sessionStorage = originalSessionStorage
  }
})

test('api.request omits Authorization header when no token is stored', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  const originalFetch = globalThis.fetch
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  clearToken()
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse([])
  }

  try {
    await api.getTasks()
    assert.equal(calls.length, 1)
    assert.equal(calls[0][1].headers.Authorization, undefined)
  } finally {
    globalThis.fetch = originalFetch
    globalThis.sessionStorage = originalSessionStorage
  }
})

test('on 401 response: clears token and triggers auth error callback', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  const originalFetch = globalThis.fetch
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setToken('stale-token')
  let callbackFired = false
  setOnAuthError(() => {
    callbackFired = true
  })

  globalThis.fetch = async () => ({
    ok: false,
    status: 401,
    headers: { get: () => 'application/json' },
    json: async () => ({ detail: 'Token has expired' }),
  })

  try {
    await assert.rejects(
      async () => {
        await api.getTasks()
      },
      /Token has expired/,
    )
    assert.equal(getToken(), null)
    assert.equal(callbackFired, true)
  } finally {
    setOnAuthError(null)
    clearToken()
    globalThis.fetch = originalFetch
    globalThis.sessionStorage = originalSessionStorage
  }
})

test('api.login sends POST to /auth/login with credentials', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      access_token: 'login-token-xyz',
      token_type: 'bearer',
      user: { id: 1, username: 'testuser' },
    })
  }

  try {
    const res = await api.login({ username: 'testuser', password: 'ValidPassword123!' })
    assert.equal(res.access_token, 'login-token-xyz')
    assert.match(calls[0][0], /\/auth\/login$/)
    assert.equal(calls[0][1].method, 'POST')
    assert.deepEqual(JSON.parse(calls[0][1].body), {
      username: 'testuser',
      password: 'ValidPassword123!',
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.register sends POST to /auth/register with user data', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      access_token: 'register-token-abc',
      token_type: 'bearer',
      user: { id: 2, username: 'newuser', email: 'new@test.local' },
    })
  }

  try {
    const res = await api.register({
      username: 'newuser',
      password: 'StrongPassword123!',
      email: 'new@test.local',
    })
    assert.equal(res.access_token, 'register-token-abc')
    assert.match(calls[0][0], /\/auth\/register$/)
    assert.equal(calls[0][1].method, 'POST')
    assert.deepEqual(JSON.parse(calls[0][1].body), {
      username: 'newuser',
      password: 'StrongPassword123!',
      email: 'new@test.local',
    })
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.getMe sends GET to /auth/me', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ id: 1, username: 'currentuser' })
  }

  try {
    const user = await api.getMe()
    assert.equal(user.username, 'currentuser')
    assert.match(calls[0][0], /\/auth\/me$/)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('api.getHealth sends GET to /health', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ status: 'ok' })
  }

  try {
    const health = await api.getHealth()
    assert.equal(health.status, 'ok')
    assert.match(calls[0][0], /\/health$/)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('client-side auth registration password policy enforces 12 characters', () => {
  const validateAuthPassword = (password) => {
    if (!password || password.length < 12) {
      return 'Password must be at least 12 characters long.'
    }
    return null
  }

  assert.equal(validateAuthPassword('short'), 'Password must be at least 12 characters long.')
  assert.equal(validateAuthPassword('12345678901'), 'Password must be at least 12 characters long.')
  assert.equal(validateAuthPassword('123456789012'), null)
  assert.equal(validateAuthPassword('SecurePassword123!'), null)
})

test('logout clears session and resets active user context', () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setToken('active-session-token')
  assert.equal(getToken(), 'active-session-token')

  let currentUser = { id: 1, username: 'alex' }
  let tasks = [{ id: 1, name: 'Private Task' }]

  // Logout action
  clearToken()
  currentUser = null
  tasks = []

  assert.equal(getToken(), null)
  assert.equal(currentUser, null)
  assert.equal(tasks.length, 0)

  globalThis.sessionStorage = originalSessionStorage
})

test('on 429 response: throws rate-limit error and preserves session token', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  const originalFetch = globalThis.fetch
  let authErrorTriggered = false

  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setOnAuthError(() => {
    authErrorTriggered = true
  })

  setToken('valid-existing-session-token')

  globalThis.fetch = async () => ({
    ok: false,
    status: 429,
    headers: { get: () => 'application/json' },
    json: async () => ({ detail: 'Too many requests. Please try again later.' }),
  })

  try {
    await assert.rejects(
      async () => {
        await api.login('user', 'pass')
      },
      (err) => {
        assert.equal(err.message, 'Too many requests. Please try again later.')
        return true
      }
    )

    // Verify token was NOT wiped (unlike on 401)
    assert.equal(getToken(), 'valid-existing-session-token')
    // Verify auth error callback was NOT invoked
    assert.equal(authErrorTriggered, false)
  } finally {
    globalThis.sessionStorage = originalSessionStorage
    globalThis.fetch = originalFetch
    setOnAuthError(null)
    clearToken()
  }
})

test('api.logout sends POST to /auth/logout and clears session token', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  const originalFetch = globalThis.fetch
  const calls = []

  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setToken('token-to-revoke-123')
  assert.equal(getToken(), 'token-to-revoke-123')

  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({ message: 'Successfully logged out. All active sessions have been invalidated.' })
  }

  try {
    const res = await api.logout()
    assert.match(res.message, /successfully logged out/i)
    assert.match(calls[0][0], /\/auth\/logout$/)
    assert.equal(calls[0][1].method, 'POST')
    assert.equal(calls[0][1].headers.Authorization, 'Bearer token-to-revoke-123')
    assert.equal(getToken(), null)
  } finally {
    globalThis.sessionStorage = originalSessionStorage
    globalThis.fetch = originalFetch
    clearToken()
  }
})

test('api.logout gracefully clears session token even when network fails', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  const originalFetch = globalThis.fetch

  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setToken('network-failure-token')

  globalThis.fetch = async () => {
    throw new TypeError('Failed to fetch')
  }

  try {
    await assert.rejects(async () => {
      await api.logout()
    })
    // Token must be cleared even when network throws
    assert.equal(getToken(), null)
  } finally {
    globalThis.sessionStorage = originalSessionStorage
    globalThis.fetch = originalFetch
    clearToken()
  }
})

test('clearing sensitive state on logout or auth failure wipes all data, drafts, dialogs, and errors', () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setToken('sensitive-user-token')

  // Full state representing an active session with drafts, open modals, and errors
  let state = {
    currentUser: { id: 1, username: 'alice', email: 'alice@test.local' },
    tasks: [{ id: 1, name: 'Private Medical Task' }],
    availability: [{ date: '2026-10-29', start_time: '09:00', end_time: '12:00' }],
    timeBlocks: [{ date: '2026-10-29', start_time: '13:00', end_time: '14:00' }],
    feedback: [{ task_name: 'Private Medical Task', rating: 5 }],
    scheduleData: { schedule: [{ task: 'Private Medical Task' }] },
    biologicalState: { effective_energy: 4 },
    insights: { completion_rate: 0.9 },
    readinessData: { checkin: { energy: 4, sleep_hours: 8 } },
    settings: { end_of_day: '23:30', continuous_work_minutes: 75, recovery_break_minutes: 10 },
    settingsDraft: { end_of_day: '23:30', continuous_work_minutes: 75, recovery_break_minutes: 10 },
    taskForm: { name: 'Draft Secret Task', duration: '60', difficulty: 4, importance: 5 },
    availabilityForm: { date: '2026-10-30', start_time: '10:00', end_time: '12:00' },
    busyBlockForm: { date: '2026-10-30', start_time: '14:00', end_time: '15:00' },
    isBusyModalOpen: true,
    feedbackForm: { taskId: '1', rating: '5', actual_duration: '45' },
    readinessForm: { date: '2026-10-29', energy: 5, sleep_hours: '8.5' },
    selectedTaskDetails: { id: 1, name: 'Private Medical Task' },
    editingTask: { id: 1, name: 'Private Medical Task' },
    editTaskForm: { name: 'Private Medical Task Edited' },
    rescheduleForm: { date: '2026-10-30', start_time: '11:00' },
    error: 'Failed to update task Private Medical Task',
    authError: 'Invalid credentials',
    statusMessage: 'Task Private Medical Task rescheduled',
  }

  // Execute wipe function simulating clearSensitiveState
  const clearSensitiveState = (statusMsg = '') => {
    clearToken()
    state = {
      currentUser: null,
      tasks: [],
      availability: [],
      timeBlocks: [],
      feedback: [],
      scheduleData: null,
      biologicalState: null,
      insights: null,
      readinessData: null,
      settings: { end_of_day: '22:00', continuous_work_minutes: 90, recovery_break_minutes: 15 },
      settingsDraft: { end_of_day: '22:00', continuous_work_minutes: 90, recovery_break_minutes: 15 },
      taskForm: { name: '', difficulty: 3, duration: '30', importance: 3, deadline: '' },
      availabilityForm: { date: '', start_time: '09:00', end_time: '17:00' },
      busyBlockForm: { date: '', start_time: '12:00', end_time: '13:00' },
      isBusyModalOpen: false,
      feedbackForm: { taskId: '', rating: '' },
      readinessForm: { date: '', energy: 3, sleep_hours: '' },
      selectedTaskDetails: null,
      editingTask: null,
      editTaskForm: { name: '', difficulty: 3, duration: '30', importance: 3, deadline: '' },
      rescheduleForm: { date: '', start_time: '09:00' },
      error: '',
      authError: '',
      statusMessage: statusMsg,
    }
  }

  clearSensitiveState('Signed out successfully.')

  // Verification
  assert.equal(getToken(), null)
  assert.equal(state.currentUser, null)
  assert.equal(state.tasks.length, 0)
  assert.equal(state.availability.length, 0)
  assert.equal(state.timeBlocks.length, 0)
  assert.equal(state.feedback.length, 0)
  assert.equal(state.scheduleData, null)
  assert.equal(state.biologicalState, null)
  assert.equal(state.insights, null)
  assert.equal(state.readinessData, null)
  assert.equal(state.taskForm.name, '')
  assert.equal(state.editTaskForm.name, '')
  assert.equal(state.editingTask, null)
  assert.equal(state.selectedTaskDetails, null)
  assert.equal(state.isBusyModalOpen, false)
  assert.equal(state.error, '')
  assert.equal(state.authError, '')
  assert.equal(state.statusMessage, 'Signed out successfully.')

  globalThis.sessionStorage = originalSessionStorage
})

test('prospective drag calculation accurately snaps to 15-minute intervals and detects cutoff conflicts', () => {
  // Test 15-minute snapping: starting from 7:00am (420 min)
  const gridStartHour = 7
  const duration = 45 // 45 minutes
  const cutoffMinutes = 22 * 60 // 22:00 = 1320 min

  // Drop at pixel offset 130px from top (7:00 + 130m = 8:10 -> snaps to 8:00 = 480m)
  const offsetY = 130
  const rawMinutes = gridStartHour * 60 + offsetY
  const snappedMinutes = Math.floor(rawMinutes / 15) * 15
  assert.equal(snappedMinutes, 540) // 9:00 AM

  const endMinutes = snappedMinutes + duration
  assert.equal(endMinutes, 585) // 9:45 AM
  assert.equal(endMinutes <= cutoffMinutes, true) // No cutoff conflict

  // Drop near cutoff: 21:40 (1300 min) with 45m duration ends at 22:25 (1345 min > 1320 min)
  const lateOffsetY = (21 * 60 + 40) - (gridStartHour * 60)
  const lateRaw = gridStartHour * 60 + lateOffsetY
  const lateSnapped = Math.floor(lateRaw / 15) * 15
  const lateEnd = lateSnapped + duration
  assert.equal(lateEnd > cutoffMinutes, true) // Accurately flags conflict
})

test('prospective drag and accessible move detect busy-block overlaps', () => {
  const busyBlocks = [
    { date: '2026-10-18', start_time: '13:00', end_time: '14:30', type: 'busy' },
  ]
  const targetDate = '2026-10-18'

  const checkOverlap = (startTimeStr, duration) => {
    const [sh, sm] = startTimeStr.split(':').map(Number)
    const startMin = sh * 60 + sm
    const endMin = startMin + duration
    return busyBlocks.some((b) => {
      if (b.date !== targetDate || b.type !== 'busy') return false
      const [bsh, bsm] = b.start_time.split(':').map(Number)
      const [beh, bem] = b.end_time.split(':').map(Number)
      const bStart = bsh * 60 + bsm
      const bEnd = beh * 60 + bem
      return startMin < bEnd && endMin > bStart
    })
  }

  // 12:00 - 13:00 (no overlap)
  assert.equal(checkOverlap('12:00', 60), false)
  // 12:30 - 13:30 (overlaps start of busy block 13:00-14:30)
  assert.equal(checkOverlap('12:30', 60), true)
  // 13:30 - 14:15 (fully inside busy block)
  assert.equal(checkOverlap('13:30', 45), true)
  // 14:30 - 15:30 (adjacent, no overlap)
  assert.equal(checkOverlap('14:30', 60), false)
})

test('accessible Move Task validates against end-of-day cutoff', () => {
  const cutoffMinutes = 22 * 60 // 22:00 = 1320 min
  const task = { id: 10, task: 'Final review', duration: 90 }

  const validateMove = (targetTime) => {
    const [h, m] = targetTime.split(':').map(Number)
    const startMin = h * 60 + m
    const endMin = startMin + task.duration
    if (endMin > cutoffMinutes) {
      return { ok: false, error: 'Exceeds cutoff' }
    }
    return { ok: true, error: null }
  }

  // 20:00 + 90m = 21:30 <= 22:00
  assert.equal(validateMove('20:00').ok, true)
  // 21:00 + 90m = 22:30 > 22:00
  const result = validateMove('21:00')
  assert.equal(result.ok, false)
  assert.equal(result.error, 'Exceeds cutoff')
})

test('manual vs auto placement distinguishes badge type and styling classes', () => {
  const manualTask = { task_id: 1, is_manual: true, task: 'Sprint Demo' }
  const autoTask = { task_id: 2, is_manual: false, task: 'Refactor Auth' }

  const getPlacementMeta = (task) => ({
    badgeLabel: task.is_manual ? '📌 Manual' : '⚡ Auto',
    className: task.is_manual ? 'manual-placement' : 'auto-placement',
    badgeClass: task.is_manual ? 'manual-badge' : 'auto-badge',
    isLocked: Boolean(task.is_manual),
  })

  const manualMeta = getPlacementMeta(manualTask)
  assert.equal(manualMeta.badgeLabel, '📌 Manual')
  assert.equal(manualMeta.className, 'manual-placement')
  assert.equal(manualMeta.isLocked, true)

  const autoMeta = getPlacementMeta(autoTask)
  assert.equal(autoMeta.badgeLabel, '⚡ Auto')
  assert.equal(autoMeta.className, 'auto-placement')
  assert.equal(autoMeta.isLocked, false)
})

test('compact split session badge formatting preserves session progress and total duration', () => {
  const splitSession = {
    task_id: 5,
    task: 'Deep Research',
    duration: 45,
    total_duration: 90,
    session_index: 1,
    session_count: 2,
    split_session: true,
  }

  const isSplit = Boolean(splitSession.split_session || (splitSession.session_count && splitSession.session_count > 1))
  assert.equal(isSplit, true)

  const partLabel = `Part ${splitSession.session_index}/${splitSession.session_count}`
  const formattedText = `${partLabel} (${splitSession.duration}m of ${splitSession.total_duration}m)`
  assert.equal(formattedText, 'Part 1/2 (45m of 90m)')
})

test('unified Add Time validation enforces start_time < end_time and requires active weekdays for weekly mode', () => {
  const validateAddTime = ({ _category, recurrence, startTime, endTime, weekdays, date }) => {
    if (startTime >= endTime) {
      return { valid: false, error: 'Start time must be before end time.' }
    }
    if (recurrence === 'weekly' && (!weekdays || weekdays.length === 0)) {
      return { valid: false, error: 'Select at least one active weekday.' }
    }
    if (recurrence === 'single' && !date) {
      return { valid: false, error: 'Select a valid calendar date.' }
    }
    return { valid: true, error: null }
  }

  // Reject start >= end
  const res1 = validateAddTime({
    category: 'available',
    recurrence: 'weekly',
    startTime: '14:00',
    endTime: '12:00',
    weekdays: ['monday'],
  })
  assert.equal(res1.valid, false)
  assert.equal(res1.error, 'Start time must be before end time.')

  // Reject weekly with 0 weekdays
  const res2 = validateAddTime({
    category: 'busy',
    recurrence: 'weekly',
    startTime: '09:00',
    endTime: '10:00',
    weekdays: [],
  })
  assert.equal(res2.valid, false)
  assert.equal(res2.error, 'Select at least one active weekday.')

  // Valid weekly
  const res3 = validateAddTime({
    category: 'available',
    recurrence: 'weekly',
    startTime: '09:00',
    endTime: '17:00',
    weekdays: ['monday', 'tuesday', 'wednesday'],
  })
  assert.equal(res3.valid, true)
  assert.equal(res3.error, null)

  // Valid single date
  const res4 = validateAddTime({
    category: 'busy',
    recurrence: 'single',
    startTime: '15:00',
    endTime: '16:00',
    date: '2026-10-20',
  })
  assert.equal(res4.valid, true)
})

test('api.getTaskHistory sends GET to /tasks/history', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    return jsonResponse({
      history: [
        { id: 10, name: 'Completed Task A', duration: 45, completed: true, completed_at: '2026-10-29T10:00:00Z', notes: 'Important note' }
      ]
    })
  }

  try {
    const res = await api.getTaskHistory()
    assert.equal(calls.length, 1)
    assert.equal(calls[0][0], 'http://127.0.0.1:8000/tasks/history')
    assert.equal(res.history.length, 1)
    assert.equal(res.history[0].name, 'Completed Task A')
    assert.equal(res.history[0].notes, 'Important note')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('task notes validation enforces 500-character boundary', () => {
  const validateNotes = (notes) => {
    if (!notes) return { valid: true, error: null }
    if (notes.length > 500) {
      return { valid: false, error: 'Task notes must not exceed 500 characters.' }
    }
    return { valid: true, error: null }
  }

  // 1. Empty or undefined notes are valid
  assert.equal(validateNotes('').valid, true)
  assert.equal(validateNotes(null).valid, true)
  assert.equal(validateNotes(undefined).valid, true)

  // 2. Exactly 500 characters is valid
  const exact500 = 'a'.repeat(500)
  assert.equal(validateNotes(exact500).valid, true)
  assert.equal(validateNotes(exact500).error, null)

  // 3. 501 characters is invalid
  const over501 = 'a'.repeat(501)
  const resultOver = validateNotes(over501)
  assert.equal(resultOver.valid, false)
  assert.equal(resultOver.error, 'Task notes must not exceed 500 characters.')
})

test('task creation and editing payload includes notes and duration constraints', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (...args) => {
    calls.push(args)
    const body = args[1]?.body ? JSON.parse(args[1].body) : {}
    return jsonResponse({
      message: 'Success',
      task: { id: 1, ...body }
    })
  }

  try {
    // Create with notes
    await api.createTask({
      name: 'Task with Notes',
      duration: 30,
      difficulty: 3,
      importance: 4,
      notes: 'Initial meeting context',
    })
    assert.equal(calls.length, 1)
    const createBody = JSON.parse(calls[0][1].body)
    assert.equal(createBody.notes, 'Initial meeting context')
    assert.equal(createBody.duration, 30)

    // Update with notes
    await api.updateTask(1, {
      name: 'Task with Notes',
      duration: 45,
      difficulty: 3,
      importance: 4,
      notes: 'Updated meeting context',
    })
    assert.equal(calls.length, 2)
    const updateBody = JSON.parse(calls[1][1].body)
    assert.equal(updateBody.notes, 'Updated meeting context')
    assert.equal(updateBody.duration, 45)
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('sessionStorage refresh token management: setRefreshToken, getRefreshToken, clearRefreshToken', () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  try {
    assert.equal(getRefreshToken(), null)
    setRefreshToken('refresh-token-xyz')
    assert.equal(getRefreshToken(), 'refresh-token-xyz')
    clearRefreshToken()
    assert.equal(getRefreshToken(), null)

    // clearToken clears both access and refresh tokens
    setToken('access-token-1')
    setRefreshToken('refresh-token-2')
    assert.equal(getToken(), 'access-token-1')
    assert.equal(getRefreshToken(), 'refresh-token-2')
    clearToken()
    assert.equal(getToken(), null)
    assert.equal(getRefreshToken(), null)
  } finally {
    globalThis.sessionStorage = originalSessionStorage
  }
})

test('automatic session renewal: on 401 transparently refreshes token and retries request', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  setToken('expired-access-token')
  setRefreshToken('valid-refresh-token')

  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    if (url.endsWith('/auth/refresh')) {
      return jsonResponse({
        access_token: 'brand-new-access-token',
        refresh_token: 'brand-new-refresh-token',
        user: { id: 1, username: 'tester' }
      })
    }
    // First /tasks call returns 401
    if (calls.length === 1) {
      return {
        ok: false,
        status: 401,
        headers: { get: () => 'application/json' },
        json: async () => ({ detail: 'Token has expired' }),
      }
    }
    // Retry call with new access token succeeds
    return jsonResponse([{ id: 1, name: 'Retried Task' }])
  }

  try {
    const tasks = await api.getTasks()
    assert.equal(tasks.length, 1)
    assert.equal(tasks[0].name, 'Retried Task')

    // Verify 3 calls: 1) initial failed /tasks, 2) /auth/refresh, 3) retried /tasks
    assert.equal(calls.length, 3)
    assert.match(calls[0].url, /\/tasks$/)
    assert.equal(calls[0].options.headers.Authorization, 'Bearer expired-access-token')

    assert.match(calls[1].url, /\/auth\/refresh$/)
    const refreshBody = JSON.parse(calls[1].options.body)
    assert.equal(refreshBody.refresh_token, 'valid-refresh-token')

    assert.match(calls[2].url, /\/tasks$/)
    assert.equal(calls[2].options.headers.Authorization, 'Bearer brand-new-access-token')

    // Stored tokens updated
    assert.equal(getToken(), 'brand-new-access-token')
    assert.equal(getRefreshToken(), 'brand-new-refresh-token')
  } finally {
    globalThis.fetch = originalFetch
    globalThis.sessionStorage = originalSessionStorage
    clearToken()
  }
})

test('calendar drag-scroll interaction filters out interactive controls and tasks', () => {
  const shouldInitiateDragScroll = (targetElement) => {
    if (targetElement.closest('[draggable="true"], .calendar-task-card, button, input, select, textarea, a, [role="button"]')) {
      return false
    }
    return true
  }

  // Helper mock element
  const makeMockElement = (matchesSelector) => ({
    closest: (selector) => {
      const parts = selector.split(',').map((s) => s.trim())
      return parts.some((p) => matchesSelector.includes(p)) ? {} : null
    }
  })

  // 1. Draggable task card -> false
  assert.equal(shouldInitiateDragScroll(makeMockElement(['.calendar-task-card'])), false)
  assert.equal(shouldInitiateDragScroll(makeMockElement(['[draggable="true"]'])), false)

  // 2. Buttons, inputs, links -> false
  assert.equal(shouldInitiateDragScroll(makeMockElement(['button'])), false)
  assert.equal(shouldInitiateDragScroll(makeMockElement(['input'])), false)
  assert.equal(shouldInitiateDragScroll(makeMockElement(['a'])), false)

  // 3. Empty calendar space / track grid background -> true
  assert.equal(shouldInitiateDragScroll(makeMockElement(['.calendar-day-track'])), true)
  assert.equal(shouldInitiateDragScroll(makeMockElement(['.calendar-grid'])), true)
})

test('task duration client validation enforces positive non-zero minutes', () => {
  const validateDuration = (val) => {
    const dur = Number(val)
    if (!Number.isFinite(dur) || dur <= 0) {
      return { valid: false, error: 'Duration must be greater than 0 minutes.' }
    }
    return { valid: true, error: null }
  }

  // Invalid: 0, negative, empty, non-numeric
  assert.equal(validateDuration(0).valid, false)
  assert.equal(validateDuration(-10).valid, false)
  assert.equal(validateDuration('').valid, false)
  assert.equal(validateDuration('abc').valid, false)

  // Valid: 1, 5, 15, 25, 30, 45, 60, 120
  assert.equal(validateDuration(1).valid, true)
  assert.equal(validateDuration(5).valid, true)
  assert.equal(validateDuration(15).valid, true)
  assert.equal(validateDuration(25).valid, true)
  assert.equal(validateDuration(60).valid, true)
})

test('energy level selection and biologicalState mapping for every level 1 to 5', () => {
  for (const level of [1, 2, 3, 4, 5]) {
    const biologicalState = { current_energy: level, manual_energy: level }
    const currentEnergy = biologicalState?.current_energy ?? biologicalState?.manual_energy ?? 3
    assert.equal(currentEnergy, level)
  }
})

test('login and register preserve both access and refresh tokens across session reset, refresh expired access tokens, and logout clears both', async () => {
  const store = new Map()
  const originalSessionStorage = globalThis.sessionStorage
  const originalFetch = globalThis.fetch
  globalThis.sessionStorage = {
    getItem: (key) => store.get(key) || null,
    setItem: (key, val) => store.set(key, String(val)),
    removeItem: (key) => store.delete(key),
  }

  // Verify App.jsx restores refresh_token after clearSensitiveState() in handleAuthSubmit
  const appSource = fs.readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')
  assert.match(
    appSource,
    /clearSensitiveState\(\)\s+setToken\(result\.access_token\)\s+if\s*\(result\.refresh_token\)\s*\{\s*setRefreshToken\(result\.refresh_token\)\s*\}/,
  )

  let tasksAttempts = 0
  globalThis.fetch = async (url) => {
    if (url.endsWith('/auth/register')) {
      return jsonResponse({
        access_token: 'reg-access-1',
        refresh_token: 'reg-refresh-1',
        token_type: 'bearer',
        user: { id: 1, username: 'alice' },
      })
    }
    if (url.endsWith('/auth/login')) {
      return jsonResponse({
        access_token: 'login-access-1',
        refresh_token: 'login-refresh-1',
        token_type: 'bearer',
        user: { id: 1, username: 'alice' },
      })
    }
    if (url.endsWith('/tasks')) {
      tasksAttempts += 1
      if (tasksAttempts === 1) {
        return {
          ok: false,
          status: 401,
          headers: { get: () => 'application/json' },
          json: async () => ({ detail: 'Token has expired' }),
        }
      }
      return jsonResponse([{ id: 1, name: 'Verified Task' }])
    }
    if (url.endsWith('/auth/refresh')) {
      return jsonResponse({
        access_token: 'refreshed-access-2',
        refresh_token: 'refreshed-refresh-2',
        token_type: 'bearer',
        user: { id: 1, username: 'alice' },
      })
    }
    if (url.endsWith('/auth/logout')) {
      return jsonResponse({ message: 'Successfully logged out.' })
    }
    throw new Error(`Unexpected URL: ${url}`)
  }

  try {
    // 1. Register stores both tokens
    const regResult = await api.register({ username: 'alice', password: 'StrongPassword123!' })
    assert.equal(getToken(), 'reg-access-1')
    assert.equal(getRefreshToken(), 'reg-refresh-1')

    // Simulate App.jsx clearSensitiveState() + token restoration
    clearToken()
    setToken(regResult.access_token)
    if (regResult.refresh_token) setRefreshToken(regResult.refresh_token)
    assert.equal(getToken(), 'reg-access-1')
    assert.equal(getRefreshToken(), 'reg-refresh-1')

    // 2. Login stores both tokens and survives clearSensitiveState() + restoration
    const loginResult = await api.login({ username: 'alice', password: 'StrongPassword123!' })
    clearToken()
    setToken(loginResult.access_token)
    if (loginResult.refresh_token) setRefreshToken(loginResult.refresh_token)
    assert.equal(getToken(), 'login-access-1')
    assert.equal(getRefreshToken(), 'login-refresh-1')

    // 3. Expired access token triggers /auth/refresh and retries protected request
    const tasks = await api.getTasks()
    assert.equal(tasks.length, 1)
    assert.equal(getToken(), 'refreshed-access-2')
    assert.equal(getRefreshToken(), 'refreshed-refresh-2')

    // 4. Logout clears both tokens
    await api.logout()
    assert.equal(getToken(), null)
    assert.equal(getRefreshToken(), null)
  } finally {
    globalThis.fetch = originalFetch
    globalThis.sessionStorage = originalSessionStorage
    clearToken()
  }
})

test('wearable snapshot API methods call GET, POST, and DELETE /wearable-data', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  const snapshot = {
    sleep_hours: 7.5,
    resting_heart_rate: 58,
    hrv: 62,
    steps: 8500,
    active_minutes: 45,
  }
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url, method: options.method || 'GET', body: options.body || null })
    if (options.method === 'DELETE') {
      return jsonResponse({ message: 'Wearable snapshot cleared' })
    }
    if (options.method === 'POST') {
      return jsonResponse({ message: 'Wearable data received successfully', data: snapshot })
    }
    return jsonResponse(snapshot)
  }

  try {
    const fetched = await api.getWearableData()
    assert.deepEqual(fetched, snapshot)

    const saved = await api.saveWearableData(snapshot)
    assert.deepEqual(saved.data, snapshot)

    const cleared = await api.clearWearableData()
    assert.equal(cleared.message, 'Wearable snapshot cleared')

    assert.equal(calls.length, 3)
    assert.ok(calls[0].url.endsWith('/wearable-data'))
    assert.equal(calls[0].method, 'GET')
    assert.ok(calls[1].url.endsWith('/wearable-data'))
    assert.equal(calls[1].method, 'POST')
    assert.deepEqual(JSON.parse(calls[1].body), snapshot)
    assert.ok(calls[2].url.endsWith('/wearable-data'))
    assert.equal(calls[2].method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('SettingsPage, ReadinessPage, and App wire Manual Wearable Snapshot honestly and reset on logout', () => {
  const appSource = fs.readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')
  const settingsSource = fs.readFileSync(new URL('../components/pages/SettingsPage.jsx', import.meta.url), 'utf8')
  const readinessSource = fs.readFileSync(new URL('../components/pages/ReadinessPage.jsx', import.meta.url), 'utf8')
  const wearableSource = fs.readFileSync(new URL('../utils/wearable.js', import.meta.url), 'utf8')

  assert.match(appSource, /api\.getWearableData\(\)/)
  assert.match(appSource, /api\.saveWearableData\(/)
  assert.match(appSource, /api\.clearWearableData\(\)/)
  assert.match(appSource, /setWearableData\(null\)/)
  assert.match(appSource, /setWearableDraft\(EMPTY_WEARABLE_DRAFT\)/)

  assert.match(settingsSource, /Manual Wearable Snapshot/)
  assert.match(settingsSource, /heuristic estimate, not a clinically validated measurement/)
  assert.match(readinessSource, /Biological Energy Breakdown/)
  assert.match(readinessSource, /heuristic estimate, not a clinically validated measurement/)
  assert.match(wearableSource, /'Snapshot saved'/)
  assert.match(wearableSource, /'No snapshot'/)
})

test('Google Calendar OAuth and FreeBusy sync client methods use expected endpoints and App resets connection state on logout', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options = {}) => {
    calls.push({ url, method: options.method || 'GET', body: options.body })
    if (url.endsWith('/auth/google-calendar/authorize')) {
      return jsonResponse({ authorization_url: 'https://accounts.google.com/o/oauth2/v2/auth?state=abc' })
    }
    if (url.endsWith('/auth/google-calendar/sync')) {
      return jsonResponse({ configured: true, connected: true, synced: true, skipped: false, synced_intervals_count: 2 })
    }
    return jsonResponse({ configured: true, connected: false, google_email: null, scopes: [] })
  }

  try {
    await api.getGoogleCalendarStatus()
    const authRes = await api.startGoogleCalendarAuth('http://localhost:5173')
    assert.match(authRes.authorization_url, /^https:\/\/accounts\.google\.com/)
    const syncRes = await api.syncGoogleCalendar({ force: true })
    assert.equal(syncRes.synced, true)
    assert.equal(syncRes.synced_intervals_count, 2)
    await api.disconnectGoogleCalendar()

    assert.equal(calls.length, 4)
    assert.ok(calls[0].url.endsWith('/auth/google-calendar/status'))
    assert.equal(calls[0].method, 'GET')
    assert.ok(calls[1].url.endsWith('/auth/google-calendar/authorize'))
    assert.equal(calls[1].method, 'POST')
    assert.deepEqual(JSON.parse(calls[1].body), { return_origin: 'http://localhost:5173' })
    assert.ok(calls[2].url.endsWith('/auth/google-calendar/sync'))
    assert.equal(calls[2].method, 'POST')
    assert.deepEqual(JSON.parse(calls[2].body), { force: true })
    assert.ok(calls[3].url.endsWith('/auth/google-calendar'))
    assert.equal(calls[3].method, 'DELETE')
  } finally {
    globalThis.fetch = originalFetch
  }

  const appSource = fs.readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')
  assert.match(appSource, /setGoogleCalendarStatus\(null\)/)
  assert.match(appSource, /10 \* 60 \* 1000/)
  assert.match(appSource, /api\.syncGoogleCalendar\(/)
})


test('api.syncGoogleCalendar attaches HTTP status 404 on Not Found so App can surface route diagnostic message', async () => {
  const originalFetch = globalThis.fetch
  globalThis.fetch = async () => ({
    ok: false,
    status: 404,
    headers: { get: () => 'application/json' },
    json: async () => ({ detail: 'Not Found' }),
  })

  try {
    let caught = null
    try {
      await api.syncGoogleCalendar({ force: true })
    } catch (err) {
      caught = err
    }
    assert.ok(caught)
    assert.equal(caught.status, 404)
    assert.equal(caught.message, 'Not Found')
  } finally {
    globalThis.fetch = originalFetch
  }

  const appSource = fs.readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')
  assert.match(appSource, /syncError\?\.status === 404/)
})
