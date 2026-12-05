import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'
import {
  consolidateDeadlineWarnings,
  formatDeadlineSlack,
  getDeadlineStatusMeta,
  getTaskDeadlineDisplay,
} from './deadlineWarnings.js'

test('distinguishes overdue (missed) from future/current deadline risks (at_risk) and sorts overdue first', () => {
  const scheduleData = {
    deadline_warnings: [
      {
        task_id: 2,
        task: 'Future Risk Task',
        deadline: '2026-12-07',
        deadline_status: 'at_risk',
        required_minutes: 120,
        scheduled_minutes: 60,
        shortfall_minutes: 60,
        deadline_slack_minutes: -60,
        reason: 'Only 60 of 120m scheduled; 60m unscheduled due to limited capacity before deadline.',
      },
      {
        task_id: 1,
        task: 'Overdue Task',
        deadline: '2026-12-04',
        deadline_status: 'missed',
        required_minutes: 90,
        scheduled_minutes: 0,
        shortfall_minutes: 90,
        deadline_slack_minutes: -90,
        reason: 'Deadline 2026-12-04 has already passed.',
      },
    ],
  }

  const warnings = consolidateDeadlineWarnings(scheduleData, [])
  assert.equal(warnings.length, 2)
  assert.equal(warnings[0].task_id, 1)
  assert.equal(warnings[0].is_overdue, true)
  assert.equal(warnings[0].status_label, 'Overdue')
  assert.equal(warnings[0].shortfall_minutes, 90)

  assert.equal(warnings[1].task_id, 2)
  assert.equal(warnings[1].is_overdue, false)
  assert.equal(warnings[1].status_label, 'At risk')
  assert.equal(warnings[1].shortfall_minutes, 60)
})

test('consolidates repeated warnings for split sessions and excludes completed tasks', () => {
  const scheduleData = {
    deadline_warnings: [
      {
        task_id: 10,
        task: 'Split Project',
        deadline: '2026-12-07',
        deadline_status: 'at_risk',
        required_minutes: 180,
        scheduled_minutes: 90,
        shortfall_minutes: 90,
        deadline_slack_minutes: -90,
        reason: 'Only 90 of 180m scheduled.',
      },
      {
        task_id: 10,
        task: 'Split Project',
        deadline: '2026-12-07',
        deadline_status: 'at_risk',
        required_minutes: 180,
        scheduled_minutes: 90,
        shortfall_minutes: 90,
        deadline_slack_minutes: -90,
        reason: 'Only 90 of 180m scheduled.',
      },
      {
        task_id: 11,
        task: 'Completed Task',
        deadline: '2026-12-06',
        deadline_status: 'at_risk',
        required_minutes: 60,
        scheduled_minutes: 0,
        shortfall_minutes: 60,
        deadline_slack_minutes: -60,
      },
    ],
  }

  const warnings = consolidateDeadlineWarnings(scheduleData, [
    { id: 10, completed: false },
    { id: 11, completed: true },
  ])

  assert.equal(warnings.length, 1)
  assert.equal(warnings[0].task_id, 10)
  assert.equal(warnings[0].shortfall_minutes, 90)
})

test('formats meaningful deadline slack and omits slack for none/unknown/legacy responses', () => {
  assert.equal(formatDeadlineSlack(0, 'tight'), '0m slack')
  assert.equal(formatDeadlineSlack(15, 'tight'), '15m slack')
  assert.equal(formatDeadlineSlack(90, 'on_track'), '1h 30m slack')
  assert.equal(formatDeadlineSlack(-45, 'at_risk'), '45m short')
  assert.equal(formatDeadlineSlack(-60, 'missed'), '1h short')
  assert.equal(formatDeadlineSlack(null, 'on_track'), null)
  assert.equal(formatDeadlineSlack(30, 'none'), null)
  assert.equal(formatDeadlineSlack(30, 'unknown'), null)

  assert.deepEqual(getDeadlineStatusMeta('missed'), { label: 'Overdue', tone: 'danger' })
  assert.deepEqual(getDeadlineStatusMeta('at_risk'), { label: 'At risk', tone: 'amber' })
  assert.deepEqual(getDeadlineStatusMeta('tight'), { label: 'Tight', tone: 'amber' })
  assert.deepEqual(getDeadlineStatusMeta('on_track'), { label: 'On track', tone: 'teal' })
  assert.deepEqual(getDeadlineStatusMeta('unknown'), { label: 'Beyond 7d', tone: 'muted' })
  assert.equal(getDeadlineStatusMeta('none'), null)
  assert.equal(getDeadlineStatusMeta(undefined), null)
})

test('gracefully handles older schedule payloads without deadline metadata', () => {
  const legacySchedule = {
    date: '2026-12-05',
    days: [{ date: '2026-12-05', schedule: [{ task_id: 1, task: 'Legacy Task', duration: 60, type: 'task' }] }],
    unscheduled_tasks: [{ task_id: 2, task: 'Legacy Unscheduled', duration: 30, type: 'unscheduled' }],
  }

  assert.deepEqual(consolidateDeadlineWarnings(legacySchedule, []), [])
  assert.deepEqual(consolidateDeadlineWarnings(null, []), [])

  assert.deepEqual(getTaskDeadlineDisplay(legacySchedule.days[0].schedule[0]), {
    statusMeta: null,
    slackText: null,
    remainingMinutes: null,
  })
  assert.deepEqual(getTaskDeadlineDisplay(legacySchedule.unscheduled_tasks[0]), {
    statusMeta: null,
    slackText: null,
    remainingMinutes: 30,
  })
})

test('frontend pages and App state integrate deadline metadata and warnings cleanly', () => {
  const appSrc = fs.readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')
  const calendarSrc = fs.readFileSync(new URL('../components/pages/CalendarPage.jsx', import.meta.url), 'utf8')
  const todaySrc = fs.readFileSync(new URL('../components/pages/TodayPage.jsx', import.meta.url), 'utf8')

  assert.match(appSrc, /consolidateDeadlineWarnings\(scheduleData,\s*tasks\)/)
  assert.match(appSrc, /deadlineWarnings=\{deadlineWarnings\}/)
  assert.match(calendarSrc, /getTaskDeadlineDisplay/)
  assert.match(calendarSrc, /deadline-summary-strip/)
  assert.match(todaySrc, /deadline-attention-panel/)
  assert.match(todaySrc, /getTaskDeadlineDisplay/)
})
