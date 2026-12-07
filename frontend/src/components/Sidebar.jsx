import React, { useEffect, useRef } from 'react'
import { HistoryIcon, CloseIcon } from './Icons'

const DRAWER_FOCUSABLE = [
  'button:not([disabled])',
  'a[href]',
  'input:not([disabled])',
  'select:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ')

export function Sidebar({
  activePage,
  setActivePage,
  currentUser,
  mobileOpen,
  setMobileOpen,
}) {
  const asideRef = useRef(null)
  const closeBtnRef = useRef(null)
  const setMobileOpenRef = useRef(setMobileOpen)

  useEffect(() => {
    setMobileOpenRef.current = setMobileOpen
  }, [setMobileOpen])

  useEffect(() => {
    if (!mobileOpen) return undefined

    const previousFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const asideEl = asideRef.current
    if (closeBtnRef.current) {
      closeBtnRef.current.focus()
    } else if (asideEl) {
      const first = asideEl.querySelector(DRAWER_FOCUSABLE)
      first?.focus()
    }

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        setMobileOpenRef.current?.(false)
        return
      }
      if (event.key === 'Tab' && asideRef.current) {
        const focusables = Array.from(asideRef.current.querySelectorAll(DRAWER_FOCUSABLE))
        if (focusables.length === 0) return
        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        const active = document.activeElement
        if (!asideRef.current.contains(active)) {
          event.preventDefault()
          ;(event.shiftKey ? last : first).focus()
          return
        }
        if (event.shiftKey && active === first) {
          event.preventDefault()
          last.focus()
        } else if (!event.shiftKey && active === last) {
          event.preventDefault()
          first.focus()
        }
      }
    }

    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      if (previousFocused && previousFocused.isConnected && typeof previousFocused.focus === 'function') {
        previousFocused.focus()
      }
    }
  }, [mobileOpen])
  const navItems = [
    {
      id: 'today',
      label: 'Today',
      badge: 'Briefing',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2" /><path d="M12 20v2" />
          <path d="m4.93 4.93 1.41 1.41" /><path d="m17.66 17.66 1.41 1.41" />
          <path d="M2 12h2" /><path d="M20 12h2" />
          <path d="m6.34 17.66-1.41 1.41" /><path d="m19.07 4.93-1.41 1.41" />
        </svg>
      ),
    },
    {
      id: 'calendar',
      label: 'Calendar',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <rect x="3" y="4" width="18" height="18" rx="2" ry="2" />
          <line x1="16" y1="2" x2="16" y2="6" /><line x1="8" y1="2" x2="8" y2="6" /><line x1="3" y1="10" x2="21" y2="10" />
        </svg>
      ),
    },
    {
      id: 'tasks',
      label: 'Tasks',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M9 11l3 3L22 4" />
          <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
        </svg>
      ),
    },
    {
      id: 'history',
      label: 'History',
      icon: <HistoryIcon size={18} />,
    },
    {
      id: 'availability',
      label: 'Time & Availability',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="10" />
          <polyline points="12 6 12 12 16 14" />
        </svg>
      ),
    },
    {
      id: 'readiness',
      label: 'Readiness',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2" />
        </svg>
      ),
    },
    {
      id: 'insights',
      label: 'Insights',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <line x1="18" y1="20" x2="18" y2="10" />
          <line x1="12" y1="20" x2="12" y2="4" />
          <line x1="6" y1="20" x2="6" y2="14" />
        </svg>
      ),
    },
    {
      id: 'feedback',
      label: 'Feedback',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      ),
    },
    {
      id: 'help',
      label: 'Help & Guide',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="10" />
          <path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3" />
          <line x1="12" y1="17" x2="12.01" y2="17" />
        </svg>
      ),
    },
    {
      id: 'settings',
      label: 'Settings',
      icon: (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="3" />
          <path d="M19.4 15a1.7 1.7 0 0 0 .34 1.88l.06.06-1.6 2.77-.08-.02a1.7 1.7 0 0 0-1.75.62l-.05.07h-3.2l-.04-.07a1.7 1.7 0 0 0-1.75-.62l-.08.02-1.6-2.77.06-.06A1.7 1.7 0 0 0 10 15l-.08-.04v-3.2l.08-.04a1.7 1.7 0 0 0-.34-1.88l-.06-.06 1.6-2.77.08.02a1.7 1.7 0 0 0 1.75-.62l.04-.07h3.2l.05.07a1.7 1.7 0 0 0 1.75.62l.08-.02 1.6 2.77-.06.06a1.7 1.7 0 0 0-.34 1.88l.08.04v3.2z" />
        </svg>
      ),
    },
  ]

  const handleNavClick = (pageId) => {
    setActivePage(pageId)
    if (mobileOpen) {
      setMobileOpen(false)
    }
  }

  const userInitial = currentUser?.username ? currentUser.username.charAt(0).toUpperCase() : 'U'

  return (
    <>
      {mobileOpen && (
        <div
          className="sidebar-backdrop"
          onClick={() => setMobileOpen(false)}
          aria-hidden="true"
        />
      )}
      <aside
        id="main-navigation-sidebar"
        ref={asideRef}
        className={`sidebar ${mobileOpen ? 'open' : ''}`}
        role={mobileOpen ? 'dialog' : undefined}
        aria-modal={mobileOpen ? true : undefined}
        aria-label="Main navigation"
      >
        <div className="sidebar-header">
          <button
            type="button"
            className="sidebar-brand"
            onClick={() => handleNavClick('today')}
            aria-label="DayPlan home"
          >
            <span className="brand-mark">D</span>
            <span className="brand-text">DayPlan<span className="brand-period">.</span></span>
          </button>
          {mobileOpen && (
            <button
              ref={closeBtnRef}
              type="button"
              className="sidebar-close-btn"
              onClick={() => setMobileOpen(false)}
              aria-label="Close navigation menu"
            >
              <CloseIcon size={16} />
            </button>
          )}
        </div>

        <nav className="sidebar-nav">
          <span className="sidebar-nav-title">WORKSPACE</span>
          {navItems.map((item) => {
            const isActive = activePage === item.id
            return (
              <button
                key={item.id}
                type="button"
                className={`sidebar-nav-item ${isActive ? 'active' : ''}`}
                onClick={() => handleNavClick(item.id)}
                aria-current={isActive ? 'page' : undefined}
              >
                <span className="nav-item-icon">{item.icon}</span>
                <span className="nav-item-label">{item.label}</span>
                {item.badge && !isActive && <span className="nav-item-badge">{item.badge}</span>}
              </button>
            )
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-account">
            <div className="account-avatar" aria-hidden="true">
              {userInitial}
            </div>
            <div className="account-info">
              <span className="account-name" title={currentUser?.username || 'User'}>
                {currentUser?.username || 'User'}
              </span>
              <span className="account-role">Standard Account</span>
            </div>
          </div>
        </div>
      </aside>
    </>
  )
}
