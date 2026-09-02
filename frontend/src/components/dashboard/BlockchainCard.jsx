import StatusPill from './StatusPill'
import { shortHash } from '../../utils/dashboard'

// BLOCKCHAIN / EVIDENCE INTEGRITY — rendered from /blockchain/verify,
// /blockchain/records and /ethereum/capability. Only hashes and references the
// backend actually returned are shown; nothing is fabricated. Capability rows
// (configured / dryRun / broadcastEnabled) come from the live capability call.
export default function BlockchainCard({ verification, records, capability }) {
  const record = Array.isArray(records) && records.length > 0 ? records[0] : null

  return (
    <div data-testid="blockchain-result" className="space-y-3">
      {capability && (
        <div className="flex flex-wrap items-center gap-2">
          <StatusPill status={capability.dryRun ? 'dry-run' : 'live'} tone={capability.dryRun ? 'medium' : 'low'} />
          <StatusPill status={capability.broadcastEnabled ? 'broadcast enabled' : 'broadcast off'} tone="muted" />
          {capability.chainId && <span className="font-mono text-xs text-forest-muted">chain {capability.chainId}</span>}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div className="rounded-lg border border-forest-border bg-white p-3">
          <p className="mb-1.5 text-[10px] font-mono uppercase tracking-wide text-forest-muted">Ledger verification</p>
          {verification ? (
            <>
              <StatusPill
                status={verification.valid ? 'valid' : 'invalid'}
                tone={verification.valid ? 'low' : 'critical'}
              />
              <p className="mt-2 text-xs text-forest-muted">
                {verification.blocksChecked != null && `${verification.blocksChecked} blocks checked`}
                {verification.reason && ` · ${verification.reason}`}
                {!verification.reason && verification.valid && ' · chain hash-verified'}
              </p>
            </>
          ) : (
            <p className="text-sm text-forest-muted">Verification not attempted yet.</p>
          )}
        </div>

        <div className="rounded-lg border border-forest-border bg-white p-3">
          <p className="mb-1.5 text-[10px] font-mono uppercase tracking-wide text-forest-muted">Latest evidence record</p>
          {record ? (
            <dl className="space-y-1 text-sm text-forest-text">
              <div className="flex justify-between gap-2 border-b border-forest-border/60 py-0.5">
                <dt className="text-[10px] font-mono uppercase text-forest-muted">Reference ID</dt>
                <dd className="font-medium">{record.id}</dd>
              </div>
              <div className="flex justify-between gap-2 border-b border-forest-border/60 py-0.5">
                <dt className="text-[10px] font-mono uppercase text-forest-muted">Action</dt>
                <dd className="font-medium">{record.action}</dd>
              </div>
              {record.currentHash && (
                <div className="flex justify-between gap-2 border-b border-forest-border/60 py-0.5">
                  <dt className="text-[10px] font-mono uppercase text-forest-muted">Hash</dt>
                  <dd className="font-mono text-xs" title={record.currentHash}>{shortHash(record.currentHash)}</dd>
                </div>
              )}
              {record.ethereumTxHash && (
                <div className="flex justify-between gap-2 border-b border-forest-border/60 py-0.5">
                  <dt className="text-[10px] font-mono uppercase text-forest-muted">Ethereum tx</dt>
                  <dd className="font-mono text-xs text-forest-muted">{shortHash(record.ethereumTxHash)}</dd>
                </div>
              )}
            </dl>
          ) : (
            <p className="text-sm text-forest-muted">No evidence records returned by the backend.</p>
          )}
        </div>
      </div>
    </div>
  )
}