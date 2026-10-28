export function calculateReadiness(energy = null, sleepHours = null, sleepQuality = null) {
  const subScores = {}
  const components = {}
  const availableInputs = []
  const missingInputs = []

  if (energy !== null && energy !== undefined && energy !== '') {
    const e = Math.max(1, Math.min(5, Number(energy)))
    const score = Number((((e - 1) / 4) * 100).toFixed(1))
    subScores.energy = score
    components.energy = { value: e, score }
    availableInputs.push('energy')
  } else {
    missingInputs.push('energy')
  }

  if (sleepHours !== null && sleepHours !== undefined && sleepHours !== '') {
    const h = Math.max(0, Math.min(24, Number(sleepHours)))
    let score = 50
    if (h >= 7 && h <= 9) score = 100
    else if (h >= 6 && h < 7) score = 70 + (h - 6) * 30
    else if (h >= 5 && h < 6) score = 40 + (h - 5) * 30
    else if (h < 5) score = Math.max(0, h * 8)
    else if (h > 9 && h <= 12) score = Math.max(60, 100 - (h - 9) * 13.33)
    score = Number(score.toFixed(1))
    subScores.sleep_hours = score
    components.sleep_hours = { value: h, score }
    availableInputs.push('sleep_hours')
  } else {
    missingInputs.push('sleep_hours')
  }

  if (sleepQuality !== null && sleepQuality !== undefined && sleepQuality !== '') {
    const q = Math.max(1, Math.min(5, Number(sleepQuality)))
    const score = Number((((q - 1) / 4) * 100).toFixed(1))
    subScores.sleep_quality = score
    components.sleep_quality = { value: q, score }
    availableInputs.push('sleep_quality')
  } else {
    missingInputs.push('sleep_quality')
  }

  if (availableInputs.length === 0) {
    return {
      score: null,
      level: 'unknown',
      is_complete: false,
      available_inputs: [],
      missing_inputs: ['energy', 'sleep_hours', 'sleep_quality'],
      components: {},
      summary: 'No readiness data recorded for this date.',
      formula_description: 'Composite heuristic combining energy (40%), sleep duration (35%), and sleep quality (25%) when available.',
      limitation_note: 'This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.',
    }
  }

  let weights = {}
  const isComplete = availableInputs.length === 3

  if (isComplete) {
    weights = { energy: 0.40, sleep_hours: 0.35, sleep_quality: 0.25 }
  } else if ('energy' in subScores && 'sleep_hours' in subScores) {
    weights = { energy: 0.55, sleep_hours: 0.45 }
  } else if ('energy' in subScores && 'sleep_quality' in subScores) {
    weights = { energy: 0.60, sleep_quality: 0.40 }
  } else if ('energy' in subScores) {
    weights = { energy: 1.0 }
  } else if ('sleep_hours' in subScores && 'sleep_quality' in subScores) {
    weights = { sleep_hours: 0.60, sleep_quality: 0.40 }
  } else if ('sleep_hours' in subScores) {
    weights = { sleep_hours: 1.0 }
  } else if ('sleep_quality' in subScores) {
    weights = { sleep_quality: 1.0 }
  }

  for (const [key, weight] of Object.entries(weights)) {
    if (components[key]) components[key].weight = weight
  }

  const rawScore = Object.entries(weights).reduce((sum, [key, weight]) => sum + subScores[key] * weight, 0)
  const score = Math.max(0, Math.min(100, Math.round(rawScore)))
  const level = score >= 70 ? 'high' : score >= 40 ? 'moderate' : 'low'

  let summary = ''
  if (isComplete) {
    summary = `Readiness is ${level} (${score}/100) based on ${sleepHours}h sleep, sleep quality ${sleepQuality}/5, and energy ${energy}/5.`
  } else if ('energy' in subScores && availableInputs.length === 1) {
    summary = `Readiness is ${level} (${score}/100) based on reported energy ${energy}/5. Sleep duration and quality were not recorded.`
  } else {
    const parts = []
    if (energy !== null && energy !== undefined && energy !== '') parts.push(`energy ${energy}/5`)
    if (sleepHours !== null && sleepHours !== undefined && sleepHours !== '') parts.push(`${sleepHours}h sleep`)
    if (sleepQuality !== null && sleepQuality !== undefined && sleepQuality !== '') parts.push(`quality ${sleepQuality}/5`)
    const missingStr = missingInputs.map((m) => m.replace('_', ' ')).join(', ')
    summary = `Partial check-in: readiness is ${level} (${score}/100) based on ${parts.join(', ')}. Missing inputs: ${missingStr}.`
  }

  return {
    score,
    level,
    is_complete: isComplete,
    available_inputs: availableInputs,
    missing_inputs: missingInputs,
    components,
    summary,
    formula_description: 'Composite heuristic combining energy (40%), sleep duration (35%), and sleep quality (25%) when available.',
    limitation_note: 'This readiness score is an unvalidated planning heuristic, not a medical measurement or scientifically validated prediction of cognitive performance.',
  }
}

