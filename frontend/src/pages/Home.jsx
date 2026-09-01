import { useState, useEffect, useRef } from 'react'
import { Link } from 'react-router-dom'
import ZoneCard from '../components/ZoneCard'
import RiskBadge from '../components/RiskBadge'
import ForestMap from '../components/ForestMap'
import { normalizeLevel, getAlertSeverity } from '../utils/risk'
import * as api from '../services/api'

const SEEN_REPORTS_KEY = 'cf_seen_reports_v1'
const EVIDENCE_COLOR = { HIGH: '#059669', MEDIUM: '#D97706', LOW: '#64748B', UNKNOWN: '#64748B' }

function LoadingDashboard() {
  return (
    <div className="space-y-4 animate-pulse">
      <div className="h-10 rounded-xl border border-forest-border bg-white" />
      <div className="h-[76vh] min-h-[520px] rounded-xl border border-forest-border bg-white" />
    </div>
  )
}

// Compact top command strip — a single wrapable row of live status chips.
// Deliberately NOT a grid of KPI cards: the map is the primary interface and
// every number here comes from a real API call.
function CommandStrip({ incidentCount, monitoring, zones, alertCount, incidentState }) {
  const total = zones.length
  const counts = zones.reduce(
    (acc, z) => {
      const lvl = normalizeLevel(z.level)
      acc[lvl] = (acc[lvl] || 0) + 1
      return acc
    },
    { low: 0, moderate: 0, high: 0, critical: 0, unknown: 0 }
  )

  return (
    <div className="cmd-card px-3 py-2.5 flex flex-wrap items-center gap-x-2 gap-y-1.5">
      <span className="text-[10px] uppercase tracking-wide font-mono text-forest-muted pr-1">
        Live Status
      </span>

      {/* Active incidents — real records only */}
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold font-mono ${
          incidentState === 'unavailable'
            ? 'border-gray-300 bg-gray-100 text-gray-500'
            : incidentCount > 0
              ? 'border-amber-300 bg-amber-50 text-amber-800'
              : 'border-forest-border bg-forest-soft/40 text-forest-text'
        }`}
        title="Active incidents from correlated NASA FIRMS detections"
      >
        <span
          className={`h-2 w-2 rounded-full ${
            incidentState === 'unavailable'
              ? 'bg-gray-400'
              : incidentCount > 0
                ? 'bg-amber-500 animate-pulse'
                : 'bg-emerald-500'
          }`}
        />
        {incidentState === 'unavailable'
          ? 'INCIDENT DATA UNAVAILABLE'
          : incidentCount > 0
            ? `INCIDENT · ${incidentCount} ACTIVE`
            : 'NO ACTIVE INCIDENTS'}
      </span>

      {/* Automatic monitoring — real backend status */}
      <span
        className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold font-mono ${
          monitoring.state === 'active'
            ? 'border-emerald-200 bg-emerald-50 text-emerald-800'
            : monitoring.state === 'inactive'
              ? 'border-amber-200 bg-amber-50 text-amber-800'
              : 'border-gray-300 bg-gray-100 text-gray-500'
        }`}
      >
        <span className="relative flex h-2 w-2">
          <span
            className={`h-2 w-2 rounded-full ${
              monitoring.state === 'active'
                ? 'bg-emerald-500 animate-pulse'
                : monitoring.state === 'inactive'
                  ? 'bg-amber-500'
                  : 'bg-gray-400'
            }`}
          />
        </span>
        {monitoring.state === 'active'
          ? `AUTO MONITORING: ACTIVE${monitoring.intervalSeconds ? ` · ${monitoring.intervalSeconds}s` : ''}`
          : monitoring.state === 'inactive'
            ? 'AUTO MONITORING: INACTIVE'
            : 'MONITORING STATUS UNAVAILABLE'}
      </span>

      {/* Forest zones */}
      <span className="inline-flex items-center gap-1.5 rounded-full border border-forest-border bg-white px-2.5 py-1 text-[11px] font-semibold font-mono text-forest-text">
        🧭 {total} FORESTS
      </span>

      {/* Risk distribution as inline dots — never a card grid */}
      {total > 0 && (
        <span className="inline-flex items-center gap-2.5 rounded-full border border-forest-border bg-white px-2.5 py-1 text-[11px] font-mono text-forest-muted">
          {['critical', 'high', 'moderate', 'low', 'unknown'].map((lvl) => (
            <span key={lvl} className="inline-flex items-center gap-1" title={`${counts[lvl]} ${lvl}`}>
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: { low: '#22C55E', moderate: '#EAB308', high: '#F97316', critical: '#EF4444', unknown: '#9CA3AF' }[lvl] }}
              />
              {counts[lvl]}
            </span>
          ))}
        </span>
      )}

      {/* Alerts */}
      <span className="inline-flex items-center gap-1.5 rounded-full border border-forest-border bg-white px-2.5 py-1 text-[11px] font-semibold font-mono text-forest-text">
        🔔 {alertCount} ALERTS
      </span>

      <Link to="/map" className="ml-auto shrink-0 text-[11px] font-semibold text-forest-primary hover:text-forest-dark">
        Open Full Map →
      </Link>
    </div>
  )
}

