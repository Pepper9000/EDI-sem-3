import assert from 'node:assert/strict'
import fs from 'node:fs'
import { test } from 'node:test'
import { api } from '../services/api.js'
import { deriveMlModelState } from './mlInsights.js'

test('api.getMlStatus and api.getMlEvaluation call expected endpoints', async () => {
  const originalFetch = globalThis.fetch
  const calls = []
  globalThis.fetch = async (url, options) => {
    calls.push({ url, options })
    return {
      ok: true,
      status: 200,
      headers: { get: () => 'application/json' },
      json: async () => (url.endsWith('/ml-status')
        ? { status: 'collecting_feedback', feedback_records: 2, can_train: false, can_evaluate: false, evaluation_status: 'insufficient_sample' }
        : { evaluation_status: 'insufficient_sample', sample_size: 2 }),
    }
  }

  try {
    const status = await api.getMlStatus()
    const evalRes = await api.getMlEvaluation()
    assert.equal(calls[0].url, 'http://127.0.0.1:8000/ml-status')
    assert.equal(calls[1].url, 'http://127.0.0.1:8000/ml/evaluation')
    assert.equal(status.status, 'collecting_feedback')
    assert.equal(evalRes.evaluation_status, 'insufficient_sample')
  } finally {
    globalThis.fetch = originalFetch
  }
})

test('distinguishes trained, untrained, insufficient_data, unavailable, and error states accurately', () => {
  // 1. Unavailable
  const unavail = deriveMlModelState(null, null)
  assert.equal(unavail.statusKind, 'unavailable')
  assert.equal(unavail.evalKind, 'unavailable')
  assert.equal(unavail.metrics, null)

  // 2. Untrained (0 feedback) + insufficient_sample
  const emptyState = deriveMlModelState(
    {
      data: {
        status: 'collecting_feedback',
        feedback_records: 0,
        model_status: 'Collecting feedback',
        message: 'Collecting feedback. The model needs more varied feedback before training.',
        can_train: false,
        can_evaluate: false,
        evaluation_status: 'insufficient_sample',
      },
      error: null,
    },
    {
      data: {
        evaluation_status: 'insufficient_sample',
        sample_size: 0,
        positive_class_count: 0,
        negative_class_count: 0,
        model_brier_score: null,
        message: 'Insufficient feedback records for offline evaluation.',
        limitations: 'Requires at least 10 records.',
      },
      error: null,
    }
  )
  assert.equal(emptyState.statusKind, 'untrained')
  assert.equal(emptyState.statusLabel, 'Untrained (No feedback)')
  assert.equal(emptyState.evalKind, 'insufficient_data')
  assert.equal(emptyState.evalLabel, 'Insufficient sample')
  assert.equal(emptyState.metrics, null)

  // 3. Trained + insufficient_class_diversity
  const trainedDiv = deriveMlModelState(
    {
      data: {
        status: 'ready',
        feedback_records: 10,
        model_status: 'Ready',
        message: 'The current model can use feedback to predict whether a task is likely to be completed.',
        can_train: true,
        can_evaluate: false,
        evaluation_status: 'insufficient_class_diversity',
      },
      error: null,
    },
    {
      data: {
        evaluation_status: 'insufficient_class_diversity',
        sample_size: 10,
        positive_class_count: 9,
        negative_class_count: 1,
        message: 'Insufficient class diversity for offline evaluation.',
        limitations: 'Requires >= 2 of each class.',
      },
      error: null,
    }
  )
  assert.equal(trainedDiv.statusKind, 'trained')
  assert.equal(trainedDiv.evalKind, 'insufficient_data')
  assert.equal(trainedDiv.evalLabel, 'Insufficient class diversity')
  assert.equal(trainedDiv.metrics, null)

  // 4. Trained + evaluated LOOCV metrics
  const evaluated = deriveMlModelState(
    {
      data: {
        status: 'ready',
        feedback_records: 12,
        model_status: 'Ready',
        can_train: true,
        can_evaluate: true,
        evaluation_status: 'evaluated',
      },
      error: null,
    },
    {
      data: {
        evaluation_status: 'evaluated',
        sample_size: 12,
        positive_class_count: 8,
        negative_class_count: 4,
        model_brier_score: 0.1421,
        baseline_brier_score: 0.2222,
        model_accuracy: 0.8333,
        baseline_accuracy: 0.6667,
        model_balanced_accuracy: 0.8125,
        baseline_balanced_accuracy: 0.5,
        brier_score_improved: true,
        message: 'Evaluated on 12 records.',
        limitations: 'Observational LOOCV only.',
      },
      error: null,
    }
  )
  assert.equal(evaluated.statusKind, 'trained')
  assert.equal(evaluated.evalKind, 'evaluated')
  assert.equal(evaluated.metrics.modelBrierScore, 0.1421)
  assert.equal(evaluated.metrics.baselineBrierScore, 0.2222)
  assert.equal(evaluated.metrics.brierScoreImproved, true)
  assert.equal(evaluated.metrics.modelBalancedAccuracy, 0.8125)

  // 5. Partial endpoint error resilience (status succeeds, evaluation errors)
  const partialErr = deriveMlModelState(
    { data: { status: 'ready', feedback_records: 5, model_status: 'Ready', can_train: true }, error: null },
    { data: null, error: 'Evaluation endpoint timeout' }
  )
  assert.equal(partialErr.statusKind, 'trained')
  assert.equal(partialErr.evalKind, 'error')
  assert.equal(partialErr.evalMessage, 'Evaluation endpoint timeout')
  assert.equal(partialErr.metrics, null)
})

test('InsightsPage and App wire ML endpoints without hardcoded >= 5 threshold or polling', () => {
  const appSrc = fs.readFileSync(new URL('../App.jsx', import.meta.url), 'utf8')
  const insightsSrc = fs.readFileSync(new URL('../components/pages/InsightsPage.jsx', import.meta.url), 'utf8')

  assert.match(appSrc, /api\.getMlStatus\(\)/)
  assert.match(appSrc, /api\.getMlEvaluation\(\)/)
  assert.match(appSrc, /mlStatusState=\{mlStatusState\}/)
  assert.match(appSrc, /mlEvaluationState=\{mlEvaluationState\}/)
  assert.doesNotMatch(insightsSrc, /totalFeedbackCount\s*>=\s*5/)
  assert.doesNotMatch(insightsSrc, /circadian hour/i)
  assert.match(insightsSrc, /deriveMlModelState\(mlStatusState,\s*mlEvaluationState\)/)
})
