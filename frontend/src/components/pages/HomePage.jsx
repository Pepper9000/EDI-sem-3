import React, { useState } from 'react'
import dayplanLogo from '../../assets/dayplan-logo.png'
import { HomepageArtworkSVG } from '../editorial/ArtworkOrnaments'
import { CursorAuraLayer } from '../editorial/CursorAuraLayer'
import { VerticalClock } from '../editorial/VerticalClock'
import { useRevealOnScroll } from '../editorial/useRevealOnScroll'
import { SunIcon, MoonIcon } from '../Icons'

const ENERGY_PROFILES = {
  2: {
    scoreText: '38 / 100 · RECOVERY MODE',
    path: 'M 0 170 C 80 165, 130 140, 180 110 C 230 95, 270 135, 320 148 C 370 155, 410 118, 470 122 C 530 128, 560 155, 600 175',
    dots: [110, 148, 122],
  },
  4: {
    scoreText: '75 / 100 · HIGH CAPACITY',
    path: 'M 0 160 C 80 155, 130 120, 180 48 C 230 20, 270 95, 320 115 C 370 130, 410 55, 470 62 C 530 70, 560 135, 600 165',
    dots: [48, 115, 62],
  },
  5: {
    scoreText: '94 / 100 · PEAK FOCUS',
    path: 'M 0 150 C 80 135, 130 90, 180 28 C 230 10, 270 72, 320 92 C 370 108, 410 35, 470 40 C 530 48, 560 115, 600 150',
    dots: [28, 92, 40],
  },
}

const DEMO_TASKS = [
  {
    id: 1,
    title: 'Synthesize Q4 Architecture Spec',
    load: 'LOAD 5/5',
    highlight: true,
    alignedTime: '09:00 — 10:30',
    reflowedTime: '15:00 — 16:30',
  },
  {
    id: 2,
    title: 'Review Design Critique Notes',
    load: 'LOAD 3/5',
    highlight: false,
    alignedTime: '11:00 — 11:45',
    reflowedTime: '10:00 — 10:45',
  },
  {
    id: 3,
    title: 'Inbox Triage & Weekly Sync',
    load: 'LOAD 2/5',
    highlight: false,
    alignedTime: '14:30 — 15:15',
    reflowedTime: '11:30 — 12:15',
  },
]

