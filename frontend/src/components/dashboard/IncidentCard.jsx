import StatusPill from './StatusPill'
import { fmtKm } from '../../utils/dashboard'

// REPORT step — renders the operator-selected source (citizen report, satellite
// fire or active incident) exactly as the backend returned it.
export default function IncidentCard({ source, loading, error }) {
  if (loading) {
    return (
      <div className="rounded-lg border border-forest-border bg-forest-soft/40 p-4 text-sm text-forest-muted">
        Loading source…
      </div>
    )
  }
  if (error) {
    return (
      <div data-testid="step-error" className="rounded-lg border border-risk-critical/30 bg-risk-critical/5 p-3 text-sm text-risk-critical">
        {error}
      </div>
    )
  }
  if (!source) {
    return (
      <div data-testid="step-unavailable" className="rounded-lg border border-forest-border bg-forest-soft/50 p-3 text-sm text-forest-muted">
        No source selected.
      </div>
    )
  }

  const rows = [
    ['Source', source.sourceType || source.source_label || source.source], 
    ['Fire ID', source.fireId || source.fire_id],
    ['Incident ID', source.incidentId || source.incident_id],
    ['Report ID', source.reportId || source.report_id],
    ['Forest', source.forestName || source.forest_name],
    ['Location', source.latitude !== undefined ? `${Number(source.latitude).toFixed(5)}, ${Number(source.longitude).toFixed(5)}` : null],
    ['Distance', source.distanceKm !== undefined && source.distanceKm !== null ? fmtKm(source.distanceKm) : null],
    ['Detected at', source.detectedAt || source.satelliteDetectedAt || source.reportedAt],
  ].filter(([, value]) => value !== null && value !== undefined && value !== '')

  return (
    <div data-testid="incident-detail" className="overflow-x-auto">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        {source.status && <StatusPill status={source.status} tone="neutral" />}
        {source.priority && <StatusPill status={source.priority} tone="muted" />}
        {source.kind && <StatusPill status={source.kind} tone="muted" />}
      </div>
      <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5">
        {rows.map(([label, value]) => (
          <div key={label} className="flex items-baseline justify-between gap-3 border-b border-forest-border/60 py-1">
            <dt className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">{label}</dt>
            <dd className="text-sm font-medium text-forest-text truncate">{String(value)}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}