import StatusPill from './StatusPill'

// GEO-FENCE / PUBLIC SAFETY — rendered from /geofence/evaluate. The backend
// deliberately omits coordinates and phone numbers from per-user output; the
// dashboard shows only what it returns (id, name, role, district, status).
export default function GeofenceCard({ result }) {
  if (!result) return null

  const counts = [
    ['Registered (consented)', result.totalRegistered],
    ['Evaluated', result.evaluated],
    ['Inside (eligible for alert)', result.inside],
    ['Eligible (after consent)', result.eligibleForAlert],
    ['Outside', result.outside],
    ['Consent-excluded', result.consentExcluded],
    ['Invalid', result.invalidUsers],
  ].filter(([, v]) => v !== null && v !== undefined)

  return (
    <div data-testid="geofence-result" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusPill status={result.status} tone="neutral" />
        {result.warnings?.length > 0 && (
          <span className="text-xs text-forest-muted">{result.warnings.length} warning(s)</span>
        )}
      </div>

      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {counts.map(([label, value]) => (
          <div key={label} className="rounded-lg border border-forest-border bg-white px-3 py-2">
            <dt className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">{label}</dt>
            <dd className="mt-0.5 text-lg font-semibold text-forest-text">{value}</dd>
          </div>
        ))}
      </dl>

      {(result.users || []).length > 0 ? (
        <div className="overflow-x-auto rounded-lg border border-forest-border bg-white">
          <table className="w-full text-left text-sm">
            <thead className="text-[10px] font-mono uppercase tracking-wide text-forest-muted bg-forest-soft/40">
              <tr>
                <th className="px-3 py-2">User</th>
                <th className="px-3 py-2">Role</th>
                <th className="px-3 py-2">District</th>
                <th className="px-3 py-2">Status</th>
              </tr>
            </thead>
            <tbody>
              {result.users.map((user) => (
                <tr key={user.id} className="border-t border-forest-border/60">
                  <td className="px-3 py-1.5 font-medium text-forest-text">{user.name || user.id}</td>
                  <td className="px-3 py-1.5 text-forest-muted">{user.role || '—'}</td>
                  <td className="px-3 py-1.5 text-forest-muted">{user.district || '—'}</td>
                  <td className="px-3 py-1.5">
                    <StatusPill status={user.status} tone={user.status === 'INSIDE' ? 'critical' : user.status === 'OUTSIDE' ? 'low' : 'muted'} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p className="text-sm text-forest-muted">No consenting users inside the polygon to list.</p>
      )}
    </div>
  )
}