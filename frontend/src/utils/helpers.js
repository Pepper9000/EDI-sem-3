export const GRID_START_HOUR = 7
export const GRID_END_HOUR = 23
export const GRID_HOURS = Array.from({ length: GRID_END_HOUR - GRID_START_HOUR + 1 }, (_, i) => GRID_START_HOUR + i)
export const PIXELS_PER_MINUTE = 1
export const GRID_HEIGHT = (GRID_END_HOUR - GRID_START_HOUR) * 60 * PIXELS_PER_MINUTE

export const timeToMinutes = (str = '00:00') => {
  const [h, m] = (str || '00:00').split(':').map(Number)
  return (h || 0) * 60 + (m || 0)
}

export const minutesToTime = (minutes = 0) => {
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`
}

export const formatMinutes = (minutes = 0) => {
  const hours = Math.floor(minutes / 60)
  const remainder = minutes % 60
  if (hours && remainder) return `${hours}h ${remainder}m`
  if (hours) return `${hours}h`
  return `${remainder}m`
}

export const hourLabel = (hour) => `${String(hour).padStart(2, '0')}:00`

export const energyForHour = (hour) => {
  if (hour >= 9 && hour < 12) return 5
  if (hour >= 12 && hour < 14) return 3
  if (hour >= 14 && hour < 17) return 4
  if (hour >= 17 && hour < 20) return 3
  if (hour >= 20 && hour < 22) return 2
  return 1
}

export const getDefaultSleepInterval = (dateStr) => {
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

export const feedbackChoices = {
  completion_status: [['completed', 'Completed'], ['partial', 'Partially done'], ['skipped', 'Skipped']],
  on_time: [['yes', 'On time'], ['no', 'Ran late']],
  rating: [['5', '★ 5'], ['4', '★ 4'], ['3', '★ 3'], ['2', '★ 2'], ['1', '★ 1']],
  difficulty_feedback: [['too_easy', 'Too easy'], ['about_right', 'About right'], ['too_hard', 'Too hard']],
  timing_feedback: [['too_early', 'Too early'], ['good_time', 'Good time'], ['too_late', 'Too late']],
  energy_impact: [['energized', 'More energized'], ['same', 'About the same'], ['drained', 'Drained']],
}
