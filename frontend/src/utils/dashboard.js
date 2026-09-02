// Emergency intelligence dashboard helpers (Phase 9).
//
// Exact backend vocabulary, never renamed or "smartened": the dashboard shows
// exactly the strings the backend emits (CONFIRMED, ROAD_AT_RISK, DRY_RUN…)
// and only attaches a display tone. No prediction is ever marketed as a
// confirmed fire and no recommendation is ever labelled an official order.

export const VERDICTS = {
  CONFIRMED: { tone: 'critical', label: 'Fire Confirmed', short: 'CONFIRMED' },
  PROBABLE: { tone: 'high', label: 'Probable Fire', short: 'PROBABLE' },
  NEEDS_CONFIRMATION: { tone: 'unknown', label: 'Needs Confirmation', short: 'NEEDS_CONFIRMATION' },
  FUTURE_RISK: { tone: 'medium', label: 'Future Fire Risk Only', short: 'FUTURE_RISK' },
  NO_CURRENT_FIRE_EVIDENCE: { tone: 'low', label: 'No Current Fire Evidence', short: 'NO_CURRENT_FIRE_EVIDENCE' },
  UNAVAILABLE: { tone: 'muted', label: 'Unavailable', short: 'UNAVAILABLE' },
};

export const ROAD_RISK_META = {
  ROAD_AT_RISK: { tone: 'critical', label: 'Road at risk', short: 'ROAD_AT_RISK' },
  MONITOR: { tone: 'medium', label: 'Monitor', short: 'MONITOR' },
  NO_CURRENT_ROAD_RISK: { tone: 'low', label: 'No current road risk', short: 'NO_CURRENT_ROAD_RISK' },
  NO_ROAD_DATA: { tone: 'muted', label: 'No road data', short: 'NO_ROAD_DATA' },
};

export const RECOMMENDATION_META = {
  CLOSURE_RECOMMENDED: { tone: 'critical', label: 'Temporary closure recommended', short: 'CLOSURE_RECOMMENDED' },
  MONITOR: { tone: 'medium', label: 'Monitor', short: 'MONITOR' },
  NO_RECOMMENDATION: { tone: 'low', label: 'No recommendation', short: 'NO_RECOMMENDATION' },
};

// Tone → tailwind class metadata. Mirrors the app's RISK_META convention.
const TONES = {
  critical: { text: 'text-risk-critical', bg: 'bg-risk-critical/10', border: 'border-risk-critical/30' },
  high: { text: 'text-risk-high', bg: 'bg-risk-high/10', border: 'border-risk-high/30' },
  medium: { text: 'text-risk-medium', bg: 'bg-risk-medium/10', border: 'border-risk-medium/30' },
  low: { text: 'text-risk-low', bg: 'bg-risk-low/10', border: 'border-risk-low/30' },
  muted: { text: 'text-forest-muted', bg: 'bg-forest-soft', border: 'border-forest-border' },
  neutral: { text: 'text-forest-text', bg: 'bg-white', border: 'border-forest-border' },
};

export function toneClasses(tone) {
  return TONES[tone] || TONES.neutral;
}

export function fmtKm(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return '—';
  return `${Number(value).toFixed(2)} km`;
}

export function fmtCount(value) {
  if (value === null || value === undefined) return '—';
  return String(value);
}

export function shortHash(value) {
  if (!value) return null;
  const s = String(value);
  return s.length <= 16 ? s : `${s.slice(0, 8)}…${s.slice(-8)}`;
}

export function splitWords(value) {
  if (!value) return value;
  return String(value).replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim().toLowerCase();
}