export default function Home() {
  const [zones, setZones] = useState([])
  const [alerts, setAlerts] = useState([])
  const [blockchain, setBlockchain] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [incidentCount, setIncidentCount] = useState(null)
  const [incidentState, setIncidentState] = useState('loading')
  const [monitoring, setMonitoring] = useState({ state: 'loading', intervalSeconds: null })
  const [notifications, setNotifications] = useState([])
  const [mapFocusReport, setMapFocusReport] = useState(null)
  const seenReportsRef = useRef(new Set(JSON.parse(sessionStorage.getItem(SEEN_REPORTS_KEY) || '[]')))

  useEffect(() => {
    let mounted = true
    Promise.all([
      api.getZones(),
      api.getAlerts().catch(() => []),
      api.getBlockchainVerification().catch(() => null),
    ])
      .then(([zonesData, alertsData, bcData]) => {
        if (!mounted) return
        setZones(Array.isArray(zonesData) ? zonesData : [])
        setAlerts(Array.isArray(alertsData) ? alertsData : [])
        setBlockchain(bcData)
        setLoading(false)
      })
      .catch((err) => {
        if (!mounted) return
        console.error('Error fetching dashboard data:', err)
        setError('Failed to load dashboard data. Check that the backend is running.')
        setLoading(false)
      })
    return () => { mounted = false }
  }, [])

  // Live operational polling — real records only, with interval cleanup.
  useEffect(() => {
    let mounted = true
    const refreshIncidents = async () => {
      try {
        const data = await api.getActiveIncidents()
        if (!mounted) return
        setIncidentCount(Array.isArray(data) ? data.length : 0)
        setIncidentState('ready')
      } catch (err) {
        if (!mounted) return
        setIncidentCount(null)
        setIncidentState('unavailable')
      }
    }
    const refreshMonitoring = async () => {
      try {
        const data = await api.getMonitoringStatus()
        if (!mounted) return
        setMonitoring({
          state: data.running ? 'active' : 'inactive',
          intervalSeconds: data.interval_seconds ?? null,
        })
      } catch (err) {
        if (!mounted) return
        setMonitoring({ state: 'unavailable', intervalSeconds: null })
      }
    }
    refreshIncidents()
    refreshMonitoring()
    const interval = setInterval(() => {
      refreshIncidents()
      refreshMonitoring()
    }, 15000)
    return () => { mounted = false; clearInterval(interval) }
  }, [])

  // 14.7.3 — Live Command Center: watch for NEW citizen reports (6s poll).
  // Each brand-new report is confirmed against the read-only intelligence
  // endpoint and surfaced as a ~5s temporary notice. Already-seen IDs live in
  // sessionStorage so a refresh never re-notifies. VIEW REPORT flies the map
  // to the report's real GPS. Nothing here ever promotes an incident — that
  // stays an explicit operator action in /reports.
  useEffect(() => {
    let mounted = true
    let dismissTimers = []
    const checkReports = async () => {
      try {
        const data = await api.getCitizenReports()
        if (!mounted || !Array.isArray(data)) return
        for (const report of data) {
          if (String(report.status ?? '').toUpperCase() !== 'NEW') continue
          if (seenReportsRef.current.has(report.reportId)) continue
          seenReportsRef.current.add(report.reportId)
          const seen = Array.from(seenReportsRef.current).slice(-200)
          try { sessionStorage.setItem(SEEN_REPORTS_KEY, JSON.stringify(seen)) } catch { /* storage full */ }
          let intelligence = null
          try {
            intelligence = await api.getCitizenReportIntelligence(report.reportId)
          } catch {
            // read-only assessment unavailable — notify without a badge
          }
          if (!mounted) return
          const note = { id: `${report.reportId}-${Date.now()}`, report, intelligence }
          setNotifications((prev) => [...prev, note].slice(-3))
          const timer = setTimeout(() => {
            setNotifications((prev) => prev.filter((n) => n.id !== note.id))
          }, 5000)
          dismissTimers.push(timer)
        }
      } catch (err) {
        // Transient poll failure is silent — the next 6s tick retries.
      }
    }
    checkReports()
    const interval = setInterval(checkReports, 6000)
    return () => {
      mounted = false
      clearInterval(interval)
      dismissTimers.forEach(clearTimeout)
    }
  }, [])

  const dismissNotice = (id) => {
    setNotifications((prev) => prev.filter((n) => n.id !== id))
  }

  const focusOnReport = (report) => {
    setMapFocusReport({ ...report, _focusKey: Date.now() })
  }

  if (loading) return <LoadingDashboard />

  if (error) {
    return (
      <div className="rounded-xl border border-risk-critical/30 bg-risk-critical/5 p-6 text-risk-critical">
        {error}
      </div>
    )
  }

  return (
    <div className="space-y-4">
      {/* Map-first Command Center: compact status strip over a dominant map.
          No KPI card grid — the map is the interface. */}
      <CommandStrip
        incidentCount={incidentCount}
        incidentState={incidentState}
        monitoring={monitoring}
        zones={zones}
        alertCount={alerts.length}
      />

      <div className="relative">
        <ForestMap heightClass="h-[76vh]" minHeight={520} focusCitizenReport={mapFocusReport} />

        {/* 14.7.3 — temporary NEW-report notices (auto-dismiss ~5s). Image is
            the real uploaded photo (or "No image provided"); the badge is the
            read-only Operational Evidence assessment, never promoted here. */}
        {notifications.length > 0 && (
          <div className="absolute right-3 top-3 z-[1200] flex w-72 flex-col gap-2">
            {notifications.map(({ id, report, intelligence }) => (
              <div key={id} className="rounded-xl border border-teal-700/40 bg-white/95 backdrop-blur shadow-lg p-3 text-sm">
                <div className="flex items-start justify-between gap-2">
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
                    New Citizen Report · {report.reportId}
                  </p>
                  <button
                    type="button"
                    onClick={() => dismissNotice(id)}
                    className="shrink-0 rounded p-0.5 text-forest-muted hover:text-forest-text"
                    aria-label="Dismiss notification"
                  >
                    ✕
                  </button>
                </div>
                <p className="mt-0.5 truncate font-semibold text-forest-text">{report.title || 'Untitled report'}</p>
                {report.imageUrl ? (
                  <img
                    src={api.citizenReportImageUrl(report)}
                    alt={`Citizen report: ${report.title || ''}`}
                    className="mt-2 h-24 w-full rounded-lg border border-forest-border object-cover"
                  />
                ) : (
                  <p className="mt-2 text-xs text-forest-muted">No image provided.</p>
                )}
                {intelligence?.evidence?.confidenceLevel && (
                  <p className="mt-2 text-xs text-forest-text">
                    Operational Evidence:{' '}
                    <span
                      className="font-mono font-bold uppercase"
                      style={{ color: EVIDENCE_COLOR[String(intelligence.evidence.confidenceLevel).toUpperCase()] || EVIDENCE_COLOR.UNKNOWN }}
                    >
                      {intelligence.evidence.confidenceLevel}
                    </span>
                  </p>
                )}
                {intelligence?.imageVerification?.status && (
                  <p className="mt-1.5 text-xs text-forest-text">
                    Image verification:{' '}
                    <span
                      className="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase text-white"
                      style={{ backgroundColor: {
                        FIRE: '#DC2626', NO_FIRE: '#16A34A', UNCERTAIN: '#D97706', UNAVAILABLE: '#64748B',
                      }[String(intelligence.imageVerification.status).toUpperCase()] ?? '#64748B' }}
                      title={intelligence.imageVerification.explanation}
                    >
                      {intelligence.imageVerification.status}
                    </span>
                    {intelligence.imageVerification.confidence != null && (
                      <span className="ml-1.5 text-forest-muted">
                        {Math.round(intelligence.imageVerification.confidence * 100)}% confidence
                      </span>
                    )}
                  </p>
                )}
                <button
                  type="button"
                  onClick={() => { focusOnReport(report); dismissNotice(id) }}
                  className="mt-2.5 w-full rounded-lg bg-teal-700 px-3 py-1.5 text-xs font-semibold text-white transition-colors hover:bg-teal-800"
                >
                  VIEW REPORT
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Monitored Forests */}
        <div className="lg:col-span-2 cmd-card p-5">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="font-display font-semibold text-forest-text">Monitored Forests</h2>
            <Link to="/monitoring" className="text-xs font-semibold text-forest-primary hover:text-forest-dark">
              Control Center →
            </Link>
          </div>
          {zones.length === 0 ? (
            <p className="text-sm text-forest-muted py-8 text-center">No forest zones available.</p>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 max-h-[440px] overflow-y-auto pr-1">
              {zones.map((z) => (
                <ZoneCard key={z.id} zone={z} />
              ))}
            </div>
          )}
        </div>

        {/* Sidebar panels */}
        <div className="space-y-6">
          <div className="cmd-card p-5">
            <div className="mb-4 flex items-center justify-between">
              <h3 className="font-display font-semibold text-forest-text">Recent Alerts</h3>
              <Link to="/alerts" className="text-xs font-semibold text-forest-primary hover:text-forest-dark">
                View All
              </Link>
            </div>
            {alerts.length === 0 ? (
              <p className="text-forest-muted text-sm">No active alerts.</p>
            ) : (
              <ul className="space-y-3">
                {alerts.slice(0, 4).map((a, i) => {
                  const severity = getAlertSeverity(a);
                  return (
                    <li key={a.id ?? i} className="flex items-start gap-2.5 border-b border-forest-border/70 pb-2.5 last:border-0 last:pb-0">
                      {severity ? (
                        <RiskBadge level={severity} size="sm" />
                      ) : (
                        <span className="inline-flex items-center gap-1.5 rounded-full font-mono font-semibold uppercase tracking-wide px-2 py-0.5 text-[10px] bg-gray-100 text-gray-500 border border-gray-300">
                          ⚠️ SEVERITY UNAVAILABLE
                        </span>
                      )}
                      <span className="text-sm text-forest-text">{a.message ?? a.title ?? 'Alert'}</span>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="cmd-card p-5">
            <h3 className="font-display font-semibold text-forest-text mb-2">Blockchain Status</h3>
            {blockchain ? (
              <div className="flex items-center gap-2">
                <span className={`h-2.5 w-2.5 rounded-full ${blockchain.valid ? 'bg-risk-low' : 'bg-risk-critical'}`} />
                <p className="text-sm font-mono font-semibold text-forest-text">
                  {blockchain.valid ? 'CHAIN VERIFIED' : 'TAMPERING DETECTED'}
                </p>
              </div>
            ) : (
              <p className="text-sm text-forest-muted font-mono">Not Available</p>
            )}
            <Link to="/blockchain" className="mt-3 inline-block text-xs font-semibold text-forest-primary hover:text-forest-dark">
              View Ledger →
            </Link>
          </div>
        </div>
      </div>
    </div>
  )
}