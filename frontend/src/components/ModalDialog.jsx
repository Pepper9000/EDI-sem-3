import React, { useEffect, useRef } from 'react'

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled]):not([type="hidden"])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ')

function getFocusableElements(container) {
  if (!container) return []
  return Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(
    (el) => !el.hasAttribute('disabled') && el.getAttribute('aria-hidden') !== 'true',
  )
}

export function ModalDialog({
  isOpen,
  onClose,
  labelledBy,
  canClose = true,
  children,
}) {
  const cardRef = useRef(null)
  const onCloseRef = useRef(onClose)
  const canCloseRef = useRef(canClose)

  useEffect(() => {
    onCloseRef.current = onClose
    canCloseRef.current = canClose
  }, [onClose, canClose])

  useEffect(() => {
    if (!isOpen) return undefined

    const previousFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null
    const cardEl = cardRef.current
    if (cardEl) {
      const focusables = getFocusableElements(cardEl)
      const target = focusables[0] || cardEl
      target.focus()
    }

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        if (canCloseRef.current) {
          event.preventDefault()
          onCloseRef.current?.()
        }
        return
      }

      if (event.key === 'Tab' && cardRef.current) {
        const focusables = getFocusableElements(cardRef.current)
        if (focusables.length === 0) {
          event.preventDefault()
          cardRef.current.focus()
          return
        }

        const first = focusables[0]
        const last = focusables[focusables.length - 1]
        const active = document.activeElement

        if (!cardRef.current.contains(active)) {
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
  }, [isOpen])

  if (!isOpen) return null

  return (
    <div
      className="modal-overlay"
      role="dialog"
      aria-modal="true"
      aria-labelledby={labelledBy}
      onClick={(event) => {
        if (event.target === event.currentTarget && canCloseRef.current) {
          onCloseRef.current?.()
        }
      }}
    >
      <div className="modal-card" ref={cardRef} tabIndex={-1}>
        {children}
      </div>
    </div>
  )
}
