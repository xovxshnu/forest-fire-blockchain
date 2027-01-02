import StatusPill from './StatusPill'

// SMS step — rendered from /sms/notify. Dry-run status is shown verbatim with
// a prominent demonstration warning; only masked recipient identifiers are
// ever displayed (the backend never returns raw numbers).
const DEMO = import.meta.env.VITE_DEMO === '1'

export default function SmsCard({ result }) {
  if (!result) return null

  const isDryRun = Boolean(result.dryRun)
  const statuses = result.notifications || []

  return (
    <div data-testid="sms-result" className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {isDryRun && (
          <span
            data-testid="sms-dryrun-badge"
            className="inline-flex items-center rounded-full border border-risk-medium/40 bg-risk-medium/10 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide text-risk-medium"
          >
            DRY RUN — simulated
          </span>
        )}
        <StatusPill status={result.status} tone={result.status === 'OK' ? 'low' : 'muted'} />
        <StatusPill status={`provider ${result.provider}`} tone="muted" />
      </div>

      {DEMO && (
        <p className="text-sm font-semibold text-forest-text">Demo: no SMS was sent to anyone.</p>
      )}

      <p className="text-xs text-forest-muted">
        This alert, if sent, would be a demonstration / non-government notification, not an official authority message.
      </p>

      <dl className="grid grid-cols-2 sm:grid-cols-4 gap-3">
        {[
          ['Evaluated', result.totalEvaluated],
          ['Eligible recipients', result.eligibleRecipients],
          [DEMO ? 'Simulated, not sent' : 'Sent (or simulated)', result.sentCount],
          ['Skipped', result.skippedCount],
          ['Failed', result.failedCount],
          ['Duplicates', result.duplicateCount],
          ['Disabled', result.disabledCount],
          ['Dry run', isDryRun ? 'true' : 'false'],
        ].map(([label, value]) => (
          <div key={label} className="rounded-lg border border-forest-border bg-white px-3 py-2">
            <dt className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">{label}</dt>
            <dd className="mt-0.5 text-lg font-semibold text-forest-text">{value}</dd>
          </div>
        ))}
      </dl>

      {statuses.length > 0 && (
        <div className="overflow-x-auto rounded-lg border border-forest-border bg-white">
          <table className="w-full text-left text-sm">
            <thead className="bg-forest-soft/40 text-[10px] font-mono uppercase tracking-wide text-forest-muted">
              <tr>
                <th className="px-3 py-2">Recipient (masked)</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Reference</th>
              </tr>
            </thead>
            <tbody>
              {statuses.map((note) => (
                <tr key={note.id || note.recipientId} className="border-t border-forest-border/60">
                  <td className="px-3 py-1.5 font-medium text-forest-text">{note.recipientDisplay || note.recipientId}</td>
                  <td className="px-3 py-1.5"><StatusPill status={note.status} tone="muted" /></td>
                  <td className="px-3 py-1.5 font-mono text-xs text-forest-muted">{note.phoneMasked || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}