import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  EMPTY_WEARABLE_DRAFT,
  SAMPLE_WEARABLE_SNAPSHOT,
  computeWearableEnergyPreview,
  getWearableStatusLabel,
  isWearableDraftMatchingSnapshot,
  normalizeWearableResponse,
  validateWearableDraft,
  wearableSnapshotToDraft,
} from './wearable.js'

test('normalizeWearableResponse maps empty messages to null and keeps valid snapshots', () => {
  assert.equal(normalizeWearableResponse(null), null)
  assert.equal(normalizeWearableResponse({ message: 'No wearable data available' }), null)
  assert.deepEqual(
    normalizeWearableResponse({
      sleep_hours: 7.5,
      resting_heart_rate: 58,
      hrv: 62,
      steps: 8500,
      active_minutes: 45,
    }),
    {
      sleep_hours: 7.5,
      resting_heart_rate: 58,
      hrv: 62,
      steps: 8500,
      active_minutes: 45,
    },
  )
})

test('validateWearableDraft validates bounds and produces numeric payload', () => {
  const valid = validateWearableDraft(SAMPLE_WEARABLE_SNAPSHOT)
  assert.equal(valid.valid, true)
  assert.deepEqual(valid.payload, {
    sleep_hours: 7.5,
    resting_heart_rate: 58,
    hrv: 62,
    steps: 8500,
    active_minutes: 45,
  })

  const zeroBoundary = validateWearableDraft({
    sleep_hours: '0',
    resting_heart_rate: '40',
    hrv: '0',
    steps: '0',
    active_minutes: '0',
  })
  assert.equal(zeroBoundary.valid, true)

  assert.equal(validateWearableDraft(EMPTY_WEARABLE_DRAFT).valid, false)
  assert.equal(validateWearableDraft({ ...SAMPLE_WEARABLE_SNAPSHOT, sleep_hours: '25' }).valid, false)
  assert.equal(validateWearableDraft({ ...SAMPLE_WEARABLE_SNAPSHOT, sleep_hours: '-1' }).valid, false)
  assert.equal(validateWearableDraft({ ...SAMPLE_WEARABLE_SNAPSHOT, resting_heart_rate: '0' }).valid, false)
  assert.equal(validateWearableDraft({ ...SAMPLE_WEARABLE_SNAPSHOT, hrv: '-2' }).valid, false)
  assert.equal(validateWearableDraft({ ...SAMPLE_WEARABLE_SNAPSHOT, steps: '10.5' }).valid, false)
  assert.equal(validateWearableDraft({ ...SAMPLE_WEARABLE_SNAPSHOT, active_minutes: '-5' }).valid, false)
})

test('wearable status labels, draft conversion, and heuristic preview match backend rules', () => {
  assert.equal(getWearableStatusLabel(null), 'No snapshot')
  assert.equal(computeWearableEnergyPreview(null), null)

  const high = {
    sleep_hours: 8.5,
    resting_heart_rate: 55,
    hrv: 65,
    steps: 9000,
    active_minutes: 45,
  }
  assert.equal(getWearableStatusLabel(high), 'Snapshot saved')
  assert.equal(computeWearableEnergyPreview(high), 5)

  const low = {
    sleep_hours: 5,
    resting_heart_rate: 72,
    hrv: 30,
    steps: 2000,
    active_minutes: 5,
  }
  assert.equal(computeWearableEnergyPreview(low), 1)

  const draft = wearableSnapshotToDraft(high)
  assert.equal(isWearableDraftMatchingSnapshot(draft, high), true)
  assert.equal(isWearableDraftMatchingSnapshot({ ...draft, steps: '9100' }, high), false)
})
