import React from 'react'
import { SunIcon, MoonIcon } from './Icons'

export function Header({
  activePage,
  activeDate,
  activeIsToday,
  onOpenMobileNav,
  mobileSidebarOpen = false,
  statusMessage,
  error,
  theme = 'light',
  onToggleTheme,
}) {
  const pageTitles = {
    today: { title: "Today's Briefing", eyebrow: 'DAILY OVERVIEW' },
    calendar: { title: '7-Day Calendar', eyebrow: 'SCHEDULE & TIME TRACKS' },
    tasks: { title: 'Tasks & Queue', eyebrow: 'TASK MANAGEMENT' },
    history: { title: 'Completion History', eyebrow: '30-DAY RETROSPECTIVE' },
    availability: { title: 'Time & Availability', eyebrow: 'HOURS & BUSY COMMITMENTS' },
    readiness: { title: 'Daily Readiness', eyebrow: 'ENERGY & SLEEP LOG' },
    insights: { title: 'Productivity Insights', eyebrow: 'PERFORMANCE & ANALYTICS' },
    feedback: { title: 'Task Feedback', eyebrow: 'OUTCOMES & RATINGS' },
    help: { title: 'Help & User Guide', eyebrow: 'DOCUMENTATION & WORKFLOWS' },
    settings: { title: 'Settings', eyebrow: 'PREFERENCES & ACCOUNT' },
  }

  const currentMeta = pageTitles[activePage] || { title: 'DayPlan', eyebrow: 'ADAPTIVE PLANNER' }

  return (
    <header className="page-header" aria-label="Page header">
      <div className="header-left">
        <button
          type="button"
          className="mobile-menu-btn"
          onClick={onOpenMobileNav}
          aria-label="Open navigation menu"
          aria-expanded={mobileSidebarOpen}
          aria-controls="main-navigation-sidebar"
        >
          <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <line x1="3" y1="12" x2="21" y2="12" />
            <line x1="3" y1="6" x2="21" y2="6" />
            <line x1="3" y1="18" x2="21" y2="18" />
          </svg>
        </button>
        <div>
          <span className="header-eyebrow">{currentMeta.eyebrow}</span>
          <h1 className="header-title">{currentMeta.title}</h1>
        </div>
      </div>

      <div className="header-right">
        {onToggleTheme && (
          <button
            type="button"
            className="header-theme-toggle"
            onClick={onToggleTheme}
            aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
            title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          >
            {theme === 'dark' ? <SunIcon size={15} /> : <MoonIcon size={15} />}
          </button>
        )}
        {error && (
          <div className="header-error-pill" role="alert">
            <span className="error-dot" />
            <span>{error}</span>
          </div>
        )}
        {statusMessage && !error && (
          <div className="header-status-pill" role="status">
            <span className="status-dot pulsing" />
            <span>{statusMessage}</span>
          </div>
        )}
        <div className="header-date-badge" title="Active planning date">
          <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
            <line x1="16" y1="2" x2="16" y2="6" /><line x1="8" y1="2" x2="8" y2="6" />
            <line x1="3" y1="10" x2="21" y2="10" />
          </svg>
          <span>{activeDate}{activeIsToday ? ' (Today)' : ''}</span>
        </div>
      </div>
    </header>
  )
}
