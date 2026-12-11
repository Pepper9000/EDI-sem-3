export const WHEEL_DESTINATIONS = [
  { id: 'today', code: '01', label: 'Today' },
  { id: 'calendar', code: '02', label: 'Calendar' },
  { id: 'tasks', code: '03', label: 'Tasks' },
  { id: 'availability', code: '04', label: 'Preferred Hours' },
  { id: 'readiness', code: '05', label: 'Readiness' },
  { id: 'feedback', code: '06', label: 'Feedback' },
  { id: 'insights', code: '07', label: 'Insights' },
]

export const WORKSPACE_ROUTES = {
  '/today': { page: 'today', subTab: 'active' },
  '/calendar': { page: 'calendar', subTab: 'active' },
  '/tasks': { page: 'tasks', subTab: 'active' },
  '/history': { page: 'tasks', subTab: 'history' },
  '/availability': { page: 'availability', subTab: 'active' },
  '/readiness': { page: 'readiness', subTab: 'active' },
  '/feedback': { page: 'feedback', subTab: 'active' },
  '/insights': { page: 'insights', subTab: 'active' },
  '/settings': { page: 'settings', subTab: 'active' },
}

export function resolveWheelIndex(activePage) {
  if (activePage === 'history') {
    return WHEEL_DESTINATIONS.findIndex((item) => item.id === 'tasks')
  }
  const idx = WHEEL_DESTINATIONS.findIndex((item) => item.id === activePage)
  return idx >= 0 ? idx : 0
}

export function parseAppLocation(pathname = '/', search = '', hash = '') {
  const rawHash = (hash || '').trim()
  if (rawHash.startsWith('#/')) {
    const [hashPath, hashQuery = ''] = rawHash.slice(1).split('?')
    return parseAppLocation(hashPath, hashQuery ? `?${hashQuery}` : '', '')
  }

  const normalizedPath = (pathname || '/').replace(/\/+$/, '') || '/'
  if (normalizedPath === '/' || normalizedPath === '/overview') {
    return { view: 'overview', page: 'today', subTab: 'active' }
  }
  if (normalizedPath === '/login' || normalizedPath === '/auth') {
    return { view: 'auth', page: 'today', subTab: 'active' }
  }

  const route = WORKSPACE_ROUTES[normalizedPath]
  if (route) {
    const params = new URLSearchParams(search || '')
    const subTab = route.page === 'tasks' && params.get('tab') === 'history'
      ? 'history'
      : route.subTab
    return { view: 'workspace', page: route.page, subTab }
  }

  return { view: 'overview', page: 'today', subTab: 'active' }
}

export function buildPathForPage(pageId, subTab = 'active') {
  if (pageId === 'overview' || pageId === 'home') return '/'
  if (pageId === 'history' || (pageId === 'tasks' && subTab === 'history')) {
    return '/tasks?tab=history'
  }
  return `/${pageId}`
}
