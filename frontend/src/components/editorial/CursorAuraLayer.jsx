import React, { useEffect, useRef } from 'react'

/**
 * Subtle pointer-transparent vermilion cursor aura.
 * Uses requestAnimationFrame and CSS custom properties to avoid React re-renders.
 */
export function CursorAuraLayer({ motionReduced = false }) {
  const layerRef = useRef(null)

  useEffect(() => {
    const el = layerRef.current
    if (!el || motionReduced || typeof window === 'undefined') return undefined

    const coarseQuery = window.matchMedia?.('(hover: none), (pointer: coarse)')
    const reduceQuery = window.matchMedia?.('(prefers-reduced-motion: reduce)')
    if (coarseQuery?.matches || reduceQuery?.matches) {
      el.style.setProperty('--aura-active', '0')
      return undefined
    }

    let rafId = null
    let latestX = 0
    let latestY = 0
    let visible = false

    const flush = () => {
      rafId = null
      el.style.setProperty('--aura-x', `${latestX}px`)
      el.style.setProperty('--aura-y', `${latestY}px`)
      if (visible) {
        el.style.setProperty('--aura-active', '1')
      }
    }

    const handlePointerMove = (event) => {
      if (event.pointerType === 'touch' || event.pointerType === 'pen') {
        el.style.setProperty('--aura-active', '0')
        return
      }
      latestX = event.clientX
      latestY = event.clientY
      visible = true
      if (rafId === null) {
        rafId = window.requestAnimationFrame(flush)
      }
    }

    const handlePointerLeave = () => {
      visible = false
      el.style.setProperty('--aura-active', '0')
    }

    window.addEventListener('pointermove', handlePointerMove, { passive: true })
    document.addEventListener('mouseleave', handlePointerLeave)
    window.addEventListener('blur', handlePointerLeave)

    return () => {
      if (rafId !== null) window.cancelAnimationFrame(rafId)
      window.removeEventListener('pointermove', handlePointerMove)
      document.removeEventListener('mouseleave', handlePointerLeave)
      window.removeEventListener('blur', handlePointerLeave)
    }
  }, [motionReduced])

  if (motionReduced) {
    return null
  }

  return <div ref={layerRef} className="cursor-aura-layer" aria-hidden="true" />
}
