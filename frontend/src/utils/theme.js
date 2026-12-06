const THEME_STORAGE_KEY = 'dayplan_theme'
const THEME_PREFERENCES = new Set(['light', 'dark', 'system'])

export function readThemePreference(storage) {
  try {
    const preference = (storage ?? globalThis.localStorage)?.getItem(THEME_STORAGE_KEY)
    return THEME_PREFERENCES.has(preference) ? preference : 'light'
  } catch {
    return 'light'
  }
}

export function persistThemePreference(preference, storage) {
  if (!THEME_PREFERENCES.has(preference)) {
    throw new TypeError('Theme preference must be light, dark, or system.')
  }
  try {
    const targetStorage = storage ?? globalThis.localStorage
    targetStorage?.setItem(THEME_STORAGE_KEY, preference)
  } catch {
    return false
  }
  return true
}

export function resolveTheme(preference, systemPrefersDark) {
  if (preference === 'system') return systemPrefersDark ? 'dark' : 'light'
  return preference === 'dark' ? 'dark' : 'light'
}

export function nextThemePreference(resolvedTheme) {
  return resolvedTheme === 'dark' ? 'light' : 'dark'
}
