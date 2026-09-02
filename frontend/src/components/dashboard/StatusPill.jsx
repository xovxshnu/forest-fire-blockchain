import { toneClasses } from '../../utils/dashboard'

// Renders an exact backend status string inside a themed pill. The status text
// is always the raw backend vocabulary (CONFIRMED, ROAD_AT_RISK, DRY_RUN…);
// only the colour is derived from a tone mapping.
export default function StatusPill({ status, tone = 'muted', className = '' }) {
  if (status === null || status === undefined || status === '') return null
  const t = toneClasses(tone)
  return (
    <span
      data-testid={`pill-${status}`}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono font-semibold uppercase tracking-wide text-[10px] ${t.text} ${t.bg} ${t.border} ${className}`}
    >
      {status}
    </span>
  )
}