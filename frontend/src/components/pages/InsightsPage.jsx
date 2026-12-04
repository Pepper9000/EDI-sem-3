import React from 'react'
import { StarIcon } from '../Icons'
import { formatMinutes } from '../../utils/helpers'

export function InsightsPage({
  insights = {},
  scheduleData = {},
  feedback = [],
  tasks = [],
  readinessData = {},
}) {
  const horizonDays = scheduleData?.horizon_days || []
  const durationMetrics = insights?.duration_metrics || {}
  const compatibility = insights?.compatibility_comparison || {}
  const readinessSummary = insights?.readiness_summary || {}
  const sampleAdequate = insights?.sample_size_adequate ?? false

  const totalFeedbackCount = feedback.length
  const completedFeedbackCount = feedback.filter(
    (f) => f.completion_status === 'completed' || (f.completion_status == null && f.completed)
  ).length

  const totalActiveTasks = tasks.filter((t) => !t.completed).length
  const latestReadinessScore = readinessData?.readiness_score ?? null

  return (
    <div className="page-container insights-page">
      {/* 7-Day Capacity Horizon Chart */}
      <section className="panel horizon-capacity-panel">
        <div className="panel-heading">
          <div>
            <span className="eyebrow">WORKLOAD HORIZON</span>
            <h2>7-Day Capacity & Scheduled Load</h2>
          </div>
          <span className="subtle-pill">{totalActiveTasks} active tasks in queue</span>
        </div>
        <p className="panel-desc">
          Comparison of available working minutes versus scheduled focus tasks across your active 7-day planning horizon.
        </p>

        <div className="horizon-bars-grid">
          {horizonDays.map((day) => {
            const avail = day.available_minutes || 0
            const scheduled = day.scheduled_minutes || 0
            const pct = avail > 0 ? Math.min(100, Math.round((scheduled / avail) * 100)) : (scheduled > 0 ? 100 : 0)
            const isFull = pct >= 90

            return (
              <div key={day.date} className={`horizon-day-col ${day.is_today ? 'is-today' : ''}`}>
                <div className="horizon-bar-track">
                  <div
                    className={`horizon-bar-fill ${isFull ? 'full-capacity' : ''}`}
                    style={{ height: `${pct}%` }}
                    title={`${day.date}: ${formatMinutes(scheduled)} scheduled of ${formatMinutes(avail)} available (${pct}%)`}
                  />
                </div>
                <div className="horizon-day-meta">
                  <strong className="day-name">{day.is_today ? 'Today' : day.day_name.slice(0, 3)}</strong>
                  <span className="day-date">{day.short_date || day.date.slice(5)}</span>
                  <span className="day-stats">{formatMinutes(scheduled)}</span>
                </div>
              </div>
            )
          })}
        </div>
      </section>

      {/* Main Insights Metrics Grid */}
      <section className="kpi-grid insights-kpi-grid" aria-label="Productivity performance metrics">
        <div className="kpi-card">
          <span className="kpi-label">COMPLETION RATE</span>
          <strong>
            {insights.completion_rate !== null && insights.completion_rate !== undefined ? (
              `${insights.completion_rate}%`
            ) : (
              <small style={{ fontSize: '15px', color: 'var(--muted)' }}>No data</small>
            )}
          </strong>
          <span className="kpi-foot">
            {totalFeedbackCount > 0 ? `${completedFeedbackCount} of ${totalFeedbackCount} completed` : 'Log task feedback to calculate'}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">ON-TIME DELIVERY</span>
          <strong>
            {insights.on_time_rate !== null && insights.on_time_rate !== undefined ? (
              `${insights.on_time_rate}%`
            ) : (
              <small style={{ fontSize: '15px', color: 'var(--muted)' }}>No data</small>
            )}
          </strong>
          <span className="kpi-foot">
            {insights.on_time_recorded_count > 0 ? `N=${insights.on_time_recorded_count} time reports` : 'Optional feedback metric'}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">AVG DURATION ACCURACY</span>
          <strong>
            {durationMetrics.avg_actual_duration != null ? (
              `${Math.round(durationMetrics.avg_actual_duration)}m`
            ) : (
              <small style={{ fontSize: '15px', color: 'var(--muted)' }}>No data</small>
            )}
          </strong>
          <span className="kpi-foot">
            {durationMetrics.avg_planned_duration != null
              ? `Planned avg: ${Math.round(durationMetrics.avg_planned_duration)}m`
              : 'Requires actual duration input'}
          </span>
        </div>

        <div className="kpi-card">
          <span className="kpi-label">AVG USER RATING</span>
          <strong>
            {insights.average_rating != null ? (
              <><StarIcon size={13} filled={true} /> {insights.average_rating}/5</>
            ) : (
              <small style={{ fontSize: '15px', color: 'var(--muted)' }}>No data</small>
            )}
          </strong>
          <span className="kpi-foot">
            {insights.rating_recorded_count > 0 ? `${insights.rating_recorded_count} ratings logged` : 'Satisfaction ratings'}
          </span>
        </div>
      </section>

      <div className="insights-two-cols">
        {/* Left Column: Energy Compatibility & Readiness Aggregates */}
        <div className="insights-col">
          {/* Energy Compatibility Section */}
          <section className="panel compatibility-panel">
            <span className="eyebrow">COGNITIVE MATCH</span>
            <h2>Energy Compatibility Correlation</h2>
            <p className="panel-desc">
              How completion rates differ when difficult tasks align with your high-energy circadian peaks versus off-peak hours.
            </p>

            <div className="compat-cards-grid">
              <div className="compat-card matched-card">
                <span className="compat-title">Matched to Peak Energy</span>
                <strong className="compat-rate">
                  {compatibility.matched?.completion_rate != null ? `${compatibility.matched.completion_rate}%` : '—'}
                </strong>
                <span className="compat-sub">
                  Sample size: {compatibility.matched?.sample_size || 0} tasks
                </span>
              </div>

              <div className="compat-card mismatched-card">
                <span className="compat-title">Mismatched / Off-Peak</span>
                <strong className="compat-rate">
                  {compatibility.mismatched?.completion_rate != null ? `${compatibility.mismatched.completion_rate}%` : '—'}
                </strong>
                <span className="compat-sub">
                  Sample size: {compatibility.mismatched?.sample_size || 0} tasks
                </span>
              </div>
            </div>

            <p className="subtext" style={{ marginTop: '12px' }}>
              {sampleAdequate
                ? 'Sample size is statistically adequate for preliminary heuristic evaluation.'
                : 'Sample size is currently small. As you log more task outcomes, correlation reliability increases.'}
            </p>
          </section>

          {/* Readiness Aggregates */}
          <section className="panel readiness-aggregates-panel">
            <span className="eyebrow">HABIT PATTERNS</span>
            <h2>Readiness & Sleep History</h2>
            <div className="readiness-patterns-grid">
              <div className="pattern-item">
                <span className="pattern-label">Check-ins Logged</span>
                <strong>{readinessSummary.checkins_recorded || 0}</strong>
              </div>
              <div className="pattern-item">
                <span className="pattern-label">Avg Sleep Duration</span>
                <strong>
                  {readinessSummary.avg_sleep_hours != null ? `${readinessSummary.avg_sleep_hours}h` : '—'}
                </strong>
              </div>
              <div className="pattern-item">
                <span className="pattern-label">Avg Sleep Quality</span>
                <strong>
                  {readinessSummary.avg_sleep_quality != null ? `${readinessSummary.avg_sleep_quality}/5` : '—'}
                </strong>
              </div>
              <div className="pattern-item">
                <span className="pattern-label">Latest Readiness</span>
                <strong>
                  {latestReadinessScore != null ? `${latestReadinessScore}/100` : '—'}
                </strong>
              </div>
            </div>
            {readinessSummary.note && (
              <p className="readiness-insight-note" style={{ marginTop: '10px' }}>
                {readinessSummary.note}
              </p>
            )}
          </section>
        </div>

        {/* Right Column: ML Scheduling Model Status & Methodology */}
        <div className="insights-col">
          <section className="panel ml-status-panel">
            <span className="eyebrow">ADAPTIVE SCHEDULER</span>
            <h2>ML Optimization Model</h2>
            <p className="panel-desc">
              DayPlan employs scikit-learn models (logistic regression and ranking estimators) to order and fit tasks into optimal availability windows based on difficulty and energy state.
            </p>

            <div className="ml-status-box">
              <div className="ml-status-row">
                <span>Model Engine:</span>
                <strong>scikit-learn (LogisticRegression + Priority Scoring)</strong>
              </div>
              <div className="ml-status-row">
                <span>Validation Scheme:</span>
                <strong>Leave-One-Out Cross-Validation (LOOCV)</strong>
              </div>
              <div className="ml-status-row">
                <span>Feature Inputs:</span>
                <strong>Energy rating, task difficulty, duration, circadian hour</strong>
              </div>
              <div className="ml-status-row">
                <span>Training Status:</span>
                <strong style={{ color: totalFeedbackCount >= 5 ? 'var(--teal)' : 'var(--amber)' }}>
                  {totalFeedbackCount >= 5 ? 'Personalized weights active' : 'Cold-start heuristic fallback'}
                </strong>
              </div>
            </div>

            <div className="insights-caution-box" style={{ marginTop: '16px' }}>
              <p className="caution-summary">{insights.summary || 'Awaiting task feedback data to evaluate predictive patterns.'}</p>
              <p className="caution-note">{insights.cautionary_note || 'Observational correlation does not establish causation. Task outcomes depend on interruptions and personal pacing.'}</p>
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
