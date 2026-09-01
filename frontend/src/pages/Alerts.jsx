import { useState, useEffect } from 'react';
import { Link } from 'react-router-dom';
import { getAlerts } from '../services/api';
import RiskBadge from '../components/RiskBadge';
import { normalizeLevel, getAlertSeverity } from '../utils/risk';

const SEVERITY_ORDER = { critical: 0, high: 1, moderate: 2, low: 3 };

export default function Alerts() {
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  useEffect(() => {
    getAlerts()
      .then((data) => setAlerts(Array.isArray(data) ? data : []))
      .catch((err) => {
        console.error('Error fetching alerts', err);
        setError('Could not load alerts. Check that the backend is running.');
      })
      .finally(() => setLoading(false));
  }, []);

  const sorted = [...alerts].sort((a, b) => {
    const la = getAlertSeverity(a);
    const lb = getAlertSeverity(b);
    return (SEVERITY_ORDER[la] ?? 4) - (SEVERITY_ORDER[lb] ?? 4);
  });

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl sm:text-3xl font-display font-bold text-forest-text">Alert Center</h1>
        <p className="mt-1 text-forest-muted">All active fire-risk alerts, most severe first.</p>
      </header>

      {loading && <div className="cmd-card p-10 text-center text-forest-muted text-sm">Loading alerts…</div>}

      {!loading && error && (
        <div className="rounded-xl border border-risk-critical/30 bg-risk-critical/5 p-5 text-risk-critical text-sm">{error}</div>
      )}

      {!loading && !error && sorted.length === 0 && (
        <div className="cmd-card p-10 text-center text-forest-muted text-sm">No active alerts.</div>
      )}

      {!loading && !error && sorted.length > 0 && (
        <div className="space-y-3">
          {sorted.map((alert, i) => {
            const level = getAlertSeverity(alert);
            return (
              <div key={alert.id ?? i} className="cmd-card p-4 sm:p-5">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="flex items-center gap-2.5">
                    {level ? (
                      <RiskBadge level={level} />
                    ) : (
                      <span className="inline-flex items-center gap-1.5 rounded-full font-mono font-semibold uppercase tracking-wide px-2.5 py-1 text-xs bg-gray-100 text-gray-500 border border-gray-300">
                        ⚠️ SEVERITY UNAVAILABLE
                      </span>
                    )}
                    {alert.zoneName && (
                      <span className="text-sm font-semibold text-forest-text">{alert.zoneName}</span>
                    )}
                  </div>
                  {alert.timestamp && (
                    <span className="text-xs text-forest-muted font-mono">{new Date(alert.timestamp).toLocaleString()}</span>
                  )}
                </div>
                {(alert.title) && <h3 className="mt-2 font-semibold text-forest-text">{alert.title}</h3>}
                <p className="text-sm text-forest-muted mt-1">{alert.message ?? 'No further detail provided.'}</p>
                <div className="flex flex-wrap gap-4 mt-3 text-xs font-semibold">
                  {alert.zoneId && (
                    <Link to={`/map?zone=${alert.zoneId}`} className="text-forest-primary hover:text-forest-dark">
                      View Forest →
                    </Link>
                  )}
                  {alert.blockchainRecordId && (
                    <Link to={`/blockchain?record=${alert.blockchainRecordId}`} className="text-forest-primary hover:text-forest-dark">
                      View Blockchain Record →
                    </Link>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