export function HomePage({
  theme = 'light',
  onToggleTheme,
  motionReduced = false,
  onToggleMotion,
  isAuthenticated: _isAuthenticated = false,
  onEnterWorkspace,
}) {
  const [simEnergy, setSimEnergy] = useState(4)
  const [reflowed, setReflowed] = useState(false)
  const [hoverX, setHoverX] = useState(null)

  const [ch2Ref, ch2Revealed] = useRevealOnScroll(0.1)
  const [ch3Ref, ch3Revealed] = useRevealOnScroll(0.1)
  const [ch4Ref, ch4Revealed] = useRevealOnScroll(0.1)

  const activeProfile = ENERGY_PROFILES[simEnergy] || ENERGY_PROFILES[4]

  const handleGraphMouseMove = (event) => {
    const rect = event.currentTarget.getBoundingClientRect()
    if (!rect.width) return
    const x = Math.max(0, Math.min(600, ((event.clientX - rect.left) / rect.width) * 600))
    setHoverX(x)
  }

  return (
    <div id="page-root" className="editorial-home-root poster-grid-bg">
      <CursorAuraLayer motionReduced={motionReduced} />

      {/* Persistent Editorial Header */}
      <header className="editorial-top-header">
        <div className="editorial-header-inner">
          <a href="#chapter-01" className="editorial-brand-cluster" aria-label="DayPlan top">
            <img src={dayplanLogo} alt="" className="brand-logo-img" width="28" height="28" />
            <span className="editorial-brand-name">DayPlan</span>
            <span className="editorial-brand-sub">· EDI REFLOW</span>
          </a>

          <nav className="editorial-chapter-nav" aria-label="Editorial chapters">
            <a href="#chapter-01">01 TIME</a>
            <a href="#chapter-02">02 ENERGY</a>
            <a href="#chapter-03">03 REFLOW</a>
            <a href="#chapter-04">04 CONTROL</a>
          </nav>

          <div className="editorial-header-actions">
            {onToggleMotion && (
              <button
                type="button"
                className="editorial-ctrl-btn editorial-motion-btn"
                aria-pressed={motionReduced}
                onClick={onToggleMotion}
              >
                {motionReduced ? 'Motion: Reduced' : 'Motion: On'}
              </button>
            )}
            {onToggleTheme && (
              <button
                type="button"
                className="editorial-icon-btn"
                onClick={onToggleTheme}
                aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
                title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              >
                {theme === 'dark' ? <SunIcon size={16} /> : <MoonIcon size={16} />}
              </button>
            )}
            <button
              type="button"
              className="button button-primary button-editorial-cta"
              onClick={onEnterWorkspace}
            >
              Enter Workspace
            </button>
          </div>
        </div>
      </header>

      {/* Continuous Full-Page Poster SVG Artwork */}
      <HomepageArtworkSVG />

      <main className="editorial-home-main">
        {/* CHAPTER 01 — TIME */}
        <section id="chapter-01" className="editorial-chapter editorial-chapter-hero">
          <div className="editorial-chapter-inner editorial-hero-grid">
            <div className="editorial-hero-left">
              <div className="editorial-wordmark-wrap">
                <h1 className="poster-wordmark">
                  <span className="wordmark-indent">DAY</span>{' '}
                  <span>PLAN</span>
                </h1>
              </div>

              <div className="editorial-manifesto-copy">
                <p>
                  Map your hours to your biological curve. When plans shift, your 7-day schedule reflows around peak focus automatically.
                </p>
              </div>
            </div>

            <div className="editorial-hero-right">
              <span className="editorial-eyebrow-accent">CHAPTER 01 / 04 · TIME</span>
              <VerticalClock />
              <a href="#chapter-02" className="editorial-scroll-link">
                <span>Scroll Narrative</span>
                <span aria-hidden="true">↓</span>
              </a>
            </div>
          </div>
        </section>

        {/* CHAPTER 02 — ENERGY */}
        <section
          id="chapter-02"
          ref={ch2Ref}
          className={`editorial-chapter editorial-reveal ${ch2Revealed ? 'is-revealed' : ''}`}
        >
          <div className="editorial-chapter-inner editorial-two-col-asymmetric">
            <div className="editorial-col-5">
              <span className="editorial-eyebrow-accent">CHAPTER 02 / 04 · ENERGY</span>
              <h2 className="editorial-headline-lg">
                Readiness rises, dips, and recovers across twenty-four hours.
              </h2>
              <p className="editorial-mono-copy">
                Manual energy, sleep, and circadian rhythm in one curve.
              </p>

              <div className="editorial-sim-block">
                <span className="editorial-eyebrow-muted">SIMULATE CURRENT READINESS</span>
                <div className="editorial-sim-controls">
                  {[
                    [2, '2/5 Low'],
                    [4, '4/5 High'],
                    [5, '5/5 Peak'],
                  ].map(([val, label]) => {
                    const isSelected = simEnergy === val
                    return (
                      <button
                        key={val}
                        type="button"
                        aria-pressed={isSelected}
                        className={`editorial-sim-btn ${isSelected ? 'selected' : ''}`}
                        onClick={() => setSimEnergy(val)}
                      >
                        {label}
                      </button>
                    )
                  })}
                </div>
              </div>
            </div>

            <div className="editorial-col-7 editorial-poster-panel">
              <div className="editorial-panel-bar">
                <span className="editorial-eyebrow-muted">CIRCADIAN READINESS PROFILE</span>
                <span className="editorial-mono-success tabular-nums">{activeProfile.scoreText}</span>
              </div>

              <svg
                viewBox="0 0 600 200"
                className="editorial-energy-svg"
                aria-label="24-hour circadian energy curve"
                onMouseMove={handleGraphMouseMove}
                onMouseLeave={() => setHoverX(null)}
              >
                <line x1="0" y1="50" x2="600" y2="50" stroke="currentColor" strokeOpacity="0.12" strokeDasharray="4 4" />
                <line x1="0" y1="100" x2="600" y2="100" stroke="currentColor" strokeOpacity="0.12" strokeDasharray="4 4" />
                <line x1="0" y1="150" x2="600" y2="150" stroke="currentColor" strokeOpacity="0.12" strokeDasharray="4 4" />
                <line
                  x1={hoverX ?? 180}
                  y1="10"
                  x2={hoverX ?? 180}
                  y2="185"
                  stroke="var(--accent)"
                  strokeOpacity={hoverX !== null ? 0.55 : 0}
                  strokeWidth="1.5"
                  strokeDasharray="3 3"
                />
                <path
                  d={activeProfile.path}
                  fill="none"
                  stroke="var(--accent)"
                  strokeWidth="5"
                  strokeLinecap="round"
                  className="editorial-energy-curve-path"
                />
                <circle
                  cx="180"
                  cy={activeProfile.dots[0]}
                  r="7"
                  fill="none"
                  stroke="var(--teal)"
                  strokeWidth="2"
                  className="graph-dot-pulse"
                />
                <circle cx="180" cy={activeProfile.dots[0]} r="6" fill="var(--teal)" className="graph-dot" />
                <circle cx="320" cy={activeProfile.dots[1]} r="6" fill="var(--accent)" className="graph-dot" />
                <circle cx="470" cy={activeProfile.dots[2]} r="6" fill="var(--teal)" className="graph-dot" />
              </svg>

              <div className="editorial-curve-axis tabular-nums">
                <span>06:00 WAKE</span>
                <span className="axis-peak">09:00 PEAK I</span>
                <span>13:00 DIP</span>
                <span className="axis-peak axis-right">15:00 PEAK II</span>
              </div>
            </div>
          </div>
        </section>

        {/* CHAPTER 03 — REFLOW */}
        <section
          id="chapter-03"
          ref={ch3Ref}
          className={`editorial-chapter editorial-reveal ${ch3Revealed ? 'is-revealed' : ''}`}
        >
          <div className="editorial-chapter-inner editorial-two-col-reflow">
            <div className="editorial-col-4">
              <span className="editorial-eyebrow-accent">CHAPTER 03 / 04 · REFLOW</span>
              <h2 className="editorial-headline-lg">
                When plans shift, tasks reflow without friction.
              </h2>
              <p className="editorial-mono-copy">
                High-load work moves to your next peak window when time shifts.
              </p>
              <button
                type="button"
                className="button button-outline-accent"
                onClick={() => setReflowed((prev) => !prev)}
                aria-pressed={reflowed}
              >
                <span aria-hidden="true">⚡</span>
                <span>{reflowed ? 'Reset Peak Alignment' : 'Simulate Schedule Reflow'}</span>
              </button>
            </div>

            <div className="editorial-col-8 editorial-poster-panel">
              <div className="editorial-panel-bar">
                <span className="editorial-eyebrow-muted">7-DAY CHRONO-TIMELINE</span>
                <span className="editorial-mono-success">
                  {reflowed ? 'REFLOWED AROUND 09:00 MEETING' : 'ALIGNED TO PEAK WINDOWS'}
                </span>
              </div>

              <div className="editorial-reflow-tracks">
                {DEMO_TASKS.map((item) => (
                  <div key={item.id} className="editorial-reflow-row">
                    <div className="reflow-row-time tabular-nums">
                      {reflowed ? item.reflowedTime : item.alignedTime}
                    </div>
                    <div className="reflow-row-title">{item.title}</div>
                    <div className="reflow-row-badge-wrap">
                      <span className={`editorial-load-pill ${item.highlight ? 'is-high' : ''}`}>
                        {item.load}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>

        {/* CHAPTER 04 — CONTROL */}
        <section
          id="chapter-04"
          ref={ch4Ref}
          className={`editorial-chapter editorial-reveal ${ch4Revealed ? 'is-revealed' : ''}`}
        >
          <div className="editorial-chapter-inner editorial-two-col-control">
            <div className="editorial-col-8">
              <span className="editorial-eyebrow-accent">CHAPTER 04 / 04 · CONTROL</span>
              <h2 className="editorial-display-lg">
                Calibrated intelligence. Always under your hand.
              </h2>
              <p className="editorial-mono-copy">
                Lock fixed blocks, drag across seven days, inspect every choice.
              </p>
            </div>

            <div className="editorial-col-4 editorial-control-cta">
              <div className="editorial-days-stat tabular-nums">07 DAYS</div>
              <button
                type="button"
                className="button button-primary button-lg-editorial"
                onClick={onEnterWorkspace}
              >
                <span>Open Today&apos;s Briefing</span>
                <span aria-hidden="true">→</span>
              </button>
            </div>
          </div>
        </section>
      </main>

      <footer className="editorial-home-footer">
        <div className="editorial-footer-inner">
          <span>DAYPLAN · EDI REFLOW 7-DAY CHRONO-PLANNER</span>
          <span>LEVEL A · POSTER NARRATIVE EDITION</span>
        </div>
      </footer>
    </div>
  )
}
