import { useEffect, useRef, useState } from 'react'

/**
 * Lightweight IntersectionObserver hook for progressive narrative chapter reveals.
 * Falls back immediately to visible when IntersectionObserver is unavailable
 * (e.g. headless SSR / legacy browsers / jsdom without polyfill).
 */
export function useRevealOnScroll(threshold = 0.12) {
  const ref = useRef(null)
  const [revealed, setRevealed] = useState(() => (
    typeof window === 'undefined' || typeof window.IntersectionObserver !== 'function'
  ))

  useEffect(() => {
    const el = ref.current
    if (!el || revealed || typeof window.IntersectionObserver !== 'function') {
      setRevealed(true)
      return undefined
    }

    const observer = new window.IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) {
          setRevealed(true)
          observer.disconnect()
        }
      },
      { threshold, rootMargin: '0px 0px -40px 0px' },
    )

    observer.observe(el)
    return () => observer.disconnect()
  }, [revealed, threshold])

  return [ref, revealed]
}
