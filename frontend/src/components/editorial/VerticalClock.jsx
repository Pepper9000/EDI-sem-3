import React, { useEffect, useState } from 'react'

function formatClockParts(now) {
  const hours = String(now.getHours()).padStart(2, '0')
  const minutes = String(now.getMinutes()).padStart(2, '0')
  return { hours, minutes }
}

export function VerticalClock({ className = '', label = 'Current local time' }) {
  const [clock, setClock] = useState(() => formatClockParts(new Date()))

  useEffect(() => {
    const update = () => setClock(formatClockParts(new Date()))
    update()
    const timerId = window.setInterval(update, 15000)
    return () => window.clearInterval(timerId)
  }, [])

  return (
    <div
      className={`poster-clock-vertical tabular-nums select-none ${className}`.trim()}
      aria-label={label}
    >
      {clock.hours}
      <span className="colon-blink">:</span>
      {clock.minutes}
    </div>
  )
}
