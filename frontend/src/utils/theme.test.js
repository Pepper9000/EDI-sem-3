import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  nextThemePreference,
  persistThemePreference,
  readThemePreference,
  resolveTheme,
} from './theme.js'

function createStorage() {
  const values = new Map()
  return {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  }
}

test('theme preference persists across reloads and system mode follows the OS preference', () => {
  const storage = createStorage()

  assert.equal(readThemePreference(storage), 'light')
  assert.equal(persistThemePreference('system', storage), true)
  assert.equal(readThemePreference(storage), 'system')
  assert.equal(resolveTheme('system', true), 'dark')
  assert.equal(resolveTheme('system', false), 'light')
})

test('theme toggle switches to an explicit theme and rejects invalid persisted preferences', () => {
  const storage = createStorage()
  assert.equal(nextThemePreference('dark'), 'light')
  assert.equal(nextThemePreference('light'), 'dark')
  assert.throws(() => persistThemePreference('sepia', storage), TypeError)
  storage.setItem('dayplan_theme', 'sepia')
  assert.equal(readThemePreference(storage), 'light')
})
