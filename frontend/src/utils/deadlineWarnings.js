import { formatMinutes } from './helpers.js'

export const DEADLINE_STATUS_META = {
  missed: { label: 'Overdue', tone: 'danger' },
  at_risk: { label: 'At risk', tone: 'amber' },
  tight: { label: 'Tight', tone: 'amber' },
  on_track: { label: 'On track', tone: 'teal' },
  unknown: { label: 'Beyond 7d', tone: 'muted' },
}

export function getDeadlineStatusMeta(status) {
  if (!status || status === 'none') return null
  return DEADLINE_STATUS_META[status] || null
}

export function formatDeadlineSlack(slackMinutes, status = null) {
  if (slackMinutes === null || slackMinutes === undefined || !Number.isFinite(slackMinutes)) {
    return null
  }
  if (status === 'none' || status === 'unknown') {
    return null
  }
  if (slackMinutes < 0) {
    return `${formatMinutes(Math.abs(slackMinutes))} short`
  }
  if (slackMinutes === 0) {
    return '0m slack'
  }
  return `${formatMinutes(slackMinutes)} slack`
}

export function consolidateDeadlineWarnings(scheduleData, tasks = []) {
  const rawWarnings = scheduleData?.deadline_warnings
  if (!Array.isArray(rawWarnings) || rawWarnings.length === 0) {
    return []
  }

  const completedTaskIds = new Set(
    (tasks || []).filter((t) => t && t.completed).map((t) => t.id)
  )

  const byKey = new Map()

  for (const warning of rawWarnings) {
    if (!warning) continue
    if (warning.task_id != null && completedTaskIds.has(warning.task_id)) {
      continue
    }

    const key = warning.task_id != null ? `id:${warning.task_id}` : `name:${warning.task || ''}`
    const status = warning.deadline_status === 'missed' ? 'missed' : 'at_risk'
    const shortfall = Number.isFinite(warning.shortfall_minutes) ? warning.shortfall_minutes : null
    const required = Number.isFinite(warning.required_minutes) ? warning.required_minutes : null
    const scheduled = Number.isFinite(warning.scheduled_minutes) ? warning.scheduled_minutes : null
    const slack = Number.isFinite(warning.deadline_slack_minutes) ? warning.deadline_slack_minutes : null

    const existing = byKey.get(key)
    if (!existing) {
      byKey.set(key, {
        task_id: warning.task_id ?? null,
        task: warning.task || 'Untitled task',
        deadline: warning.deadline || null,
        deadline_status: status,
        is_overdue: status === 'missed',
        status_label: status === 'missed' ? 'Overdue' : 'At risk',
        required_minutes: required,
        scheduled_minutes: scheduled,
        shortfall_minutes: shortfall,
        deadline_slack_minutes: slack,
        reason: warning.reason || '',
      })
    } else {
      if (status === 'missed' && existing.deadline_status !== 'missed') {
        existing.deadline_status = 'missed'
        existing.is_overdue = true
        existing.status_label = 'Overdue'
      }
      if (shortfall != null) {
        existing.shortfall_minutes = existing.shortfall_minutes != null
          ? Math.max(existing.shortfall_minutes, shortfall)
          : shortfall
      }
      if (slack != null) {
        existing.deadline_slack_minutes = existing.deadline_slack_minutes != null
          ? Math.min(existing.deadline_slack_minutes, slack)
          : slack
      }
      if (!existing.reason && warning.reason) {
        existing.reason = warning.reason
      }
    }
  }

  return Array.from(byKey.values()).sort((a, b) => {
    if (a.is_overdue !== b.is_overdue) return a.is_overdue ? -1 : 1
    if (a.deadline && b.deadline && a.deadline !== b.deadline) {
      return a.deadline.localeCompare(b.deadline)
    }
    return (a.task || '').localeCompare(b.task || '')
  })
}

export function getTaskDeadlineDisplay(item) {
  if (!item) {
    return { statusMeta: null, slackText: null, remainingMinutes: null }
  }
  const statusMeta = getDeadlineStatusMeta(item.deadline_status)
  const slackText = formatDeadlineSlack(item.deadline_slack_minutes, item.deadline_status)
  let remainingMinutes = null
  if (Number.isFinite(item.unscheduled_duration) && item.unscheduled_duration > 0) {
    remainingMinutes = item.unscheduled_duration
  } else if (item.type === 'unscheduled' && Number.isFinite(item.duration) && item.duration > 0) {
    remainingMinutes = item.duration
  }
  return { statusMeta, slackText, remainingMinutes }
}
