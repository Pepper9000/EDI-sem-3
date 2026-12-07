import React, { useState } from 'react'
import { RocketIcon, ClipboardIcon, ClockIcon, LockIcon, ZapIcon, CalendarIcon, ChartIcon, ShieldIcon } from '../Icons'

export function HelpPage() {
  const [openSection, setOpenSection] = useState('getting-started')

  const sections = [
    {
      id: 'getting-started',
      title: '1. Getting Started with DayPlan',
      icon: <RocketIcon size={20} />,
      content: (
        <div>
          <p>
            DayPlan is a circadian-aware productivity planner designed to match the difficulty of your work with your peak daily alertness.
          </p>
          <h4>Core 3-Step Routine:</h4>
          <ol>
            <li><strong>Set Working Availability:</strong> Configure when you want to work (single dates or recurring weekly schedules) in <em>Time & Availability</em>.</li>
            <li><strong>Queue Your Tasks:</strong> Add tasks with estimated duration, difficulty (1-5), and importance (1-5) in <em>Tasks</em>.</li>
            <li><strong>Check In Daily:</strong> Log your sleep and morning energy in <em>Readiness</em> so DayPlan can adapt your 7-day schedule to your cognitive capacity.</li>
          </ol>
        </div>
      ),
    },
    {
      id: 'tasks',
      title: '2. Managing Tasks & Queue',
      icon: <ClipboardIcon size={20} />,
      content: (
        <div>
          <p>
            Tasks in DayPlan are stored with rich metadata that informs the scheduling engine:
          </p>
          <ul>
            <li><strong>Duration:</strong> Estimated time in minutes. The scheduler will split long tasks across sessions if needed to fit into available windows without violating deadlines.</li>
            <li><strong>Difficulty (1–5):</strong> High-difficulty tasks (cognitive load 4-5) are placed into morning and mid-afternoon circadian peaks. Low-difficulty tasks (1-2) are assigned to post-lunch or wind-down slots.</li>
            <li><strong>Importance (1–5):</strong> Higher-importance tasks receive scheduling priority when available capacity is constrained.</li>
            <li><strong>Deadlines:</strong> Hard calendar dates after which tasks cannot be completed. The scheduler prioritizes imminent deadlines.</li>
            <li><strong>In-Place Editing:</strong> You can edit task attributes directly from the queue or the calendar without recreating them.</li>
          </ul>
        </div>
      ),
    },
    {
      id: 'availability',
      title: '3. Time & Availability Configuration',
      icon: <ClockIcon size={20} />,
      content: (
        <div>
          <p>
            Configure your active working windows in <em>Time & Availability</em>:
          </p>
          <ul>
            <li><strong>Weekly Recurring Availability:</strong> Use the interactive weekday chips (Mon–Sun) with quick presets (Weekdays, Weekend, All Days) to set routine working hours in bulk.</li>
            <li><strong>Single Date Windows:</strong> Add specific ad-hoc working windows for individual calendar dates.</li>
            <li><strong>End-of-Day Cutoff:</strong> Protect your rest and evenings. Tasks are strictly prevented from spilling past this cutoff time.</li>
          </ul>
        </div>
      ),
    },
    {
      id: 'busy-blocks',
      title: '4. Busy Commitments & Date Exceptions',
      icon: <LockIcon size={20} />,
      content: (
        <div>
          <p>
            Protect time for meetings, appointments, or personal commitments:
          </p>
          <ul>
            <li><strong>Single Busy Blocks:</strong> Mark a block on a specific date and time range. The scheduler navigates around it.</li>
            <li><strong>Recurring Busy Rules:</strong> Create recurring busy blocks across selected weekdays (e.g., Team Standup every Mon/Wed/Fri).</li>
            <li><strong>Date-Specific Exceptions:</strong> Need to delete a single meeting occurrence without deleting your recurring rule? Choose <strong>"This Day"</strong>. DayPlan records an exception for that specific calendar date while keeping all future occurrences active! To remove the entire rule, select <strong>"Series"</strong>.</li>
          </ul>
        </div>
      ),
    },
    {
      id: 'readiness',
      title: '5. Daily Readiness & Circadian Rhythm',
      icon: <ZapIcon size={20} />,
      content: (
        <div>
          <p>
            DayPlan models a digital twin of your daily energy state:
          </p>
          <ul>
            <li><strong>Circadian Curve:</strong> Standard biological alertness peaks between 09:00–12:00 and 14:00–17:00, with a natural dip post-lunch (12:00–14:00) and evening wind-down (20:00+).</li>
            <li><strong>Daily Check-In:</strong> Report your sleep start and end times along with a 1–5 subjective sleep quality rating.</li>
            <li><strong>Readiness Score:</strong> Computed using your sleep duration, quality, and momentary 1–5 energy rating. Low readiness prompts lighter scheduling loads.</li>
            <li><strong>Transparent Metrics:</strong> DayPlan uses transparent heuristics and user-entered values. We do not claim unverified watch synchronization or predictive guarantees.</li>
          </ul>
        </div>
      ),
    },
    {
      id: 'calendar',
      title: '6. Calendar & Explicit Rescheduling',
      icon: <CalendarIcon size={20} />,
      content: (
        <div>
          <p>
            The <em>Calendar</em> provides a dedicated 7-day time grid for your week:
          </p>
          <ul>
            <li><strong>Visual Tracks:</strong> Review availability windows, busy commitments, breaks, and scheduled tasks side-by-side.</li>
            <li><strong>Task Inspector:</strong> Click any scheduled task block to view why it was scheduled at that time, check its difficulty/duration, and access quick completion.</li>
            <li><strong>Explicit Rescheduling:</strong> Need to move a task manually? Select the target date and a 15-minute snapped start time in the reschedule form to move the slot directly.</li>
            <li><strong>Calendar Trash Bin:</strong> Drag any scheduled task onto the trash bin zone in the calendar sidebar to quickly delete it with confirmation.</li>
          </ul>
        </div>
      ),
    },
    {
      id: 'feedback',
      title: '7. Feedback Loop & Adaptive Learning',
      icon: <ChartIcon size={20} />,
      content: (
        <div>
          <p>
            Continuous improvement through observational learning:
          </p>
          <ul>
            <li><strong>10-Second Outcome Log:</strong> After completing a task, log whether it finished on time, actual minutes spent, and how energizing or draining it felt.</li>
            <li><strong>Machine Learning Scheduler:</strong> DayPlan trains personalized scikit-learn models using Leave-One-Out Cross-Validation (LOOCV) to adjust your task ordering and duration buffers over time.</li>
          </ul>
        </div>
      ),
    },
    {
      id: 'security',
      title: '8. Account Security & Privacy',
      icon: <ShieldIcon size={20} />,
      content: (
        <div>
          <p>
            DayPlan is built with modern, enterprise-grade multi-tenant security:
          </p>
          <ul>
            <li><strong>Per-User Data Isolation:</strong> Every task, availability window, busy block, readiness record, and feedback entry is strictly scoped to your authenticated account ID.</li>
            <li><strong>Password Protection:</strong> Passwords require at least 12 characters and are hashed using industry-standard <strong>Argon2id</strong> via <code>pwdlib</code>.</li>
            <li><strong>JWT Authentication:</strong> Secure bearer tokens signed with cryptographic HMAC secrets.</li>
            <li><strong>Instant Session Revocation:</strong> When you click <strong>"Sign out"</strong>, DayPlan increments your server-side token version, immediately revoking your JWT across all devices, and wipes all sensitive in-memory state.</li>
          </ul>
        </div>
      ),
    },
  ]

  return (
    <div className="page-container help-page">
      <div className="help-hero-panel">
        <span className="eyebrow">USER GUIDE & REFERENCE</span>
        <h1>DayPlan Documentation</h1>
        <p className="heading-copy">
          Learn how to get the most out of your circadian-aware schedule, manage commitments, and keep your data secure.
        </p>
      </div>

      <div className="help-accordion-list">
        {sections.map((sec) => {
          const isOpen = openSection === sec.id
          return (
            <article key={sec.id} className={`panel help-section-card ${isOpen ? 'is-open' : ''}`}>
              <button
                type="button"
                className="help-section-header"
                onClick={() => setOpenSection(isOpen ? '' : sec.id)}
                aria-expanded={isOpen}
              >
                <div className="help-header-title">
                  <span className="help-icon" aria-hidden="true">{sec.icon}</span>
                  <h2>{sec.title}</h2>
                </div>
                <span className="help-chevron" aria-hidden="true">{isOpen ? '▲' : '▼'}</span>
              </button>

              {isOpen && (
                <div className="help-section-body">
                  {sec.content}
                </div>
              )}
            </article>
          )
        })}
      </div>
    </div>
  )
}
