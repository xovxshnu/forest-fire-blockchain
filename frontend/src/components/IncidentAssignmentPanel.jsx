import { useState, useEffect, useCallback } from 'react';
import {
  getIncidentResources,
  getIncidentAssignments,
  assignIncidentResource,
  updateIncidentResourceAssignment,
  getIncidentTimeline,
} from '../services/api';

const ASSIGNMENT_STATUS_COLOR = {
  ASSIGNED: { bg: '#FEF3C7', text: '#92400E', border: '#FDE68A' },
  ACKNOWLEDGED: { bg: '#DBEAFE', text: '#1E40AF', border: '#BFDBFE' },
  COMPLETED: { bg: '#D1FAE5', text: '#065F46', border: '#A7F3D0' },
  CANCELLED: { bg: '#F1F5F9', text: '#475569', border: '#E2E8F0' },
};

// Incident response operations (Step 14.7.9 / 14.7.10). Self-contained panel:
// loads the real verified resource pool, the incident's existing assignments
// and the operational timeline, then lets an operator assign or advance a
// resource's dispatch status. Every mutation goes through the backend and is
// immediately re-fetched — the UI never guesses assignment state.
export default function IncidentAssignmentPanel({ incidentId }) {
  const [pool, setPool] = useState(null);
  const [assignments, setAssignments] = useState([]);
  const [timeline, setTimeline] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    const results = await Promise.allSettled([
      getIncidentResources({ incidentId }),
      getIncidentAssignments(incidentId),
      getIncidentTimeline(incidentId),
    ]);
    setPool(results[0].status === 'fulfilled' ? results[0].value : null);
    const list = results[1].status === 'fulfilled' && Array.isArray(results[1].value)
      ? results[1].value
      : [];
    setAssignments(list);
    const tl = results[2].status === 'fulfilled' && Array.isArray(results[2].value?.timeline)
      ? results[2].value.timeline
      : [];
    setTimeline(tl);
    setError(
      results[0].status === 'fulfilled'
        ? null
        : 'Assignment data temporarily unavailable.'
    );
    setLoading(false);
  }, [incidentId]);

  useEffect(() => {
    setLoading(true);
    setNotice(null);
    load();
  }, [load]);

  const runAction = async (label, action) => {
    setBusy(label);
    setNotice(null);
    try {
      await action();
      setNotice(`${label}`);
      await load();
    } catch (err) {
      console.error(`Error ${label}`, err);
      setNotice(`${label} failed — check the backend and retry.`);
    } finally {
      setBusy(null);
    }
  };

  const assignedIds = new Set(assignments.map((a) => a.resourceId));
  const poolResources = pool?.resources ?? [];
  const ASSIGNMENT_STATUSES = ['ASSIGNED', 'ACKNOWLEDGED', 'COMPLETED', 'CANCELLED'];

  return (
    <div>
      {/* Verified pool + dispatch */}
      <div>
        <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
          Dispatch Resources{pool ? ` · ${poolResources.length} within ${pool.proximityRadiusKm} km` : ''}
        </p>

        {loading && <p className="mt-1.5 text-xs text-forest-muted">Loading verified resource pool…</p>}

        {!loading && error && <p className="mt-1.5 text-xs text-forest-muted">{error}</p>}

        {!loading && !error && poolResources.length === 0 && (
          <p className="mt-1.5 text-xs text-forest-muted">
            No verified response resources within the proximity radius — an empty
            pool means none are eligible.
          </p>
        )}

        {!loading && !error && poolResources.length > 0 && (
          <ul className="mt-1.5 space-y-1.5">
            {poolResources.slice(0, 5).map((r) => {
              const assigned = assignedIds.has(r.resourceId);
              return (
                <li key={r.resourceId ?? `${r.latitude}-${r.longitude}`} className="text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="min-w-0 truncate font-semibold text-forest-text">{r.name}</span>
                    <span className="flex shrink-0 items-center gap-1.5">
                      <span className="font-mono text-forest-primary">{r.distanceKm} km</span>
                      {assigned ? (
                        <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase text-emerald-800">
                          Assigned
                        </span>
                      ) : (
                        <button
                          type="button"
                          onClick={() => runAction(
                            `assigned ${r.name}`,
                            () => assignIncidentResource(incidentId, r.resourceId)
                          )}
                          disabled={busy === `assigned ${r.name}`}
                          className="rounded-lg bg-forest-primary px-2 py-0.5 text-[10px] font-bold uppercase text-white transition-colors hover:bg-forest-dark disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {busy === `assigned ${r.name}` ? '…' : 'Assign'}
                        </button>
                      )}
                    </span>
                  </div>
                  <p className="text-[11px] text-forest-muted">
                    {String(r.resourceType ?? '').replace(/_/g, ' ')}
                    {r.district ? ` · ${r.district}` : ''}
                  </p>
                </li>
              );
            })}
          </ul>
        )}

        {pool != null && pool.excludedUnavailable > 0 && (
          <p className="mt-1.5 text-[10px] text-forest-muted">
            {pool.excludedUnavailable} eligible-type resource{pool.excludedUnavailable === 1 ? '' : 's'} marked unavailable were excluded.
          </p>
        )}
        {poolResources.length > 5 && (
          <p className="mt-1 text-[10px] text-forest-muted">
            {poolResources.length - 5} more within the proximity radius.
          </p>
        )}
        {pool?.sources?.length > 0 && (
          <p className="mt-1 text-[10px] leading-tight text-forest-muted">
            Verified pool: {pool.sources.map((s) => s.source).join(', ')}.
          </p>
        )}
      </div>

      {/* Existing assignments + status advancement */}
      <div className="mt-2.5 border-t border-forest-border/60 pt-2">
        <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
          Assignments{assignments.length > 0 ? ` · ${assignments.length}` : ''}
        </p>
        {!loading && assignments.length === 0 && (
          <p className="mt-1.5 text-xs text-forest-muted">
            No resources have been dispatched to this incident yet.
          </p>
        )}
        {!loading && assignments.map((a) => {
          const color = ASSIGNMENT_STATUS_COLOR[a.status] ?? ASSIGNMENT_STATUS_COLOR.ASSIGNED;
          const isTerminal = a.status === 'COMPLETED' || a.status === 'CANCELLED';
          return (
            <div key={a.resourceId} className="mt-1.5 rounded-lg border p-2 text-xs" style={{ borderColor: color.border, backgroundColor: `${color.bg}55` }}>
              <div className="flex items-center justify-between gap-2">
                <span className="min-w-0 truncate font-semibold text-forest-text">{a.resourceId}</span>
                <span className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[9px] font-bold uppercase" style={{ backgroundColor: color.bg, color: color.text }}>
                  {a.status}
                </span>
              </div>
              {a.resourceType && (
                <p className="mt-0.5 text-[11px] text-forest-muted">
                  {String(a.resourceType).replace(/_/g, ' ')}
                  {a.assignedAt ? ` · assigned ${new Date(a.assignedAt).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : ''}
                </p>
              )}
              {!isTerminal && (
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {a.status === 'ASSIGNED' && (
                    <button
                      type="button"
                      onClick={() => runAction(
                        `acknowledged ${a.resourceId}`,
                        () => updateIncidentResourceAssignment(incidentId, a.resourceId, 'ACKNOWLEDGED')
                      )}
                      disabled={busy === `acknowledged ${a.resourceId}`}
                      className="rounded bg-blue-600 px-2 py-0.5 text-[10px] font-bold uppercase text-white hover:bg-blue-700 disabled:opacity-50"
                    >
                      Acknowledge
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={() => runAction(
                      `completed ${a.resourceId}`,
                      () => updateIncidentResourceAssignment(incidentId, a.resourceId, 'COMPLETED')
                    )}
                    disabled={busy === `completed ${a.resourceId}`}
                    className="rounded bg-emerald-600 px-2 py-0.5 text-[10px] font-bold uppercase text-white hover:bg-emerald-700 disabled:opacity-50"
                  >
                    Complete
                  </button>
                  <button
                    type="button"
                    onClick={() => runAction(
                      `cancelled ${a.resourceId}`,
                      () => updateIncidentResourceAssignment(incidentId, a.resourceId, 'CANCELLED')
                    )}
                    disabled={busy === `cancelled ${a.resourceId}`}
                    className="rounded bg-gray-500 px-2 py-0.5 text-[10px] font-bold uppercase text-white hover:bg-gray-600 disabled:opacity-50"
                  >
                    Cancel
                  </button>
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Operational timeline */}
      <div className="mt-2.5 border-t border-forest-border/60 pt-2">
        <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
          Operational Timeline{timeline.length > 0 ? ` · ${timeline.length}` : ''}
        </p>
        {!loading && timeline.length === 0 && (
          <p className="mt-1.5 text-xs text-forest-muted">No operational events recorded yet.</p>
        )}
        {!loading && timeline.length > 0 && (
          <ul className="mt-1.5 space-y-1">
            {timeline.slice(-8).reverse().map((step, idx) => (
              <li key={`${step.event}-${idx}`} className="flex items-baseline justify-between gap-2 text-[10px]">
                <span className="min-w-0 truncate font-mono text-forest-text">
                  {String(step.event).replace(/_/g, ' ')}
                  {step.resourceId ? ` · ${step.resourceId}` : ''}
                  {step.newStatus ? ` → ${step.newStatus}` : ''}
                </span>
                <span className="shrink-0 text-forest-muted">
                  {step.at ? new Date(step.at).toLocaleString() : ''}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      {notice && (
        <p className={`mt-2 text-[10px] font-medium ${notice.includes('failed') ? 'text-risk-critical' : 'text-emerald-700'}`}>
          {notice}
        </p>
      )}
    </div>
  );
}