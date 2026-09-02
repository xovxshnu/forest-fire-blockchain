import StatusPill from './StatusPill'
import { RECOMMENDATION_META, fmtKm } from '../../utils/dashboard'

// ROAD RISK step — rendered from /road-risk/evaluate. Three honest states:
// evaluated results, NO_ROAD_DATA (no fabricated roads), or per-road INVALID.
// Demo roads are labelled DEMONSTRATION DATA; a recommendation is never an
// official / legal closure order.
export default function RoadRiskCard({ result }) {
  if (!result) return null

  const isNoRoadData = result.status === 'NO_ROAD_DATA'
  const isInvalid = result.status === 'INVALID'

  return (
    <div data-testid="road-risk-result" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill
          status={result.status}
          tone={isNoRoadData ? 'muted' : 'neutral'}
        />
        <span className="font-mono text-xs text-forest-muted">{result.policyVersion}</span>
        {result.bufferKm != null && (
          <span className="font-mono text-xs text-forest-muted">buffer {fmtKm(result.bufferKm)}</span>
        )}
      </div>

      <p className="text-xs text-forest-muted">{result.notice}</p>

      {isNoRoadData && (
        <div
          data-testid="no-road-data"
          className="rounded-lg border border-forest-border bg-forest-soft/50 p-4 text-sm text-forest-muted"
        >
          {result.warnings?.join(' ') || 'No road data was provided — no roads were evaluated (honest NO_ROAD_DATA).'}
        </div>
      )}

      {(result.results || []).length === 0 && !isNoRoadData && isInvalid && (
        <p className="text-sm text-forest-muted">All supplied road records were invalid.</p>
      )}

      {(result.results || []).length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-forest-border bg-white">
          <table className="w-full text-left text-sm">
            <thead className="bg-forest-soft/40 text-[10px] font-mono uppercase tracking-wide text-forest-muted">
              <tr>
                <th className="px-3 py-2">Road</th>
                <th className="px-3 py-2">Risk</th>
                <th className="px-3 py-2">Recommendation</th>
                <th className="px-3 py-2">Distance to danger zone</th>
                <th className="px-3 py-2">Emergency access</th>
              </tr>
            </thead>
            <tbody>
              {result.results.map((road) => (
                <RoadRow key={road.roadId} road={road} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function RoadRow({ road }) {
  const recTone = (RECOMMENDATION_META[road.closureRecommendation] || {}).tone || 'muted'
  const riskTone =
    road.riskStatus === 'ROAD_AT_RISK' ? 'critical' : road.riskStatus === 'MONITOR' ? 'medium' : 'low'
  return (
    <tr className="border-t border-forest-border/60 align-top">
      <td className="px-3 py-2">
        <p className="font-medium text-forest-text">{road.roadName || road.roadId}</p>
        <p className="font-mono text-xs text-forest-muted">{road.roadId}</p>
        {road.isDemo && (
          <span
            data-testid="demo-road-label"
            className="inline-flex items-center rounded-full border border-risk-medium/40 bg-risk-medium/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-risk-medium"
          >
            DEMONSTRATION DATA
          </span>
        )}
        {road.source && <p className="mt-1 text-[10px] text-forest-muted">{road.source}</p>}
      </td>
      <td className="px-3 py-2">
        {road.riskStatus ? <StatusPill status={road.riskStatus} tone={riskTone} /> : '—'}
      </td>
      <td className="px-3 py-2">
        {road.closureRecommendation ? <StatusPill status={road.closureRecommendation} tone={recTone} /> : '—'}
      </td>
      <td className="px-3 py-2 text-forest-muted">{fmtKm(road.distanceToDangerZoneKm)}</td>
      <td className="px-3 py-2">
        {road.emergencyAccessWarning ? (
          <span data-testid="emergency-access-warning" className="text-xs font-medium text-risk-medium">
            Needs review (emergency access)
          </span>
        ) : (
          <span className="text-xs text-forest-muted">—</span>
        )}
      </td>
    </tr>
  )
}