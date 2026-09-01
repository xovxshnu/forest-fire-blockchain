import { Link } from 'react-router-dom'
import RiskBadge from './RiskBadge'
import { pct, normalizeLevel } from '../utils/risk'

// Tiny inline SVG sparkline — a seismograph-style trace of the zone's
// risk trend. Only renders when real trend data exists; no fabricated points.
function TrendTrace({ points, level }) {
  if (!Array.isArray(points) || points.length < 2) return null
  const w = 110, h = 30
  const max = Math.max(...points), min = Math.min(...points)
  const range = max - min || 1
  const coords = points
    .map((p, i) => {
      const x = (i / (points.length - 1)) * w
      const y = h - ((p - min) / range) * h
      return `${x},${y}`
    })
    .join(' ')
  const strokeColor = {
    low: '#22C55E',
    moderate: '#EAB308',
    high: '#F97316',
    critical: '#EF4444',
  }[level]

  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="opacity-90">
      <polyline points={coords} fill="none" stroke={strokeColor} strokeWidth="1.75" />
    </svg>
  )
}

export default function ZoneCard({ zone }) {
  const level = normalizeLevel(zone.level)
  return (
    <Link
      to={`/map?zone=${zone.id}`}
      className="block rounded-xl border border-forest-border bg-white p-4 hover:border-forest-primary/40 hover:bg-forest-soft/30 transition-colors"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[11px] font-mono text-forest-muted truncate">ZONE {zone.id}</p>
          <h3 className="mt-0.5 font-display font-semibold text-forest-text truncate">{zone.name ?? 'Unnamed Zone'}</h3>
          {(zone.state || zone.district) && (
            <p className="text-xs text-forest-muted truncate">
              {[zone.district, zone.state].filter(Boolean).join(', ')}
            </p>
          )}
        </div>
        <RiskBadge level={level} />
      </div>

      <div className="mt-3 flex items-end justify-between">
        <div>
          <p className="font-mono text-xl font-semibold text-forest-text">{pct(zone.riskScore)}</p>
          <p className="text-xs text-forest-muted">fire risk score</p>
        </div>
        <TrendTrace points={zone.trend} level={level} />
      </div>
    </Link>
  )
}
