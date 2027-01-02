// CitizenReports — INTERNAL operator page (route /reports). It lists actual
// backend records only, never sample data, and is deliberately
// information-dense (desktop, review-oriented) unlike the public mobile
// citizen portal at /report-fire. The phone preview reuses the exact same
// CitizenFireReport component — there is only ever one citizen form.
import { useState, useEffect, useCallback, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'
import CitizenFireReport from './CitizenFireReport'
import IncidentAssignmentPanel from '../components/IncidentAssignmentPanel'
import { getCitizenReports, getCitizenReport, getCitizenReportIntelligence, analyzeCitizenReport, citizenReportImageUrl } from '../services/api'

const DEMO = import.meta.env.VITE_DEMO === '1'

const STATUSES = [
  { key: null, label: 'All' },
  { key: 'NEW', label: 'New' },
  { key: 'UNDER_REVIEW', label: 'Under Review' },
  { key: 'CORRELATED', label: 'Correlated' },
  { key: 'INCIDENT_CREATED', label: 'Incident Created' },
  { key: 'RESOLVED', label: 'Resolved' },
  { key: 'REJECTED', label: 'Rejected' },
]

function timeAgo(iso) {
  if (!iso) return 'time unknown'
  const then = new Date(iso).getTime()
  if (Number.isNaN(then)) return 'time unknown'
  const seconds = Math.max(0, Math.floor((Date.now() - then) / 1000))
  if (seconds < 60) return `${seconds} second${seconds === 1 ? '' : 's'} ago`
  const minutes = Math.floor(seconds / 60)
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`
  const days = Math.floor(hours / 24)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

export default function CitizenReports() {
  const [searchParams] = useSearchParams()
  const focusParam = searchParams.get('focus')
  const [reports, setReports] = useState([])
  const [filter, setFilter] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [selected, setSelected] = useState(null)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [intelligence, setIntelligence] = useState(null)
  const [intelLoading, setIntelLoading] = useState(false)
  const [intelError, setIntelError] = useState(null)
  const [analyzing, setAnalyzing] = useState(null)
  const [analyzeError, setAnalyzeError] = useState(null)
  const [analyzeResult, setAnalyzeResult] = useState(null)
  const focusHandledRef = useRef(false)

  const load = useCallback(async () => {
    try {
      const data = await getCitizenReports({ status: filter ?? undefined })
      setReports(Array.isArray(data) ? data : [])
      setError(null)
      return Array.isArray(data) ? data : []
    } catch (err) {
      console.error('Error loading citizen reports', err)
      setError('Could not load citizen reports. Check that the backend is running.')
      return []
    } finally {
      setLoading(false)
    }
  }, [filter])

  useEffect(() => {
    setLoading(true)
    load()
    const interval = setInterval(load, 15000)
    return () => clearInterval(interval)
  }, [load])

  // /reports?focus=<reportId> — open that report's intelligence drawer.
  useEffect(() => {
    if (!focusParam) { focusHandledRef.current = false; return }
    if (focusHandledRef.current) return
    const found = reports.find((r) => r.reportId === focusParam)
    if (found) {
      focusHandledRef.current = true
      setSelected(found)
    }
  }, [focusParam, reports])

  // Load read-only live intelligence whenever a report is opened.
  useEffect(() => {
    if (!selected) {
      setIntelligence(null)
      setIntelError(null)
      return
    }
    let mounted = true
    setIntelligence(null)
    setIntelError(null)
    setIntelLoading(true)
    getCitizenReportIntelligence(selected.reportId)
      .then((data) => { if (mounted) setIntelligence(data) })
      .catch(() => { if (mounted) setIntelError('Live intelligence temporarily unavailable.') })
      .finally(() => { if (mounted) setIntelLoading(false) })
    return () => { mounted = false }
  }, [selected?.reportId])

  const handleSelect = (report) => {
    setSelected(report)
    setAnalyzeResult(null)
    setAnalyzeError(null)
  }

  const closeDetails = () => {
    setSelected(null)
    setAnalyzeResult(null)
    setAnalyzeError(null)
  }

  // Operator action: explicitly promote a correlated citizen report through
  // the incident engine. Never triggered automatically — always a deliberate
  // review decision.
  const handleAnalyze = async (report) => {
    if (!report) return
    setAnalyzing(report.reportId)
    setAnalyzeError(null)
    setAnalyzeResult(null)
    try {
      const result = await analyzeCitizenReport(report.reportId)
      setAnalyzeResult(result)
      const freshList = await load()
      const fresh = freshList.find((r) => r.reportId === report.reportId)
      setSelected(fresh || { ...report, status: result?.status ?? report.status, incidentId: result?.incidentId })
    } catch (err) {
      console.error('Error analyzing citizen report', err)
      setAnalyzeError('Analysis could not be completed. Check the backend and try again.')
    } finally {
      setAnalyzing(null)
    }
  }

  const filtered = filter ? reports.filter((r) => r.status === filter) : reports

  return (
    <div className="space-y-5">
      <div className="cmd-card p-4 sm:p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <h1 className="font-display text-xl sm:text-2xl font-bold text-forest-text">Citizen Fire Reports</h1>
            <p className="text-sm text-forest-muted">
              Reported from the public portal at /report-fire. Verified against satellites and forests in later stages.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setPreviewOpen(true)}
            className="cmd-button-primary !px-4 !py-2.5 text-sm shrink-0"
          >
            📱 Preview Citizen Portal
          </button>
        </div>
      </div>

      {/* Status filter tabs */}
      <div className="flex flex-wrap gap-2">
        {STATUSES.map((s) => (
          <button
            key={s.key ?? 'all'}
            type="button"
            onClick={() => setFilter(s.key)}
            className={`rounded-full border px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              filter === s.key
                ? 'border-forest-primary bg-forest-primary text-white shadow-sm'
                : 'border-forest-border bg-white text-forest-text hover:bg-forest-bg'
            }`}
          >
            {s.label}
          </button>
        ))}
      </div>

      {error && (
        <div className="rounded-xl border border-risk-critical/30 bg-risk-critical/5 p-4 text-sm text-risk-critical">
          {error}
        </div>
      )}

      {!error && loading && reports.length === 0 && (
        <div className="cmd-card p-8 text-center text-sm text-forest-muted animate-pulse">
          Loading citizen reports…
        </div>
      )}

      {!error && !loading && filtered.length === 0 && (
        <div className="cmd-card p-10 text-center">
          <p className="text-3xl" aria-hidden="true">📭</p>
          <p className="mt-2 text-sm font-medium text-forest-text">
            No citizen fire reports available.
          </p>
          <p className="mt-1 text-xs text-forest-muted">
            Reports submitted on /report-fire will appear here automatically.
          </p>
        </div>
      )}

      {/* Report list */}
      {filtered.length > 0 && (
        <div className="space-y-3">
          {filtered.map((report) => (
            <button
              type="button"
              key={report.reportId}
              onClick={() => handleSelect(report)}
              className={`w-full rounded-xl border bg-white p-4 text-left shadow-sm transition-all hover:shadow-md ${
                selected && selected.reportId === report.reportId
                  ? 'border-forest-primary ring-2 ring-forest-primary/30'
                  : 'border-forest-border'
              }`}
            >
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-base font-semibold text-forest-text">
                    🔥 {report.title}
                  </p>
                  <p className="mt-0.5 font-mono text-xs text-forest-muted">{report.reportId}</p>
                  <p className="mt-1 text-xs text-forest-muted">
                    📍 {report.latitude.toFixed(3)}, {report.longitude.toFixed(3)}
                  </p>
                  <p className="mt-0.5 text-xs text-forest-muted">🕐 {timeAgo(report.reportedAt)}</p>
                </div>
                <span className="shrink-0 inline-flex items-center rounded-full bg-forest-soft px-2.5 py-1 font-mono text-[10px] font-bold uppercase tracking-wide text-forest-dark">
                  Status: {report.status}
                </span>
              </div>
            </button>
          ))}
        </div>
      )}

      {/* Detail drawer / sheet */}
      {selected && (
        <div className="fixed inset-x-0 bottom-0 z-[2000] max-h-[82vh] overflow-y-auto rounded-t-2xl border border-forest-border bg-white p-5 shadow-2xl sm:inset-x-auto sm:left-auto sm:right-4 sm:top-4 sm:bottom-4 sm:max-h-none sm:w-96 sm:rounded-none sm:rounded-l-2xl">
          <div className="mx-auto mb-3 h-1 w-10 rounded-full bg-gray-300 sm:hidden" />
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="font-mono text-[10px] uppercase tracking-wide text-forest-muted">Report {selected.reportId}</p>
              <h2 className="font-display text-lg font-bold text-forest-text">{selected.title}</h2>
            </div>
            <button
              type="button"
              onClick={closeDetails}
              className="shrink-0 rounded-lg p-1.5 text-forest-muted hover:bg-forest-bg hover:text-forest-text"
              aria-label="Close report details"
            >
              ✕
            </button>
          </div>

          <dl className="mt-4 space-y-3 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Status</dt>
              <dd className="font-mono font-bold text-forest-dark">{selected.status}</dd>
            </div>
            {selected.incidentId && (
              <div className="flex justify-between gap-3">
                <dt className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Incident</dt>
                <dd className="font-mono text-teal-700">{selected.incidentId}</dd>
              </div>
            )}
            <div className="flex justify-between gap-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Coordinates</dt>
              <dd className="text-right font-mono text-forest-text">
                {selected.latitude.toFixed(4)}, {selected.longitude.toFixed(4)}
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Reported</dt>
              <dd className="text-right text-forest-text">
                {selected.reportedAt ? new Date(selected.reportedAt).toLocaleString() : 'Not Available'}
              </dd>
            </div>
          </dl>

          <div className="mt-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Description</p>
            <p className="mt-1 text-sm text-forest-text">
              {selected.description || <span className="text-forest-muted">No description provided.</span>}
            </p>
          </div>

          <div className="mt-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Image</p>
            {selected.imageUrl ? (
              <img
                src={citizenReportImageUrl(selected)}
                alt={`Report image: ${selected.title}`}
                className="mt-2 max-h-56 w-full rounded-lg border border-forest-border object-cover"
              />
            ) : (
              <p className="mt-1 text-sm text-forest-muted">No image provided.</p>
            )}
          </div>

          {/* Operator Analyze action — explicit promotion, never automatic */}
          <div className="mt-4 rounded-lg border border-forest-border bg-forest-soft/40 p-3">
            <p className="text-xs font-semibold uppercase tracking-wide text-forest-muted">
              Live Intelligence &amp; Promotion
            </p>
            <p className="mt-1 text-[11px] leading-relaxed text-forest-muted">
              Assesses this report against the stored forest correlation, NASA FIRMS
              detections, AI forest risk and verified response resources, then promotes
              it into the incident engine when eligible. This is an explicit operator
              action — the command center never promotes automatically.
            </p>
            <button
              type="button"
              onClick={() => handleAnalyze(selected)}
              disabled={analyzing === selected.reportId}
              className="mt-2.5 w-full rounded-lg bg-teal-700 px-3 py-2 text-xs font-semibold text-white transition-colors hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-60"
            >
              {analyzing === selected.reportId ? 'Analyzing…' : DEMO ? 'Analyze (recorded sample)' : 'Analyze Against Live Systems'}
            </button>
            {analyzeError && (
              <p className="mt-2 text-[11px] text-risk-critical">{analyzeError}</p>
            )}
            {analyzeResult?.status === 'INCIDENT_CREATED' && (
              <p className="mt-2 text-[11px] font-semibold text-teal-700">
                Promoted — incident {analyzeResult.incidentId} created.
              </p>
            )}
            {analyzeResult && analyzeResult.status === 'CORRELATED' && (
              <p className="mt-2 text-[11px] font-semibold text-forest-dark">
                Correlated — this report is not eligible for automatic incident promotion.
              </p>
            )}
            {analyzeResult && !['CORRELATED', 'INCIDENT_CREATED'].includes(analyzeResult.status) && (
              <p className="mt-2 text-[11px] font-semibold text-forest-dark">
                Assessment complete · status {analyzeResult.status}.
              </p>
            )}
          </div>

          {/* Read-only live intelligence for the open report */}
          <div className="mt-4">
            <p className="text-xs font-semibold uppercase tracking-wide text-forest-muted">Assessment</p>
            {intelLoading && <p className="mt-1 text-sm text-forest-muted">Assessing against live systems…</p>}
            {intelError && <p className="mt-1 text-sm text-forest-muted">{intelError}</p>}
            {!intelLoading && intelligence && (
              <div className="mt-2 space-y-3 text-sm">
                {intelligence.evidence?.confidenceLevel && (
                  <div className="flex items-center justify-between">
                    <span className="text-forest-text">Operational Evidence</span>
                    <span
                      className="rounded-full bg-teal-700 px-2.5 py-0.5 font-mono text-[10px] font-bold uppercase text-white"
                    >
                      {intelligence.evidence.confidenceLevel}
                    </span>
                  </div>
                )}
                <div>
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Forest Correlation</p>
                  {intelligence.forestCorrelation?.nearestForest ? (
                    <p className="mt-0.5 text-forest-text">
                      <span className="font-semibold">{intelligence.forestCorrelation.nearestForest.forestName}</span>
                      {intelligence.forestCorrelation.distanceKm != null
                        ? <span className="text-forest-muted"> · {intelligence.forestCorrelation.distanceKm} km</span>
                        : null}
                      {' · '}
                      <span className="font-mono font-semibold uppercase">{intelligence.forestCorrelation.correlationLevel}</span>
                    </p>
                  ) : (
                    <p className="mt-0.5 text-forest-muted">
                      No forest within the proximity radius ({String(intelligence.forestCorrelation?.relationship ?? 'unassessed')}).
                    </p>
                  )}
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">NASA FIRMS</p>
                    {intelligence.firmsDetections?.length > 0 ? (
                      <p className="mt-0.5 font-semibold text-forest-text">
                        {intelligence.firmsDetections.length} nearby detection{intelligence.firmsDetections.length === 1 ? '' : 's'}
                      </p>
                    ) : (
                      <p className="mt-0.5 text-forest-muted">{intelligence.firmsNote ?? 'No FIRMS evidence.'}</p>
                    )}
                  </div>
                  <div>
                    <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">AI Forest Risk</p>
                    {intelligence.aiRiskLevel ? (
                      <p className="mt-0.5 font-mono font-semibold uppercase text-forest-text">
                        {intelligence.aiRiskLevel}
                        {intelligence.aiRiskScore != null
                          ? <span className="text-forest-muted normal-case"> ({Math.round(intelligence.aiRiskScore * 100)}%)</span>
                          : null}
                      </p>
                    ) : (
                      <p className="mt-0.5 text-forest-muted">{intelligence.aiNote ?? 'Unavailable'}</p>
                    )}
                  </div>
                </div>
                <div>
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">AI Image Verification</p>
                  {intelligence.imageVerification ? (
                    <>
                      <p className="mt-0.5">
                        <span
                          className="rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase text-white"
                          style={{ backgroundColor: {
                            FIRE: '#DC2626', NO_FIRE: '#16A34A', UNCERTAIN: '#D97706', UNAVAILABLE: '#64748B',
                          }[String(intelligence.imageVerification.status).toUpperCase()] ?? '#64748B' }}
                        >
                          {intelligence.imageVerification.status}
                        </span>
                        {intelligence.imageVerification.confidence != null && (
                          <span className="ml-1.5 text-forest-muted">
                            {Math.round(intelligence.imageVerification.confidence * 100)}% confidence
                          </span>
                        )}
                      </p>
                      {intelligence.imageVerification.explanation && (
                        <p className="mt-0.5 text-[11px] text-forest-muted">{intelligence.imageVerification.explanation}</p>
                      )}
                    </>
                  ) : (
                    <p className="mt-0.5 text-forest-muted">Image verification unavailable.</p>
                  )}
                </div>
                <div>
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
                    Citizen Corroboration
                    {intelligence.corroboration?.corroboratingCount != null
                      ? ` · ${intelligence.corroboration.corroboratingCount}`
                      : ''}
                  </p>
                  {intelligence.corroboration?.corroboratingCount > 0 ? (
                    <>
                      <p className="mt-0.5 text-xs text-forest-muted">
                        Within {intelligence.corroboration.corroborationRadiusKm} km /{' '}
                        {intelligence.corroboration.corroborationTimeWindowMinutes} min window.
                      </p>
                      <ul className="mt-1 space-y-0.5">
                        {intelligence.corroboration.corroboratingReports.slice(0, 4).map((cr) => (
                          <li key={cr.reportId} className="flex items-baseline justify-between gap-2 font-mono text-[10px] text-forest-text">
                            <span className="truncate">{cr.reportId}</span>
                            <span className="shrink-0 text-forest-muted">{cr.distanceKm} km · {cr.timeDifferenceMinutes} min</span>
                          </li>
                        ))}
                      </ul>
                    </>
                  ) : (
                    <p className="mt-0.5 text-forest-muted">
                      No other reports within the corroboration window.
                    </p>
                  )}
                </div>
                <div>
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Nearest Verified Resources</p>
                  {['fireStation', 'forestOffice', 'policeStation'].map((key) => {
                    const r = intelligence.resources?.[key]
                    return r ? (
                      <p key={key} className="mt-0.5 text-forest-text capitalize">
                        <span className="font-semibold">{r.name}</span>
                        <span className="text-forest-muted"> · {r.distanceKm} km</span>
                      </p>
                    ) : null
                  })}
                  {intelligence.resources && !intelligence.resources.fireStation && !intelligence.resources.forestOffice && !intelligence.resources.policeStation && (
                    <p className="mt-0.5 text-forest-muted">
                      {intelligence.resources.note ?? 'No verified response resources available.'}
                    </p>
                  )}
                </div>
                {intelligence.incidentId && (
                  <div className="rounded-lg border border-forest-border/70 bg-teal-50/40 p-2.5">
                    <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
                      Dispatch · Incident {intelligence.incidentId}
                    </p>
                    <div className="mt-1.5">
                      <IncidentAssignmentPanel incidentId={intelligence.incidentId} />
                    </div>
                  </div>
                )}
                {intelligence.timeline?.length > 0 && (
                  <div>
                    <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Timeline</p>
                    <ul className="mt-1 space-y-1">
                      {intelligence.timeline.map((step, idx) => (
                        <li key={`${step.event}-${idx}`} className="flex items-baseline justify-between gap-2 text-[11px]">
                          <span className="font-mono text-forest-text">{String(step.event).replace(/_/g, ' ')}</span>
                          <span className="shrink-0 text-forest-muted">
                            {step.at ? new Date(step.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''}
                          </span>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
                {intelligence.evidence?.disclaimer && (
                  <p className="border-t border-forest-border/50 pt-2 text-[10px] leading-relaxed text-forest-muted">
                    {intelligence.evidence.disclaimer}
                  </p>
                )}
              </div>
            )}
          </div>

          <p className="mt-4 border-t border-forest-border/60 pt-3 text-[11px] leading-relaxed text-forest-muted">
            Signals shown come from the stored forest risk, persisted NASA FIRMS detections and verified
            resource records only. Absence of a signal means it is unavailable — never that the area is safe.
          </p>
        </div>
      )}

      {/* Phone-frame portal preview — the SAME real citizen component */}
      {previewOpen && (
        <div
          className="fixed inset-0 z-[3000] flex items-center justify-center bg-forest-deep/70 p-4 backdrop-blur-sm"
          onClick={() => setPreviewOpen(false)}
        >
          <div
            className="relative w-[390px] max-w-full overflow-hidden rounded-[2.5rem] border-8 border-forest-deep bg-forest-bg shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between border-b border-forest-border/60 bg-forest-deep px-4 py-2 text-xs font-semibold text-emerald-100">
              <span>Citizen Portal Preview</span>
              <button
                type="button"
                onClick={() => setPreviewOpen(false)}
                className="rounded-md px-2 py-0.5 hover:bg-white/10"
                aria-label="Close portal preview"
              >
                ✕
              </button>
            </div>
            <div className="h-[70vh] overflow-y-auto bg-forest-bg">
              <CitizenFireReport />
            </div>
          </div>
        </div>
      )}
    </div>
  )
}