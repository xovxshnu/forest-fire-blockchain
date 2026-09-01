// Single source of truth for "what does a risk level mean visually".
// Every component (badges, map pins, cards) imports from here instead
// of re-deciding its own colors — that's what keeps the UI consistent.

export const RISK_META = {
  low: { label: 'Low', dot: 'bg-risk-low', text: 'text-risk-low', bg: 'bg-risk-low/15', hex: '#22C55E' },
  moderate: { label: 'Moderate', dot: 'bg-risk-moderate', text: 'text-risk-moderate', bg: 'bg-risk-moderate/15', hex: '#EAB308' },
  high: { label: 'High', dot: 'bg-risk-high', text: 'text-risk-high', bg: 'bg-risk-high/15', hex: '#F97316' },
  critical: { label: 'Critical', dot: 'bg-risk-critical', text: 'text-risk-critical', bg: 'bg-risk-critical/15', hex: '#EF4444' },
  unknown: { label: 'Unknown', dot: 'bg-risk-unknown', text: 'text-risk-unknown', bg: 'bg-risk-unknown/15', hex: '#9CA3AF' },
}

// The backend/API may send "medium" (per the OpenAPI-style naming in the
// prediction endpoint) while the rest of the frontend was built around
// "moderate". Normalizing here means every component can trust that
// whatever level string it receives maps to a valid RISK_META entry,
// without every component re-implementing this mapping.
//
// Verified real forests have no live telemetry yet, so their `level` is
// absent — that is the "unknown" (grey) state, NOT "low".
export function normalizeLevel(level) {
  if (!level) return 'unknown'
  const l = String(level).toLowerCase()
  if (l === 'medium') return 'moderate'
  if (RISK_META[l]) return l
  return 'unknown'
}

export function getAlertSeverity(alert) {
  if (!alert) return null;
  const val = alert.riskLevel ?? alert.level ?? alert.severity ?? alert.alertType;
  if (val) {
    const l = String(val).toLowerCase();
    if (l === 'critical') return 'critical';
    if (l === 'high') return 'high';
    if (l === 'medium' || l === 'moderate') return 'moderate';
    if (l === 'low') return 'low';
  }
  if (alert.tier === 'emergency_alert') return 'critical';
  if (alert.tier === 'critical_prevention_alert') return 'high';
  if (alert.tier === 'prevention_notice') {
    if (alert.id === 'ALT-003' || (alert.message && alert.message.includes('Western Ghats'))) return 'moderate';
    if (alert.id === 'ALT-004' || (alert.message && alert.message.includes('Safe Zone'))) return 'low';
    return 'low';
  }
  return null;
}

export function levelFromScore(score) {
  if (score >= 0.8) return 'critical'
  if (score >= 0.6) return 'high'
  if (score >= 0.3) return 'moderate'
  return 'low'
}

export function pct(score) {
  if (score === null || score === undefined || Number.isNaN(score)) return 'Not Available'
  return `${Math.round(score * 100)}%`
}
