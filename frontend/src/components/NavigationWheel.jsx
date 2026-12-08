import React, { useCallback, useEffect, useRef, useState } from 'react'
import { ChevronDownIcon, ChevronUpIcon, CloseIcon } from './Icons'
import { WHEEL_DESTINATIONS, resolveWheelIndex } from '../utils/navigation'

const ITEM_COUNT = WHEEL_DESTINATIONS.length
const STEP_DEG = 15
const WHEEL_CX = 28
const WHEEL_CY = 180
const MARKER_RADIUS = 126
const WHEEL_STEP_COOLDOWN_MS = 220
const WHEEL_DELTA_THRESHOLD = 24
const HOVER_REVEAL_ZONE_PX = 26
const SWIPE_THRESHOLD_PX = 28

const TICKS = Array.from({ length: 72 }, (_, idx) => {
  const angleDeg = idx * 5
  const angleRad = (angleDeg * Math.PI) / 180
  const isMajor = idx % 3 === 0
  const rOuter = 148
  const rInner = isMajor ? 136 : 142
  return {
    idx,
    isMajor,
    x1: WHEEL_CX + rInner * Math.cos(angleRad),
    y1: WHEEL_CY + rInner * Math.sin(angleRad),
    x2: WHEEL_CX + rOuter * Math.cos(angleRad),
    y2: WHEEL_CY + rOuter * Math.sin(angleRad),
  }
})

