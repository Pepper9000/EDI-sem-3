export const EMPTY_WEARABLE_DRAFT = {
  sleep_hours: '',
  resting_heart_rate: '',
  hrv: '',
  steps: '',
  active_minutes: '',
}

export const SAMPLE_WEARABLE_SNAPSHOT = {
  sleep_hours: '7.5',
  resting_heart_rate: '58',
  hrv: '62',
  steps: '8500',
  active_minutes: '45',
}

export function normalizeWearableResponse(payload) {
  if (!payload || typeof payload !== 'object') return null
  if (typeof payload.sleep_hours !== 'number' || typeof payload.resting_heart_rate !== 'number') {
    return null
  }
  return {
    sleep_hours: payload.sleep_hours,
    resting_heart_rate: payload.resting_heart_rate,
    hrv: payload.hrv,
    steps: payload.steps,
    active_minutes: payload.active_minutes,
  }
}

export function wearableSnapshotToDraft(snapshot) {
  if (!snapshot) return { ...EMPTY_WEARABLE_DRAFT }
  return {
    sleep_hours: String(snapshot.sleep_hours ?? ''),
    resting_heart_rate: String(snapshot.resting_heart_rate ?? ''),
    hrv: String(snapshot.hrv ?? ''),
    steps: String(snapshot.steps ?? ''),
    active_minutes: String(snapshot.active_minutes ?? ''),
  }
}

export function validateWearableDraft(draft) {
  const raw = draft || {}
  const requiredKeys = [
    ['sleep_hours', 'Sleep hours'],
    ['resting_heart_rate', 'Resting heart rate'],
    ['hrv', 'HRV'],
    ['steps', 'Steps'],
    ['active_minutes', 'Active minutes'],
  ]
  for (const [key, label] of requiredKeys) {
    if (raw[key] === '' || raw[key] === null || raw[key] === undefined) {
      return { valid: false, payload: null, error: `${label} is required.` }
    }
  }

  const sleepHours = Number(raw.sleep_hours)
  const restingHeartRate = Number(raw.resting_heart_rate)
  const hrv = Number(raw.hrv)
  const steps = Number(raw.steps)
  const activeMinutes = Number(raw.active_minutes)

  if (!Number.isFinite(sleepHours) || sleepHours < 0 || sleepHours > 24) {
    return { valid: false, payload: null, error: 'Sleep hours must be between 0 and 24.' }
  }
  if (!Number.isInteger(restingHeartRate) || restingHeartRate <= 0) {
    return { valid: false, payload: null, error: 'Resting heart rate must be a positive whole number.' }
  }
  if (!Number.isFinite(hrv) || hrv < 0) {
    return { valid: false, payload: null, error: 'HRV must be 0 or greater.' }
  }
  if (!Number.isInteger(steps) || steps < 0) {
    return { valid: false, payload: null, error: 'Steps must be a whole number of 0 or greater.' }
  }
  if (!Number.isInteger(activeMinutes) || activeMinutes < 0) {
    return { valid: false, payload: null, error: 'Active minutes must be a whole number of 0 or greater.' }
  }

  return {
    valid: true,
    payload: {
      sleep_hours: sleepHours,
      resting_heart_rate: restingHeartRate,
      hrv,
      steps,
      active_minutes: activeMinutes,
    },
    error: null,
  }
}

export function getWearableStatusLabel(snapshot) {
  return snapshot ? 'Snapshot saved' : 'No snapshot'
}

export function computeWearableEnergyPreview(snapshot) {
  if (!snapshot) return null
  let score = 0
  if (snapshot.sleep_hours >= 8) {
    score += 2
  } else if (snapshot.sleep_hours >= 6) {
    score += 1
  }
  if (snapshot.resting_heart_rate < 65) score += 1
  if (snapshot.hrv >= 50) score += 1
  if (snapshot.steps >= 7000) score += 1
  return Math.max(1, Math.min(5, score))
}

export function isWearableDraftMatchingSnapshot(draft, snapshot) {
  if (!snapshot) return false
  const target = wearableSnapshotToDraft(snapshot)
  return (
    String(draft?.sleep_hours ?? '') === target.sleep_hours
    && String(draft?.resting_heart_rate ?? '') === target.resting_heart_rate
    && String(draft?.hrv ?? '') === target.hrv
    && String(draft?.steps ?? '') === target.steps
    && String(draft?.active_minutes ?? '') === target.active_minutes
  )
}
