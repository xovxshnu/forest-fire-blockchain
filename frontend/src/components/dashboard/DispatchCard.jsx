import StatusPill from './StatusPill'
import { fmtKm } from '../../utils/dashboard'

// RESPONDER step — rendered from /response/dispatch. Output is a decision
// (recommendation or simulated assignment); it NEVER claims a real emergency
// service was dispatched unless the backend actually says assignmentSimulated
// was false. The engine — never the caller — picked the responder.
export default function DispatchCard({ result }) {
  if (!result) return null

  const resource = result.recommendedResource
  const ranked = (result.responseResourceSummary && result.responseResourceSummary.ranked) || []

  return (
    <div data-testid="dispatch-result" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={result.dispatchStatus} tone={result.dispatchStatus === 'NO_DISPATCH' ? 'muted' : 'critical'} />
        <StatusPill status={result.priority} tone="neutral" />
        {!result.assignmentSimulated && result.status === 'DISPATCHED' ? (
          <StatusPill status="real assignment" tone="critical" />
        ) : (
          <span
            data-testid="dispatch-simulated-badge"
            className="inline-flex items-center rounded-full border border-risk-medium/40 bg-risk-medium/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-risk-medium"
          >
            SIMULATED — no real emergency dispatch
          </span>
        )}
      </div>

      {result.humanReviewRequired && (
        <p data-testid="human-review" className="rounded-lg border border-risk-medium/30 bg-risk-medium/5 p-3 text-sm text-risk-medium">
          Human review required before any dispatch decision is acted on.
        </p>
      )}

      {resource ? (
        <div className="rounded-lg border border-forest-border bg-white p-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div>
              <p className="text-sm font-semibold text-forest-text">{resource.name || resource.resourceId}</p>
              <p className="font-mono text-xs text-forest-muted">
                {resource.resourceType}
                {resource.district ? ` · ${resource.district}` : ''}
              </p>
            </div>
            <div className="text-right">
              <p className="text-sm text-forest-text">Distance <span className="font-semibold">{fmtKm(resource.distanceKm)}</span></p>
              {resource.availabilityStatus && <p className="font-mono text-xs text-forest-muted">{resource.availabilityStatus}</p>}
            </div>
          </div>
          <p className="mt-2 text-xs text-forest-muted">{resource.source}</p>
          {resource.contactExcluded && (
            <p className="mt-1 text-xs text-forest-muted">Private contact details excluded from every payload.</p>
          )}
        </div>
      ) : (
        <p className="text-sm text-forest-muted">No resource recommended.</p>
      )}

      {result.reason && <p className="text-xs text-forest-muted">{result.reason}</p>}

      {ranked.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-forest-border bg-white">
          <table className="w-full text-left text-sm">
            <thead className="bg-forest-soft/40 text-[10px] font-mono uppercase tracking-wide text-forest-muted">
              <tr>
                <th className="px-3 py-2">Ranked candidate</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Distance</th>
                <th className="px-3 py-2">Availability</th>
              </tr>
            </thead>
            <tbody>
              {ranked.map((candidate) => (
                <tr key={candidate.resourceId} className="border-t border-forest-border/60">
                  <td className="px-3 py-1.5 font-medium text-forest-text">{candidate.name || candidate.resourceId}</td>
                  <td className="px-3 py-1.5 text-forest-muted">{candidate.resourceType}</td>
                  <td className="px-3 py-1.5 text-forest-muted">{fmtKm(candidate.distanceKm)}</td>
                  <td className="px-3 py-1.5"><StatusPill status={candidate.availabilityStatus} tone="muted" /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {result.notificationReference && (
        <p className="font-mono text-xs text-forest-muted">notification reference {result.notificationReference}</p>
      )}
    </div>
  )
}