import StatusPill from './StatusPill'
import { VERDICTS, fmtKm } from '../../utils/dashboard'

function EvidenceBlock({ title, data, emptyLabel }) {
  return (
    <div className="rounded-lg border border-forest-border bg-white p-3">
      <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
        <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">{title}</p>
        {data?.live && (
          <span data-testid="live-firms-badge" className="inline-flex items-center rounded-full bg-risk-critical px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wide text-white">LIVE</span>
        )}
        {data?.status && <StatusPill status={data.status} tone="muted" />}
      </div>
      {!data ? (
        <p className="text-sm text-forest-muted">{emptyLabel}</p>
      ) : (
        <div className="space-y-1 text-sm text-forest-text">
          {data.confidence !== null && data.confidence !== undefined && (
            <p>Confidence <span className="font-semibold">{Number(data.confidence).toFixed(3)}</span></p>
          )}
          {data.probability !== null && data.probability !== undefined && (
            <p>Probability <span className="font-semibold">{Number(data.probability).toFixed(3)}</span></p>
          )}
          {data.riskLevel && (
            <p>Risk level <span className="font-semibold">{data.riskLevel}</span></p>
          )}
          {data.isFire !== null && data.isFire !== undefined && (
            <p>Classifies as fire: <span className="font-semibold">{String(data.isFire)}</span></p>
          )}
          {data.model && <p className="font-mono text-xs text-forest-muted">model {data.model}</p>}
          {data.predictionHorizon != null && (
            <p className="font-mono text-xs text-forest-muted">horizon {data.predictionHorizon}d</p>
          )}
          {data.hotspotsConsidered != null && (
            <p>Hotspots considered <span className="font-semibold">{data.hotspotsConsidered}</span></p>
          )}
          {data.product && <p className="font-mono text-xs text-forest-muted">product {data.product}</p>}
          {data.retrievedAt && (
            <p className="font-mono text-xs text-forest-muted">retrieved {new Date(data.retrievedAt).toISOString()}</p>
          )}
          {data.staleOmitted != null && data.staleOmitted > 0 && (
            <p className="text-xs text-forest-muted">stale omitted: {data.staleOmitted}</p>
          )}
          {data.spatiallyFilteredOut != null && data.spatiallyFilteredOut > 0 && (
            <p className="text-xs text-forest-muted">outside radius: {data.spatiallyFilteredOut}</p>
          )}
          {data.nearestDistanceKm != null && (
            <p>Nearest hotspot <span className="font-semibold">{fmtKm(data.nearestDistanceKm)}</span></p>
          )}
          {typeof data.explanation === 'string' && data.explanation && (
            <p className="text-xs text-forest-muted">{data.explanation}</p>
          )}
        </div>
      )}
    </div>
  )
}

// AI / EVIDENCE section — separate cards for CNN, FIRMS/VIIRS satellite and
// BiLSTM. Current-fire evidence and future-risk prediction are never merged
// into a single fake probability score; the final verdict is shown as-is.
export default function EvidenceCard({ verdict, cnn, satellite, bilstm, fireEvidence = true, futureRisk = false }) {
  return (
    <div data-testid="evidence-section" className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
      <EvidenceBlock title="CNN Image Verification" data={cnn} emptyLabel="CNN evidence not supplied." />
      <EvidenceBlock title="FIRMS / VIIRS Satellite" data={satellite} emptyLabel="Satellite evidence not evaluated." />
      <EvidenceBlock title="BiLSTM Future Risk" data={bilstm} emptyLabel="Temporal risk not evaluated." />

      <div className="rounded-lg border border-forest-border bg-white p-3">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Final Confirmation Verdict</p>
        </div>
        {verdict ? (
          <>
            <StatusPill status={verdict} tone={(VERDICTS[verdict] || {}).tone || 'muted'} />
            <ul data-testid="verdict-flags" className="mt-2 space-y-1 text-sm text-forest-text">
              <li>
                {fireEvidence ? (
                  <span className="text-risk-critical">Current-fire evidence: yes</span>
                ) : (
                  <span className="text-forest-muted">Current-fire evidence: none</span>
                )}
              </li>
              <li>
                {futureRisk ? (
                  <span className="text-risk-medium">Future-risk prediction: present</span>
                ) : (
                  <span className="text-forest-muted">Future-risk prediction: none</span>
                )}
              </li>
            </ul>
            <p className="mt-2 text-xs text-forest-muted">Confirmation policy: deterministic evidence fusion — the verdict is echoed verbatim from the backend, never averaged into a score.</p>
          </>
        ) : (
          <p className="text-sm text-forest-muted">Not evaluated yet.</p>
        )}
      </div>
    </div>
  )
}