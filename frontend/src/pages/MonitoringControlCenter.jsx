import { useState, useEffect, useCallback } from 'react';
import { getZones, getMonitoringStatus, toggleMonitoring } from '../services/api';
import RiskBadge from '../components/RiskBadge';
import { normalizeLevel } from '../utils/risk';

export default function MonitoringControlCenter() {
  const [status, setStatus] = useState(null);
  const [zones, setZones] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchData = useCallback(async () => {
    try {
      const [statusRes, zonesRes] = await Promise.all([
        getMonitoringStatus(),
        getZones(),
      ]);
      setStatus(statusRes);
      setZones(Array.isArray(zonesRes) ? zonesRes : []);
      setError(null);
    } catch (err) {
      console.error('Error fetching monitoring data', err);
      setError('Could not load monitoring status. Check that the backend is running.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchData();
    const interval = setInterval(fetchData, 10000);
    return () => clearInterval(interval);
  }, [fetchData]);

  const toggleZone = async (zoneId, enabled) => {
    try {
      await toggleMonitoring(zoneId, !enabled);
      fetchData();
    } catch (err) {
      console.error('Error toggling monitoring', err);
    }
  };

  if (loading) return <div className="cmd-card p-10 text-center text-forest-muted text-sm">Loading monitoring status…</div>;
  if (error) return <div className="rounded-xl border border-risk-critical/30 bg-risk-critical/5 p-5 text-risk-critical text-sm">{error}</div>;

  const monitoredZones = zones.filter((z) => z.monitoringEnabled);

  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-2xl sm:text-3xl font-display font-bold text-forest-text">Monitoring Control Center</h1>
        <p className="mt-1 text-forest-muted">Automatic forest monitoring status and controls.</p>
      </header>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="cmd-card p-4">
          <p className="text-forest-muted text-xs uppercase font-mono">System Status</p>
          <p className={`text-xl font-display font-bold mt-1 ${status?.running ? 'text-risk-low' : 'text-forest-muted'}`}>
            ● {status?.running ? 'ACTIVE' : 'INACTIVE'}
          </p>
        </div>
        <div className="cmd-card p-4">
          <p className="text-forest-muted text-xs uppercase font-mono">Monitoring Interval</p>
          <p className="text-xl font-display font-bold text-forest-text mt-1">
            {status?.interval_seconds ? `${status.interval_seconds}s` : 'Not Available'}
          </p>
        </div>
        <div className="cmd-card p-4">
          <p className="text-forest-muted text-xs uppercase font-mono">Monitored Zones</p>
          <p className="text-xl font-display font-bold text-forest-text mt-1">
            {status?.monitored_zone_count ?? monitoredZones.length}
          </p>
        </div>
        <div className="cmd-card p-4">
          <p className="text-forest-muted text-xs uppercase font-mono">Last Scan</p>
          <p className="text-xl font-display font-bold text-forest-text mt-1">
            {status?.last_scan_at ? new Date(status.last_scan_at).toLocaleTimeString() : 'Not Available'}
          </p>
        </div>
      </div>

      <div className="cmd-card p-5">
        <h2 className="font-display font-semibold text-forest-text mb-4">Active Monitored Forests</h2>
        {monitoredZones.length === 0 ? (
          <p className="text-sm text-forest-muted text-center py-6">No forests are currently under active monitoring.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead>
                <tr className="border-b border-forest-border text-forest-muted">
                  <th className="pb-2 font-medium">Zone</th>
                  <th className="pb-2 font-medium">Risk Level</th>
                  <th className="pb-2 font-medium">Monitoring</th>
                </tr>
              </thead>
              <tbody>
                {monitoredZones.map((z) => (
                  <tr key={z.id} className="border-b border-forest-border/60 last:border-0">
                    <td className="py-2.5 text-forest-text font-medium">{z.name}</td>
                    <td className="py-2.5"><RiskBadge level={normalizeLevel(z.level)} size="sm" /></td>
                    <td className="py-2.5">
                      <button onClick={() => toggleZone(z.id, z.monitoringEnabled)} className="text-risk-high hover:underline font-semibold">
                        Disable
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
