import { fmtKm } from '../../utils/dashboard'

// PREDICT SPREAD result — rendered strictly from the /spread/predict response.
// The polygon is an ESTIMATED danger zone, never an official evacuation
// boundary — repeated in visible copy so the semantics cannot be misread.
export default function SpreadResultView({ result }) {
  if (!result) return null

  return (
    <div data-testid="spread-result" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm text-forest-text">
          Predicted spread distance <span className="font-semibold">{fmtKm(result.spreadDistanceKm)}</span>
          {result.spreadDirectionFromDegrees != null && (
            <> direction <span className="font-semibold">{result.spreadDirectionFromDegrees}°</span></>
          )}
        </p>
        <span className="font-mono text-xs text-forest-muted">{result.modelVersion}</span>
      </div>

      {result.dangerZonePolygon && (
        <div data-testid="danger-zone-indicator" className="rounded-lg border border-risk-critical/30 bg-risk-critical/5 p-3">
          <p className="text-sm text-forest-text">
            Danger-zone polygon: <span className="font-semibold">syntactic polygon ({result.dangerZonePolygon.coordinates?.[0]?.length || 0} ring points)</span>
          </p>
          <p className="mt-1 text-xs text-forest-muted">
            Decision-support danger zone — NOT an official evacuation boundary.
          </p>
        </div>
      )}

      {(result.assumptions?.length > 0 || result.warnings?.length > 0) && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Details title="Assumptions" entries={result.assumptions} tone="text-forest-muted" />
          <Details title="Warnings" entries={result.warnings} tone="text-risk-medium" />
        </div>
      )}

      <InputMetadata meta={result.inputMetadata} />
    </div>
  )
}

function Details({ title, entries, tone }) {
  if (!entries || entries.length === 0) return null
  return (
    <div className="rounded-lg border border-forest-border bg-white p-3">
      <p className="mb-1.5 text-[10px] font-mono uppercase tracking-wide text-forest-muted">{title}</p>
      <ul className="space-y-1">
        {entries.map((entry, index) => (
          <li key={index} className={`flex gap-2 text-xs ${tone}`}>
            <span className="text-forest-muted">•</span>
            <span>{entry}</span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function InputMetadata({ meta }) {
  if (!meta) return null
  const provided = meta.provided || {}
  const providedRows = Object.entries(provided).filter(([, value]) => value !== null && value !== undefined && value !== '')
  if (providedRows.length === 0) {
    return <p className="text-xs text-forest-muted">No environmental inputs were supplied — neutral defaults used by the backend.</p>
  }
  return (
    <div className="rounded-lg border border-forest-border bg-white p-3">
      <p className="mb-1.5 text-[10px] font-mono uppercase tracking-wide text-forest-muted">Inputs supplied</p>
      <dl className="grid grid-cols-2 sm:grid-cols-3 gap-x-6 gap-y-1">
        {providedRows.map(([key, value]) => (
          <div key={key} className="flex items-baseline justify-between gap-2 border-b border-forest-border/60 py-0.5">
            <dt className="text-[10px] font-mono uppercase text-forest-muted">{key}</dt>
            <dd className="text-xs font-medium text-forest-text truncate">{String(value)}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}