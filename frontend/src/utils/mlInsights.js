export function deriveMlModelState(mlStatusState = null, mlEvaluationState = null) {
  // 1. Model status classification
  const statusData = mlStatusState?.data ?? null
  const statusError = mlStatusState?.error ?? null

  let statusKind = 'unavailable'
  let statusLabel = 'Unavailable'
  let statusTone = 'muted'
  let statusMessage = 'Model status is unavailable.'

  if (statusError) {
    statusKind = 'error'
    statusLabel = 'Error loading status'
    statusTone = 'danger'
    statusMessage = statusError
  } else if (statusData) {
    if (statusData.status === 'ready' || statusData.can_train === true) {
      statusKind = 'trained'
      statusLabel = statusData.model_status ? `Trained (${statusData.model_status})` : 'Trained (Ready)'
      statusTone = 'teal'
      statusMessage = statusData.message || 'Model is trained on recorded feedback.'
    } else {
      statusKind = 'untrained'
      const recordCount = Number.isFinite(statusData.feedback_records) ? statusData.feedback_records : 0
      statusLabel = recordCount === 0
        ? 'Untrained (No feedback)'
        : `Untrained (${statusData.model_status || 'Collecting feedback'})`
      statusTone = 'amber'
      statusMessage = statusData.message || 'Collecting feedback before training.'
    }
  }

  // 2. Evaluation classification
  const evalData = mlEvaluationState?.data ?? null
  const evalError = mlEvaluationState?.error ?? null

  let evalKind = 'unavailable'
  let evalLabel = 'Unavailable'
  let evalTone = 'muted'
  let evalMessage = 'Offline LOOCV evaluation is unavailable.'
  let evalLimitations = null

  if (evalError) {
    evalKind = 'error'
    evalLabel = 'Error loading evaluation'
    evalTone = 'danger'
    evalMessage = evalError
  } else if (evalData) {
    evalLimitations = evalData.limitations || null
    if (evalData.evaluation_status === 'evaluated') {
      evalKind = 'evaluated'
      evalLabel = 'Evaluated (LOOCV)'
      evalTone = 'teal'
      evalMessage = evalData.message || 'Offline Leave-One-Out Cross-Validation completed.'
    } else if (
      evalData.evaluation_status === 'insufficient_sample' ||
      evalData.evaluation_status === 'insufficient_class_diversity'
    ) {
      evalKind = 'insufficient_data'
      evalLabel = evalData.evaluation_status === 'insufficient_class_diversity'
        ? 'Insufficient class diversity'
        : 'Insufficient sample'
      evalTone = 'amber'
      evalMessage = evalData.message || 'Insufficient data for offline evaluation.'
    } else {
      evalKind = 'unavailable'
      evalLabel = 'Unavailable'
      evalTone = 'muted'
      evalMessage = evalData.message || 'Evaluation status is unavailable.'
    }
  }

  const metrics = evalKind === 'evaluated' && evalData
    ? {
        sampleSize: evalData.sample_size ?? null,
        positiveCount: evalData.positive_class_count ?? evalData.class_distribution?.completed ?? null,
        negativeCount: evalData.negative_class_count ?? evalData.class_distribution?.not_completed ?? null,
        modelBrierScore: evalData.model_brier_score ?? null,
        baselineBrierScore: evalData.baseline_brier_score ?? null,
        modelAccuracy: evalData.model_accuracy ?? null,
        baselineAccuracy: evalData.baseline_accuracy ?? null,
        modelBalancedAccuracy: evalData.model_balanced_accuracy ?? null,
        baselineBalancedAccuracy: evalData.baseline_balanced_accuracy ?? null,
        brierScoreImproved: typeof evalData.brier_score_improved === 'boolean' ? evalData.brier_score_improved : null,
      }
    : null

  return {
    statusKind,
    statusLabel,
    statusTone,
    statusMessage,
    feedbackRecords: statusData?.feedback_records ?? evalData?.sample_size ?? null,
    learningSignal: statusData?.learning_signal ?? null,
    canTrain: typeof statusData?.can_train === 'boolean' ? statusData.can_train : null,
    canEvaluate: typeof statusData?.can_evaluate === 'boolean' ? statusData.can_evaluate : null,
    evalKind,
    evalLabel,
    evalTone,
    evalMessage,
    evalLimitations,
    sampleSize: evalData?.sample_size ?? null,
    positiveCount: evalData?.positive_class_count ?? evalData?.class_distribution?.completed ?? null,
    negativeCount: evalData?.negative_class_count ?? evalData?.class_distribution?.not_completed ?? null,
    metrics,
  }
}