export function computeProductivityInsights(feedbackList = [], checkinsList = []) {
  const durCheckins = checkinsList.filter((c) => c.sleep_hours !== null && c.sleep_hours !== undefined)
  const qualCheckins = checkinsList.filter((c) => c.sleep_quality !== null && c.sleep_quality !== undefined)
  const completeCheckinsCount = checkinsList.filter(
    (c) => c.sleep_hours !== null && c.sleep_hours !== undefined && c.sleep_quality !== null && c.sleep_quality !== undefined
  ).length
  const scores = checkinsList
    .map((c) => calculateReadiness(c.energy, c.sleep_hours, c.sleep_quality).score)
    .filter((s) => s !== null && s !== undefined)

  const readinessSummary = {
    checkins_recorded: checkinsList.length,
    complete_checkins_count: completeCheckinsCount,
    sleep_duration_sample_size: durCheckins.length,
    avg_sleep_hours: durCheckins.length > 0
      ? Number((durCheckins.reduce((sum, c) => sum + Number(c.sleep_hours), 0) / durCheckins.length).toFixed(1))
      : null,
    sleep_quality_sample_size: qualCheckins.length,
    avg_sleep_quality: qualCheckins.length > 0
      ? Number((qualCheckins.reduce((sum, c) => sum + Number(c.sleep_quality), 0) / qualCheckins.length).toFixed(1))
      : null,
    avg_readiness_score: scores.length > 0
      ? Number((scores.reduce((sum, s) => sum + s, 0) / scores.length).toFixed(1))
      : null,
    note: checkinsList.length === 0
      ? 'No daily check-ins recorded yet.'
      : completeCheckinsCount === 0
        ? 'All recorded check-ins are energy-only (sleep inputs omitted).'
        : `${completeCheckinsCount} complete check-in(s) with sleep data recorded.`,
  }

  const totalOutcomes = feedbackList.length

  if (totalOutcomes === 0) {
    return {
      total_outcomes: 0,
      completed_count: 0,
      completion_rate: null,
      on_time_recorded_count: 0,
      on_time_count: 0,
      on_time_rate: null,
      rating_recorded_count: 0,
      average_rating: null,
      duration_metrics: {
        sample_size: 0,
        avg_planned_duration: null,
        avg_actual_duration: null,
        duration_diff_minutes: null,
      },
      compatibility_comparison: {
        matched: { sample_size: 0, completed_count: 0, completion_rate: null },
        mismatched: { sample_size: 0, completed_count: 0, completion_rate: null },
      },
      by_energy: [],
      by_difficulty: [],
      readiness_summary: readinessSummary,
      data_status: 'no_data',
      sample_size_adequate: false,
      summary: 'No task outcomes recorded yet. Complete check-ins to view productivity insights.',
      cautionary_note: 'Observational correlation does not establish causation. Task outcomes depend on interruptions, personal pacing, and estimation error as well as scheduling.',
    }
  }

  const completedRecords = feedbackList.filter(
    (f) => f.completion_status === 'completed' || (f.completion_status == null && f.completed)
  )
  const completedCount = completedRecords.length
  const completionRate = Number(((completedCount / totalOutcomes) * 100).toFixed(1))

  const onTimeRecords = feedbackList.filter((f) => f.on_time !== null && f.on_time !== undefined)
  const onTimeRecordedCount = onTimeRecords.length
  const onTimeCount = onTimeRecords.filter((f) => f.on_time === true).length
  const onTimeRate = onTimeRecordedCount > 0
    ? Number(((onTimeCount / onTimeRecordedCount) * 100).toFixed(1))
    : null

  const ratedRecords = feedbackList.filter((f) => f.rating !== null && f.rating !== undefined && Number.isFinite(f.rating))
  const ratingRecordedCount = ratedRecords.length
  const averageRating = ratingRecordedCount > 0
    ? Number((ratedRecords.reduce((sum, f) => sum + f.rating, 0) / ratingRecordedCount).toFixed(1))
    : null

  // Strictly where actual_duration was genuinely supplied
  const actualDurRecords = feedbackList.filter(
    (f) => f.actual_duration !== null && f.actual_duration !== undefined && f.actual_duration > 0
  )
  const durSample = actualDurRecords.length
  let durationMetrics = {
    sample_size: 0,
    avg_planned_duration: null,
    avg_actual_duration: null,
    duration_diff_minutes: null,
  }
  if (durSample > 0) {
    const avgPlanned = Number((actualDurRecords.reduce((sum, f) => sum + f.duration, 0) / durSample).toFixed(1))
    const avgActual = Number((actualDurRecords.reduce((sum, f) => sum + f.actual_duration, 0) / durSample).toFixed(1))
    durationMetrics = {
      sample_size: durSample,
      avg_planned_duration: avgPlanned,
      avg_actual_duration: avgActual,
      duration_diff_minutes: Number((avgActual - avgPlanned).toFixed(1)),
    }
  }

  const calcGroup = (records) => {
    const count = records.length
    if (count === 0) return { sample_size: 0, completed_count: 0, completion_rate: null }
    const comp = records.filter(
      (f) => f.completion_status === 'completed' || (f.completion_status == null && f.completed)
    ).length
    return {
      sample_size: count,
      completed_count: comp,
      completion_rate: Number(((comp / count) * 100).toFixed(1)),
    }
  }

  const matchedRecords = feedbackList.filter((f) => Math.abs(f.difficulty - f.energy) <= 1)
  const mismatchedRecords = feedbackList.filter((f) => Math.abs(f.difficulty - f.energy) > 1)

  const compatibilityComparison = {
    matched: calcGroup(matchedRecords),
    mismatched: calcGroup(mismatchedRecords),
  }

  const byEnergy = []
  for (let level = 1; level <= 5; level += 1) {
    const records = feedbackList.filter((f) => f.energy === level)
    if (records.length > 0) {
      const res = calcGroup(records)
      res.energy = level
      byEnergy.push(res)
    }
  }

  const byDifficulty = []
  for (let diff = 1; diff <= 5; diff += 1) {
    const records = feedbackList.filter((f) => f.difficulty === diff)
    if (records.length > 0) {
      const res = calcGroup(records)
      res.difficulty = diff
      byDifficulty.push(res)
    }
  }

  const sampleSizeAdequate = totalOutcomes >= 5
  let dataStatus = 'insufficient_sample'
  let summary = ''
  if (totalOutcomes < 5) {
    dataStatus = 'insufficient_sample'
    summary = `Preliminary data: ${totalOutcomes} task outcome(s) recorded. A minimum sample size of 5 check-ins is recommended before assessing whether energy-aware placement correlates with completion.`
  } else {
    dataStatus = 'sufficient_sample'
    const matchedStat = compatibilityComparison.matched
    const mismatchedStat = compatibilityComparison.mismatched
    if (matchedStat.sample_size > 0 && mismatchedStat.sample_size > 0) {
      summary = `Observed ${totalOutcomes} outcomes: energy-matched tasks had a ${matchedStat.completion_rate}% completion rate (N=${matchedStat.sample_size}) vs ${mismatchedStat.completion_rate}% for mismatched tasks (N=${mismatchedStat.sample_size}).`
    } else {
      summary = `Observed outcomes across ${totalOutcomes} task check-in(s).`
    }
  }

  return {
    total_outcomes: totalOutcomes,
    completed_count: completedCount,
    completion_rate: completionRate,
    on_time_recorded_count: onTimeRecordedCount,
    on_time_count: onTimeCount,
    on_time_rate: onTimeRate,
    rating_recorded_count: ratingRecordedCount,
    average_rating: averageRating,
    duration_metrics: durationMetrics,
    compatibility_comparison: compatibilityComparison,
    by_energy: byEnergy,
    by_difficulty: byDifficulty,
    readiness_summary: readinessSummary,
    data_status: dataStatus,
    sample_size_adequate: sampleSizeAdequate,
    summary,
    cautionary_note: 'Observational correlation does not establish causation. Task outcomes depend on interruptions, personal pacing, and estimation error as well as scheduling.',
  }
}