export function NavigationWheel({
  activePage,
  onSelectPage,
  motionReduced = false,
}) {
  const [isOpen, setIsOpen] = useState(false)
  const [openSource, setOpenSource] = useState('trigger') // 'trigger' | 'hover'
  const [selectedIndex, setSelectedIndex] = useState(() => resolveWheelIndex(activePage))
  const rotationDeg = -selectedIndex * STEP_DEG

  const panelRef = useRef(null)
  const triggerRef = useRef(null)
  const selectedBtnRef = useRef(null)
  const hoverOpenTimerRef = useRef(null)
  const hoverCloseTimerRef = useRef(null)
  const lastWheelStepAtRef = useRef(0)
  const wheelAccumRef = useRef(0)
  const touchStartYRef = useRef(null)
  const touchHandledRef = useRef(false)
  const wasOpenedByTriggerRef = useRef(false)

  const activeIndex = resolveWheelIndex(activePage)
  const currentActiveItem = WHEEL_DESTINATIONS[activeIndex] || WHEEL_DESTINATIONS[0]
  const selectedItem = WHEEL_DESTINATIONS[selectedIndex] || WHEEL_DESTINATIONS[0]

  const clearHoverOpenTimer = useCallback(() => {
    if (hoverOpenTimerRef.current) {
      window.clearTimeout(hoverOpenTimerRef.current)
      hoverOpenTimerRef.current = null
    }
  }, [])

  const clearHoverCloseTimer = useCallback(() => {
    if (hoverCloseTimerRef.current) {
      window.clearTimeout(hoverCloseTimerRef.current)
      hoverCloseTimerRef.current = null
    }
  }, [])

  const syncToPage = useCallback((pageId) => {
    const targetIdx = resolveWheelIndex(pageId)
    setSelectedIndex(targetIdx)
  }, [])

  const openWheel = useCallback((source = 'trigger') => {
    clearHoverOpenTimer()
    clearHoverCloseTimer()
    syncToPage(activePage)
    setOpenSource(source)
    wasOpenedByTriggerRef.current = source === 'trigger'
    wheelAccumRef.current = 0
    setIsOpen(true)
  }, [activePage, clearHoverCloseTimer, clearHoverOpenTimer, syncToPage])

  const closeWheel = useCallback((restoreFocus = false) => {
    clearHoverOpenTimer()
    clearHoverCloseTimer()
    wheelAccumRef.current = 0
    setIsOpen(false)
    if (restoreFocus || (panelRef.current && panelRef.current.contains(document.activeElement))) {
      triggerRef.current?.focus()
    }
  }, [clearHoverCloseTimer, clearHoverOpenTimer])

  const stepBy = useCallback((direction) => {
    if (!direction) return
    const step = direction > 0 ? 1 : -1
    setSelectedIndex((prev) => (prev + step + ITEM_COUNT) % ITEM_COUNT)
  }, [])

  const selectDestinationIndex = useCallback((targetIdx) => {
    const normalized = ((targetIdx % ITEM_COUNT) + ITEM_COUNT) % ITEM_COUNT
    setSelectedIndex(normalized)
  }, [])

  const confirmNavigation = useCallback((pageId = selectedItem.id) => {
    onSelectPage(pageId)
    closeWheel(wasOpenedByTriggerRef.current)
  }, [closeWheel, onSelectPage, selectedItem.id])

  // Focus prominent label synchronously when opened via trigger click/keyboard
  useEffect(() => {
    if (isOpen && openSource === 'trigger') {
      selectedBtnRef.current?.focus()
    }
  }, [isOpen, openSource])

  // Desktop cursor proximity reveal along leftmost 20-30px edge (with brief dwell so direct clicks on trigger are never intercepted)
  useEffect(() => {
    const handleMouseMove = (event) => {
      if (event.pointerType === 'touch') return
      if (typeof window.matchMedia === 'function' && !window.matchMedia('(pointer: fine)').matches) {
        return
      }
      if (!isOpen && event.clientX <= HOVER_REVEAL_ZONE_PX && event.clientY >= 68) {
        if (!hoverOpenTimerRef.current) {
          hoverOpenTimerRef.current = window.setTimeout(() => {
            hoverOpenTimerRef.current = null
            openWheel('hover')
          }, 160)
        }
      } else if (hoverOpenTimerRef.current && event.clientX > HOVER_REVEAL_ZONE_PX + 12) {
        clearHoverOpenTimer()
      }
    }

    window.addEventListener('mousemove', handleMouseMove, { passive: true })
    return () => {
      window.removeEventListener('mousemove', handleMouseMove)
      clearHoverOpenTimer()
    }
  }, [clearHoverOpenTimer, isOpen, openWheel])

  // Controlled non-passive wheel listener only while the wheel is open
  useEffect(() => {
    if (!isOpen) return undefined
    const panelEl = panelRef.current
    if (!panelEl) return undefined

    const handleWheel = (event) => {
      event.preventDefault()
      event.stopPropagation()

      const now = performance.now()
      if (now - lastWheelStepAtRef.current < WHEEL_STEP_COOLDOWN_MS) {
        wheelAccumRef.current = 0
        return
      }

      const rawDelta = Math.abs(event.deltaY) >= Math.abs(event.deltaX) ? event.deltaY : event.deltaX
      if (!rawDelta) return

      wheelAccumRef.current += rawDelta
      if (Math.abs(wheelAccumRef.current) >= WHEEL_DELTA_THRESHOLD) {
        const dir = wheelAccumRef.current > 0 ? 1 : -1
        wheelAccumRef.current = 0
        lastWheelStepAtRef.current = now
        stepBy(dir)
      }
    }

    panelEl.addEventListener('wheel', handleWheel, { passive: false })
    return () => {
      panelEl.removeEventListener('wheel', handleWheel)
    }
  }, [isOpen, stepBy])

  // Keyboard navigation + Escape dismissal + outside pointer click dismissal
  useEffect(() => {
    if (!isOpen) return undefined

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        event.preventDefault()
        closeWheel(true)
        return
      }

      const insideWheel = panelRef.current?.contains(document.activeElement)
      const onTrigger = triggerRef.current === document.activeElement
      if (!insideWheel && !onTrigger && openSource !== 'trigger') return

      if (event.key === 'ArrowDown' || event.key === 'ArrowRight') {
        event.preventDefault()
        stepBy(1)
      } else if (event.key === 'ArrowUp' || event.key === 'ArrowLeft') {
        event.preventDefault()
        stepBy(-1)
      } else if (event.key === 'Home') {
        event.preventDefault()
        selectDestinationIndex(0)
      } else if (event.key === 'End') {
        event.preventDefault()
        selectDestinationIndex(ITEM_COUNT - 1)
      } else if (event.key === 'Enter') {
        const targetEl = event.target
        if (targetEl instanceof HTMLButtonElement && targetEl !== selectedBtnRef.current && targetEl !== triggerRef.current) {
          return
        }
        event.preventDefault()
        confirmNavigation()
      }
    }

    const handlePointerDownOutside = (event) => {
      const target = event.target
      if (
        panelRef.current?.contains(target)
        || triggerRef.current?.contains(target)
      ) {
        return
      }
      closeWheel(false)
    }

    document.addEventListener('keydown', handleKeyDown)
    document.addEventListener('pointerdown', handlePointerDownOutside)
    return () => {
      document.removeEventListener('keydown', handleKeyDown)
      document.removeEventListener('pointerdown', handlePointerDownOutside)
    }
  }, [closeWheel, confirmNavigation, isOpen, openSource, selectDestinationIndex, stepBy])

  useEffect(() => () => {
    clearHoverOpenTimer()
    clearHoverCloseTimer()
  }, [clearHoverCloseTimer, clearHoverOpenTimer])

  const handlePanelMouseLeave = () => {
    if (openSource !== 'hover') return
    clearHoverCloseTimer()
    hoverCloseTimerRef.current = window.setTimeout(() => {
      closeWheel(false)
    }, 120)
  }

  const handlePanelMouseEnter = () => {
    clearHoverCloseTimer()
  }

  const handleTouchStart = (event) => {
    if (!event.touches || event.touches.length === 0) return
    touchStartYRef.current = event.touches[0].clientY
    touchHandledRef.current = false
  }

  const handleTouchMove = (event) => {
    if (touchStartYRef.current === null || touchHandledRef.current) return
    if (!event.touches || event.touches.length === 0) return
    const dy = event.touches[0].clientY - touchStartYRef.current
    if (Math.abs(dy) >= SWIPE_THRESHOLD_PX) {
      touchHandledRef.current = true
      stepBy(dy < 0 ? 1 : -1)
    }
  }

  const handleTouchEnd = () => {
    touchStartYRef.current = null
    touchHandledRef.current = false
  }

  return (
    <>
      {/* Small left-edge visible trigger for touch, keyboard, and quick access */}
      <button
        ref={triggerRef}
        type="button"
        className={`nav-wheel-trigger ${isOpen ? 'is-hidden' : ''}`}
        aria-label={`Open navigation wheel (current: ${currentActiveItem.code} ${currentActiveItem.label})`}
        aria-expanded={isOpen}
        aria-controls="navigation-wheel-panel"
        onPointerDown={clearHoverOpenTimer}
        onClick={() => openWheel('trigger')}
      >
        <span className="wheel-trigger-dot" aria-hidden="true" />
        <span className="wheel-trigger-code tabular-nums">{currentActiveItem.code}</span>
        <span className="wheel-trigger-ticks" aria-hidden="true" />
      </button>

      {isOpen && (
        <div
          className="nav-wheel-backdrop"
          aria-hidden="true"
          onClick={() => closeWheel(false)}
        />
      )}

      <nav
        id="navigation-wheel-panel"
        ref={panelRef}
        className={`nav-wheel-panel ${isOpen ? 'open' : ''} ${motionReduced ? 'no-motion' : ''}`}
        aria-label="Primary workspace wheel"
        aria-hidden={!isOpen}
        onMouseEnter={handlePanelMouseEnter}
        onMouseLeave={handlePanelMouseLeave}
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
      >
        <div className="nav-wheel-dial-stage">
          {/* Mechanical Precision Dial SVG */}
          <svg
            viewBox="0 0 220 360"
            className="nav-wheel-svg"
            aria-hidden="true"
          >
            <g
              className="wheel-rotor-group"
              style={{
                transformOrigin: `${WHEEL_CX}px ${WHEEL_CY}px`,
                transform: `rotate(${rotationDeg}deg)`,
              }}
            >
              {/* Concentric calibration rings */}
              <circle cx={WHEEL_CX} cy={WHEEL_CY} r="152" className="wheel-ring-outer" />
              <circle cx={WHEEL_CX} cy={WHEEL_CY} r="134" className="wheel-ring-fine" />
              <circle cx={WHEEL_CX} cy={WHEEL_CY} r={MARKER_RADIUS} className="wheel-ring-orbit" />
              <circle cx={WHEEL_CX} cy={WHEEL_CY} r="68" className="wheel-ring-inner" />
              <circle cx={WHEEL_CX} cy={WHEEL_CY} r="28" className="wheel-ring-hub" />

              {/* Fine radial instrument tick marks */}
              {TICKS.map((tick) => (
                <line
                  key={tick.idx}
                  x1={tick.x1}
                  y1={tick.y1}
                  x2={tick.x2}
                  y2={tick.y2}
                  className={tick.isMajor ? 'wheel-tick-major' : 'wheel-tick-minor'}
                />
              ))}

              {/* Radial guide spokes aligned to destination slots */}
              {WHEEL_DESTINATIONS.map((item, idx) => {
                const rad = (idx * STEP_DEG * Math.PI) / 180
                const x1 = WHEEL_CX + 32 * Math.cos(rad)
                const y1 = WHEEL_CY + 32 * Math.sin(rad)
                const x2 = WHEEL_CX + 132 * Math.cos(rad)
                const y2 = WHEEL_CY + 132 * Math.sin(rad)
                return (
                  <line
                    key={item.id}
                    x1={x1}
                    y1={y1}
                    x2={x2}
                    y2={y2}
                    className="wheel-radial-spoke"
                  />
                )
              })}
            </g>

            {/* Center pivot jewel */}
            <circle cx={WHEEL_CX} cy={WHEEL_CY} r="6" className="wheel-center-jewel" />
            <circle cx={WHEEL_CX} cy={WHEEL_CY} r="14" className="wheel-center-ring" />

            {/* Fixed Vermilion Selection Indicator at 3 o'clock */}
            <line
              x1={WHEEL_CX + MARKER_RADIUS + 16}
              y1={WHEEL_CY}
              x2="214"
              y2={WHEEL_CY}
              className="wheel-vermilion-pointer"
            />
            <polygon
              points={`${WHEEL_CX + MARKER_RADIUS + 14},${WHEEL_CY} ${WHEEL_CX + MARKER_RADIUS + 22},${WHEEL_CY - 4} ${WHEEL_CX + MARKER_RADIUS + 22},${WHEEL_CY + 4}`}
              className="wheel-vermilion-tip"
            />
          </svg>

          {/* Rotating Numbered Markers (01–07) without multi-label clutter */}
          <div
            className="wheel-markers-rotor"
            style={{
              transformOrigin: `${WHEEL_CX}px ${WHEEL_CY}px`,
              transform: `rotate(${rotationDeg}deg)`,
            }}
          >
            {WHEEL_DESTINATIONS.map((item, idx) => {
              const rad = (idx * STEP_DEG * Math.PI) / 180
              const left = WHEEL_CX + MARKER_RADIUS * Math.cos(rad)
              const top = WHEEL_CY + MARKER_RADIUS * Math.sin(rad)
              const isSelected = idx === selectedIndex
              const isCurrentRoute = item.id === currentActiveItem.id
              return (
                <button
                  key={item.id}
                  type="button"
                  tabIndex={isOpen ? 0 : -1}
                  className={`wheel-marker-btn ${isSelected ? 'is-selected' : ''} ${isCurrentRoute ? 'is-current-page' : ''}`}
                  style={{
                    left: `${left}px`,
                    top: `${top}px`,
                    transform: `translate(-50%, -50%) rotate(${-rotationDeg}deg)`,
                  }}
                  aria-label={`Select ${item.code} ${item.label}`}
                  aria-pressed={isSelected}
                  onClick={() => {
                    if (isSelected) {
                      confirmNavigation(item.id)
                    } else {
                      selectDestinationIndex(idx)
                    }
                  }}
                >
                  <span className="tabular-nums">{item.code}</span>
                </button>
              )
            })}
          </div>
        </div>

        {/* Fixed Stationary Readout: One Prominent Selected Destination */}
        <div className="nav-wheel-readout">
          <button
            type="button"
            tabIndex={isOpen ? 0 : -1}
            className="wheel-close-btn"
            aria-label="Close navigation wheel"
            onClick={() => closeWheel(true)}
          >
            <CloseIcon size={14} />
          </button>

          <button
            type="button"
            tabIndex={isOpen ? 0 : -1}
            className="wheel-step-btn"
            aria-label="Previous destination"
            onClick={() => stepBy(-1)}
          >
            <ChevronUpIcon size={14} />
          </button>

          <button
            ref={selectedBtnRef}
            type="button"
            tabIndex={isOpen ? 0 : -1}
            className="wheel-selected-cta"
            onClick={() => confirmNavigation(selectedItem.id)}
            aria-label={`Open ${selectedItem.code} ${selectedItem.label}`}
          >
            <span className="wheel-selected-meta tabular-nums">
              <span className="wheel-selected-code">{selectedItem.code} /</span>
              {selectedItem.id === currentActiveItem.id && (
                <span className="wheel-current-pill">ACTIVE</span>
              )}
            </span>
            <strong className="wheel-selected-label">{selectedItem.label.toUpperCase()}</strong>
            <span className="wheel-selected-enter">OPEN →</span>
          </button>

          <button
            type="button"
            tabIndex={isOpen ? 0 : -1}
            className="wheel-step-btn"
            aria-label="Next destination"
            onClick={() => stepBy(1)}
          >
            <ChevronDownIcon size={14} />
          </button>
        </div>
      </nav>
    </>
  )
}
