import React, { useCallback, useEffect, useRef, useState } from 'react'
import dayplanLogo from '../assets/dayplan-logo.png'
import { ChevronDownIcon, LogOutIcon, MoonIcon, SunIcon } from './Icons'

const MENU_ITEM_SELECTOR = '[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"]'

export function Header({
  activePage,
  activeDate,
  activeIsToday,
  statusMessage,
  error,
  theme = 'light',
  themePreference = 'light',
  setThemePreference,
  onToggleTheme,
  motionReduced = false,
  onToggleMotion,
  suppressTitleHeading = false,
  onNewTask,
  onOpenOverview,
  onNavigate,
  currentUser = null,
  onLogout,
}) {
  const [openMenu, setOpenMenu] = useState(null) // null | 'account' | 'kebab'
  const accountWrapRef = useRef(null)
  const accountTriggerRef = useRef(null)
  const accountMenuRef = useRef(null)
  const kebabWrapRef = useRef(null)
  const kebabTriggerRef = useRef(null)
  const kebabMenuRef = useRef(null)

  const pageTitles = {
    today: { title: "Today's Briefing", eyebrow: 'DAILY OVERVIEW' },
    calendar: { title: '7-Day Calendar', eyebrow: 'SCHEDULE & TIME TRACKS' },
    tasks: { title: 'Tasks & History', eyebrow: 'TASK MANAGEMENT' },
    availability: { title: 'Preferred Hours & Busy', eyebrow: 'SOFT PREFERENCES & HARD COMMITMENTS' },
    readiness: { title: 'Daily Readiness', eyebrow: 'ENERGY & SLEEP LOG' },
    insights: { title: 'Productivity Insights', eyebrow: 'PERFORMANCE & ANALYTICS' },
    feedback: { title: 'Task Feedback', eyebrow: 'OUTCOMES & RATINGS' },
    settings: { title: 'Settings', eyebrow: 'PREFERENCES & ACCOUNT' },
  }

  const currentMeta = pageTitles[activePage] || { title: 'DayPlan', eyebrow: 'ADAPTIVE PLANNER' }
  const username = currentUser?.username || 'User'
  const userEmail = currentUser?.email || null
  const userInitial = username.charAt(0).toUpperCase()
  const avatarSrc = currentUser?.profile_picture || null

  const closeMenu = useCallback((restoreTriggerFocus = false) => {
    setOpenMenu((prev) => {
      if (restoreTriggerFocus) {
        if (prev === 'account') {
          accountTriggerRef.current?.focus()
        } else if (prev === 'kebab') {
          kebabTriggerRef.current?.focus()
        }
      }
      return null
    })
  }, [])

  useEffect(() => {
    if (!openMenu) return undefined

    const activeMenuEl = openMenu === 'account' ? accountMenuRef.current : kebabMenuRef.current
    const activeWrapEl = openMenu === 'account' ? accountWrapRef.current : kebabWrapRef.current

    const frame = window.requestAnimationFrame(() => {
      const firstItem = activeMenuEl?.querySelector(MENU_ITEM_SELECTOR)
      if (firstItem instanceof HTMLElement) {
        firstItem.focus()
      }
    })

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        closeMenu(true)
        return
      }
      if (event.key === 'Tab') {
        setOpenMenu(null)
        return
      }
      if (!activeMenuEl) return
      const items = Array.from(activeMenuEl.querySelectorAll(MENU_ITEM_SELECTOR))
      if (items.length === 0) return

      const currentIdx = items.indexOf(document.activeElement)
      if (event.key === 'ArrowDown') {
        event.preventDefault()
        const nextIdx = currentIdx >= 0 ? (currentIdx + 1) % items.length : 0
        items[nextIdx]?.focus()
      } else if (event.key === 'ArrowUp') {
        event.preventDefault()
        const prevIdx = currentIdx >= 0 ? (currentIdx - 1 + items.length) % items.length : items.length - 1
        items[prevIdx]?.focus()
      } else if (event.key === 'Home') {
        event.preventDefault()
        items[0]?.focus()
      } else if (event.key === 'End') {
        event.preventDefault()
        items[items.length - 1]?.focus()
      }
    }

    const handlePointerDown = (event) => {
      if (activeWrapEl && !activeWrapEl.contains(event.target)) {
        setOpenMenu(null)
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    document.addEventListener('pointerdown', handlePointerDown)
    return () => {
      window.cancelAnimationFrame(frame)
      document.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('pointerdown', handlePointerDown)
    }
  }, [closeMenu, openMenu])

  const handleSelectTheme = (pref) => {
    if (setThemePreference) {
      setThemePreference(pref)
    } else if (onToggleTheme) {
      onToggleTheme()
    }
  }

  return (
    <header className="page-header" aria-label="Page header">
      <div className="header-left">
        <button
          type="button"
          className="header-brand-btn"
          onClick={onOpenOverview}
          aria-label="DayPlan Narrative Overview"
          title="Return to Narrative Overview"
        >
          <img src={dayplanLogo} alt="" className="brand-logo-img" width="28" height="28" />
          <span className="brand-text">DayPlan<span className="brand-period">.</span></span>
        </button>

        <span className="header-divider" aria-hidden="true" />

        <div className="header-page-identity">
          <span className="header-eyebrow">{currentMeta.eyebrow}</span>
          {suppressTitleHeading ? (
            <p className="header-title header-title-crumb">{currentMeta.title}</p>
          ) : (
            <h1 className="header-title">{currentMeta.title}</h1>
          )}
        </div>
      </div>

      <div className="header-right">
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
        {onNewTask && activePage === 'today' && (
          <button
            type="button"
            className="button button-primary button-sm header-new-task-btn"
            onClick={onNewTask}
          >
            + New Task
          </button>
        )}

        {/* Account Control Menu */}
        <div className="header-menu-wrap" ref={accountWrapRef}>
          <button
            ref={accountTriggerRef}
            type="button"
            className="header-account-btn"
            aria-label={`Account menu for ${username}`}
            aria-haspopup="menu"
            aria-expanded={openMenu === 'account'}
            onClick={() => setOpenMenu((prev) => (prev === 'account' ? null : 'account'))}
          >
            <span className="account-avatar header-account-avatar" aria-hidden="true">
              {avatarSrc ? (
                <img src={avatarSrc} alt="" className="account-avatar-img" />
              ) : (
                userInitial
              )}
            </span>
            <span className="header-account-name">{username}</span>
            <ChevronDownIcon size={12} className="header-account-chevron" aria-hidden="true" />
          </button>

          {openMenu === 'account' && (
            <div
              ref={accountMenuRef}
              className="header-dropdown-menu header-account-dropdown"
              role="menu"
              aria-label="Account menu"
            >
              <div className="dropdown-identity-header">
                <div className="dropdown-identity-row">
                  <span className="account-avatar dropdown-account-avatar" aria-hidden="true">
                    {avatarSrc ? (
                      <img src={avatarSrc} alt="" className="account-avatar-img" />
                    ) : (
                      userInitial
                    )}
                  </span>
                  <div className="dropdown-identity-text">
                    <strong className="dropdown-username">{username}</strong>
                    <span className="dropdown-email" title={userEmail || undefined}>
                      {userEmail || 'No email on account'}
                    </span>
                    <span className="dropdown-role">Standard Account</span>
                  </div>
                </div>
              </div>
              <div className="dropdown-separator" role="separator" />
              {onNavigate && (
                <button
                  type="button"
                  role="menuitem"
                  className="dropdown-menu-item"
                  onClick={() => {
                    closeMenu(false)
                    onNavigate('settings')
                  }}
                >
                  <span>Settings &amp; Profile</span>
                </button>
              )}
              {onOpenOverview && (
                <button
                  type="button"
                  role="menuitem"
                  className="dropdown-menu-item"
                  onClick={() => {
                    closeMenu(false)
                    onOpenOverview()
                  }}
                >
                  <span>Narrative Overview</span>
                </button>
              )}
              {onLogout && (
                <>
                  <div className="dropdown-separator" role="separator" />
                  <button
                    type="button"
                    role="menuitem"
                    className="dropdown-menu-item dropdown-menu-item-danger"
                    onClick={() => {
                      closeMenu(false)
                      onLogout()
                    }}
                  >
                    <LogOutIcon size={14} aria-hidden="true" />
                    <span>Log out</span>
                  </button>
                </>
              )}
            </div>
          )}
        </div>

        {/* Vertical Three-Dot Kebab Menu */}
        <div className="header-menu-wrap" ref={kebabWrapRef}>
          <button
            ref={kebabTriggerRef}
            type="button"
            className="header-kebab-btn"
            aria-label="Workspace settings menu"
            aria-haspopup="menu"
            aria-expanded={openMenu === 'kebab'}
            onClick={() => setOpenMenu((prev) => (prev === 'kebab' ? null : 'kebab'))}
          >
            <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
              <circle cx="12" cy="5" r="2" />
              <circle cx="12" cy="12" r="2" />
              <circle cx="12" cy="19" r="2" />
            </svg>
          </button>

          {openMenu === 'kebab' && (
            <div
              ref={kebabMenuRef}
              className="header-dropdown-menu header-kebab-dropdown"
              role="menu"
              aria-label="Workspace settings menu"
            >
              {onNavigate && (
                <button
                  type="button"
                  role="menuitem"
                  className="dropdown-menu-item"
                  onClick={() => {
                    closeMenu(false)
                    onNavigate('settings')
                  }}
                >
                  <span>Settings</span>
                  <span className="dropdown-item-meta">08</span>
                </button>
              )}

              <div className="dropdown-separator" role="separator" />
              <div className="dropdown-section-label">THEME PREFERENCE</div>
              <div className="dropdown-theme-group" role="group" aria-label="Theme preference">
                {[
                  { id: 'light', label: 'Light', icon: <SunIcon size={12} /> },
                  { id: 'dark', label: 'Dark', icon: <MoonIcon size={12} /> },
                  { id: 'system', label: 'System', icon: null },
                ].map((opt) => {
                  const isChecked = themePreference === opt.id
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      role="menuitemradio"
                      aria-checked={isChecked}
                      className={`dropdown-menu-item ${isChecked ? 'is-active' : ''}`}
                      onClick={() => handleSelectTheme(opt.id)}
                    >
                      <span className="dropdown-item-inline">
                        {opt.icon}
                        <span>{opt.label}</span>
                      </span>
                      <span className="dropdown-check-mark" aria-hidden="true">
                        {isChecked ? '●' : '○'}
                      </span>
                    </button>
                  )
                })}
              </div>

              {onToggleMotion && (
                <>
                  <div className="dropdown-separator" role="separator" />
                  <div className="dropdown-section-label">MOTION PREFERENCE</div>
                  <button
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={motionReduced}
                    className={`dropdown-menu-item ${motionReduced ? 'is-active' : ''}`}
                    onClick={onToggleMotion}
                  >
                    <span>{motionReduced ? 'Reduced motion' : 'Full motion'}</span>
                    <span className="dropdown-item-meta">{motionReduced ? 'REDUCED' : 'ON'}</span>
                  </button>
                </>
              )}
              <span className="sr-only" data-testid="active-theme-state">{theme}</span>
            </div>
          )}
        </div>
      </div>
    </header>
  )
}
