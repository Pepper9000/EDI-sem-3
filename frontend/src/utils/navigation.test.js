import test from 'node:test'
import assert from 'node:assert/strict'
import { buildPathForPage, parseAppLocation } from './navigation.js'

test('parseAppLocation resolves / and /overview to overview and workspace paths directly', () => {
  assert.deepEqual(parseAppLocation('/'), { view: 'overview', page: 'today', subTab: 'active' })
  assert.deepEqual(parseAppLocation('/overview'), { view: 'overview', page: 'today', subTab: 'active' })
  assert.deepEqual(parseAppLocation('/today'), { view: 'workspace', page: 'today', subTab: 'active' })
  assert.deepEqual(parseAppLocation('/tasks'), { view: 'workspace', page: 'tasks', subTab: 'active' })
  assert.deepEqual(parseAppLocation('/tasks', '?tab=history'), { view: 'workspace', page: 'tasks', subTab: 'history' })
  assert.deepEqual(parseAppLocation('/history'), { view: 'workspace', page: 'tasks', subTab: 'history' })
  assert.deepEqual(parseAppLocation('/settings'), { view: 'workspace', page: 'settings', subTab: 'active' })
  assert.deepEqual(parseAppLocation('/', '', '#/calendar'), { view: 'workspace', page: 'calendar', subTab: 'active' })
})

test('buildPathForPage constructs expected workspace and overview paths', () => {
  assert.equal(buildPathForPage('overview'), '/')
  assert.equal(buildPathForPage('today'), '/today')
  assert.equal(buildPathForPage('tasks', 'active'), '/tasks')
  assert.equal(buildPathForPage('tasks', 'history'), '/tasks?tab=history')
  assert.equal(buildPathForPage('history'), '/tasks?tab=history')
})
