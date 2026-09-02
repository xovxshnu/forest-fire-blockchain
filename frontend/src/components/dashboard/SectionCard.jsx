// Generic section card used by every dashboard step. Each step owns its own
// loading / success / error / unavailable state and passes it here so that one
// failed optional subsystem never crashes the rest of the dashboard.
export default function SectionCard({
  title,
  tagline,
  status,
  loading = false,
  error = null,
  unavailable = null,
  action,
  children,
  className = '',
}) {
  return (
    <section className={`cmd-card flex flex-col gap-3 p-4 sm:p-5 ${className}`}>
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="font-display text-sm font-semibold text-forest-text">{title}</h3>
          {tagline && <p className="mt-0.5 text-[10px] font-mono uppercase tracking-wide text-forest-muted">{tagline}</p>}
        </div>
        <div className="flex items-center gap-2">
          {status}
          {action}
        </div>
      </header>

      {loading && (
        <div className="rounded-lg border border-forest-border bg-forest-soft/40 p-4 text-sm text-forest-muted">
          Loading…
        </div>
      )}

      {!loading && error && (
        <div
          data-testid="step-error"
          className="rounded-lg border border-risk-critical/30 bg-risk-critical/5 p-3 text-sm text-risk-critical"
        >
          {error}
        </div>
      )}

      {!loading && !error && unavailable && (
        <div
          data-testid="step-unavailable"
          className="rounded-lg border border-forest-border bg-forest-soft/50 p-3 text-sm text-forest-muted"
        >
          {unavailable}
        </div>
      )}

      {!loading && !error && !unavailable && children}
    </section>
  )
}