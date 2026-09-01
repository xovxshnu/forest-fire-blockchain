import { RISK_META, normalizeLevel } from '../utils/risk'

// `level` is a prop — data passed in from whoever uses <RiskBadge />.
// This component doesn't know or care where the data came from.
export default function RiskBadge({ level, size = 'md' }) {
  const meta = RISK_META[normalizeLevel(level)]
  const sizing = size === 'sm' ? 'px-2 py-0.5 text-[10px]' : 'px-2.5 py-1 text-xs'
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full font-mono font-semibold uppercase tracking-wide ${sizing} ${meta.bg} ${meta.text}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${meta.dot}`} />
      {meta.label}
    </span>
  )
}
