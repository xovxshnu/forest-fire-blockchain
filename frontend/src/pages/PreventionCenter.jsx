import { useState, useEffect } from 'react';
import { getZones, getPreventionRecommendation } from '../services/api';
import RiskBadge from '../components/RiskBadge';
import { normalizeLevel } from '../utils/risk';

const PRIORITY_STYLES = {
  critical: { label: 'High Priority', border: 'border-risk-critical/30', bg: 'bg-risk-critical/5', text: 'text-risk-critical' },
  high: { label: 'High Priority', border: 'border-risk-critical/30', bg: 'bg-risk-critical/5', text: 'text-risk-critical' },
  moderate: { label: 'Medium Priority', border: 'border-risk-moderate/30', bg: 'bg-risk-moderate/5', text: 'text-risk-moderate' },
  low: { label: 'Low Priority', border: 'border-risk-low/30', bg: 'bg-risk-low/5', text: 'text-risk-low' },
  unknown: { label: 'Risk Data Pending', border: 'border-gray-300/50', bg: 'bg-gray-100/60', text: 'text-gray-500' },
};

export default function PreventionCenter() {
  const [zones, setZones] = useState([]);
  const [selectedZone, setSelectedZone] = useState('');
  const [recommendation, setRecommendation] = useState(null);
  const [loading, setLoading] = useState({ zones: true, rec: false });
  const [error, setError] = useState(null);

  useEffect(() => {
    getZones()
      .then((data) => setZones(Array.isArray(data) ? data : []))
      .catch((err) => console.error('Failed to load zones', err))
      .finally(() => setLoading((p) => ({ ...p, zones: false })));
  }, []);

  useEffect(() => {
    if (!selectedZone) {
      setRecommendation(null);
      return;
    }
    setLoading((p) => ({ ...p, rec: true }));
    setError(null);
    getPreventionRecommendation(selectedZone)
      .then(setRecommendation)
      .catch((err) => {
        console.error(err);
        setError('Could not load prevention recommendations for this zone.');
        setRecommendation(null);
      })
      .finally(() => setLoading((p) => ({ ...p, rec: false })));
  }, [selectedZone]);

  const zone = zones.find((z) => z.id === selectedZone);
  // Use the recommendation's priority when available; otherwise fall back to
  // the zone level. Verified real forests report "unknown" (no telemetry yet).
  const priority = normalizeLevel(recommendation?.prevention_priority ?? zone?.level ?? 'unknown');
  const style = PRIORITY_STYLES[priority] ?? PRIORITY_STYLES.low;
  const actions = Array.isArray(recommendation?.recommended) ? recommendation.recommended : [];

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl sm:text-3xl font-display font-bold text-forest-text">Prevention Center</h1>
        <p className="mt-1 text-forest-muted">Risk-aware prevention guidance for each monitored forest zone.</p>
      </header>

      <div className="cmd-card p-5">
        <label className="block text-xs font-mono text-forest-muted uppercase mb-2">Select a forest zone</label>
        <select
          value={selectedZone}
          onChange={(e) => setSelectedZone(e.target.value)}
          disabled={loading.zones}
          className="w-full sm:w-96 p-3 rounded-lg border border-forest-border bg-forest-bg text-forest-text focus:outline-none focus:ring-2 focus:ring-forest-primary/40"
        >
          <option value="">{loading.zones ? 'Loading zones…' : 'Choose a zone…'}</option>
          {zones.map((z) => (
            <option key={z.id} value={z.id}>{z.name}</option>
          ))}
        </select>
      </div>

      {!selectedZone && (
        <div className="cmd-card p-10 text-center text-forest-muted text-sm">
          Select a forest zone above to view its prevention recommendations.
        </div>
      )}

      {selectedZone && loading.rec && (
        <div className="cmd-card p-10 text-center text-forest-muted text-sm">Loading recommendations…</div>
      )}

      {selectedZone && error && (
        <div className="rounded-xl border border-risk-critical/30 bg-risk-critical/5 p-5 text-risk-critical text-sm">{error}</div>
      )}

      {selectedZone && !loading.rec && !error && recommendation && (
        <div className={`cmd-card p-6 border ${style.border} ${style.bg}`}>
          <div className="flex items-center justify-between mb-4">
            <div>
              <p className={`text-xs font-mono font-bold uppercase tracking-wide ${style.text}`}>{style.label}</p>
              <h2 className="text-lg font-display font-semibold text-forest-text">{zone?.name}</h2>
            </div>
            <RiskBadge level={priority} />
          </div>

          {actions.length === 0 ? (
            <p className="text-sm text-forest-muted">No specific recommendations available for this zone.</p>
          ) : (
            <ul className="space-y-2.5">
              {actions.map((act, i) => (
                <li key={i} className="flex gap-3 text-sm text-forest-text bg-white/70 rounded-lg p-3 border border-forest-border/60">
                  <span className={`font-bold ${style.text}`}>▹</span>
                  {act}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
