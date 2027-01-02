import { useCallback, useEffect, useMemo, useState } from 'react'
import SectionCard from '../components/dashboard/SectionCard'
import Workflow from '../components/dashboard/Workflow'
import StatusPill from '../components/dashboard/StatusPill'
import IncidentCard from '../components/dashboard/IncidentCard'
import EvidenceCard from '../components/dashboard/EvidenceCard'
import SpreadResultView from '../components/dashboard/SpreadResultView'
import GeofenceCard from '../components/dashboard/GeofenceCard'
import SmsCard from '../components/dashboard/SmsCard'
import DispatchCard from '../components/dashboard/DispatchCard'
import RoadRiskCard from '../components/dashboard/RoadRiskCard'
import BlockchainCard from '../components/dashboard/BlockchainCard'
import IncidentTimelineCard from '../components/dashboard/IncidentTimelineCard'
import DashboardMap from '../components/dashboard/DashboardMap'
import {
  getCitizenReports,
  getFires,
  getActiveIncidents,
  getCitizenReportImageVerification,
  getFirmsActiveFires,
  confirmFire,
  predictSpread,
  evaluateGeofence,
  sendSmsNotify,
  createDispatch,
  evaluateRoadRisk,
  getBlockchainVerify,
  getBlockchainRecords,
  getEthereumCapability,
  runIncidentIntelligence,
} from '../services/api'

// Straight-line reference for incident→resource / fire→forest is handled by the
// live map pages. This dashboard renders only geometry a backend response
// actually supplied (selected source point + spread danger-zone polygon).

const DEMO = import.meta.env.VITE_DEMO === '1'
const EMPTY = { loading: false, error: null, data: null }

const VEGETATION_OPTIONS = ['', 'Dry', 'Very Dry', 'Moderate', 'Moist']

function RunButton({ onClick, loading, disabled, label }) {
  return (
    <button
      onClick={onClick}
      disabled={loading || disabled}
      className="rounded-lg bg-forest-primary px-2.5 py-1 text-[11px] font-semibold text-white transition-colors hover:bg-forest-dark disabled:cursor-not-allowed disabled:opacity-50"
    >
      {loading ? 'Running…' : label}
    </button>
  )
}

function Section({ title, tagline, state, action, children, unavailable, status }) {
  return (
    <SectionCard
      title={title}
      tagline={tagline}
      status={status}
      loading={state?.loading}
      error={state?.error}
      unavailable={unavailable}
      action={action}
    >
      {children}
    </SectionCard>
  )
}

export default function EmergencyIntelligence() {
  // ---- Source selection -----------------------------------------------------
  const [sourceLists, setSourceLists] = useState({ reports: [], fires: [], incidents: [] })
  const [sourceListsLoading, setSourceListsLoading] = useState(true)
  const [sourceListsError, setSourceListsError] = useState(null)
  const [sourceKind, setSourceKind] = useState('report')
  const [selected, setSelected] = useState(null)

  // ---- Pipeline per-step state ---------------------------------------------
  const [imageVerification, setImageVerification] = useState(EMPTY)
  const [satelliteList, setSatelliteList] = useState(EMPTY)
  const [confirmation, setConfirmation] = useState(EMPTY)
  const [spread, setSpread] = useState(EMPTY)
  const [geofence, setGeofence] = useState(EMPTY)
  const [sms, setSms] = useState(EMPTY)
  const [dispatch, setDispatch] = useState(EMPTY)
  const [roadRisk, setRoadRisk] = useState(EMPTY)
  const [blockchain, setBlockchain] = useState(EMPTY)
  const [workflow, setWorkflow] = useState(EMPTY)

  // ---- End-to-end workflow explicit-action flags (all off by default) ------
  const [workflowFlags, setWorkflowFlags] = useState({
    promoteIncident: false,
    requestSms: false,
    recordBlockchain: false,
  })

  // ---- Spread form ----------------------------------------------------------
  const [spreadForm, setSpreadForm] = useState({
    elapsedHours: '',
    windSpeedKmh: '',
    windDirectionFromDegrees: '',
    vegetation: '',
  })

  // ---- Road data mode -------------------------------------------------------
  const [roadMode, setRoadMode] = useState('demo')

  useEffect(() => {
    let mounted = true
    setSourceListsLoading(true)
    Promise.allSettled([getCitizenReports({ limit: 50 }), getFires({ limit: 50 }), getActiveIncidents({ limit: 50 })])
      .then(([rA, rB, rC]) => {
        if (!mounted) return
        const pick = (r) => (r.status === 'fulfilled' && Array.isArray(r.value) ? r.value : [])
        setSourceLists({ reports: pick(rA), fires: pick(rB), incidents: pick(rC) })
        setSourceListsError(null)
      })
      .catch(() => {
        if (mounted) setSourceListsError('Live source lists are temporarily unavailable.')
      })
      .finally(() => {
        if (mounted) setSourceListsLoading(false)
      })
    return () => {
      mounted = false
    }
  }, [])

  const sourceCtx = useMemo(() => {
    if (!selected) return null
    const kind = sourceKind
    if (kind === 'report') {
      return {
        kind,
        reportId: selected.reportId,
        title: selected.title,
        lat: selected.latitude,
        lng: selected.longitude,
        eventTime: selected.reportedAt || null,
        fireId: null,
        incidentId: null,
      }
    }
    if (kind === 'fire') {
      return {
        kind,
        reportId: null,
        title: `Satellite fire ${selected.fireId}`,
        lat: selected.latitude,
        lng: selected.longitude,
        eventTime: selected.detectedAt || selected.createdAt || null,
        fireId: selected.fireId,
        incidentId: null,
      }
    }
    return {
      kind,
      reportId: null,
      title: `Incident ${selected.incidentId}`,
      lat: selected.latitude,
      lng: selected.longitude,
      eventTime: selected.satelliteDetectedAt || selected.createdAt || null,
      fireId: selected.fireId,
      incidentId: selected.incidentId,
    }
  }, [selected, sourceKind])

  const eventTime = sourceCtx && sourceCtx.eventTime ? sourceCtx.eventTime : new Date().toISOString()
  const dangerPolygon = spread.data?.dangerZonePolygon || null

  const runImageVerification = useCallback(async () => {
    if (!sourceCtx || !sourceCtx.reportId) {
      setImageVerification({ loading: false, error: null, data: null })
      return
    }
    setImageVerification({ loading: true, error: null, data: null })
    try {
      const data = await getCitizenReportImageVerification(sourceCtx.reportId)
      setImageVerification({ loading: false, error: null, data })
    } catch (err) {
      setImageVerification({ loading: false, error: `CNN verification unavailable: ${err.message}`, data: null })
    }
  }, [sourceCtx])

  const runSatelliteList = useCallback(async () => {
    if (!sourceCtx) return
    setSatelliteList({ loading: true, error: null, data: null })
    try {
      const data = await getFirmsActiveFires({
        lat: sourceCtx.lat,
        lng: sourceCtx.lng,
        radiusKm: 25,
        days: 2,
      })
      setSatelliteList({ loading: false, error: null, data })
    } catch (err) {
      setSatelliteList({ loading: false, error: `Satellite detections unavailable: ${err.message}`, data: null })
    }
  }, [sourceCtx])

  const runConfirmation = useCallback(async () => {
    if (!sourceCtx) {
      setConfirmation({ loading: false, error: 'Select a source in REPORT first.', data: null })
      return
    }
    setConfirmation({ loading: true, error: null, data: null })
    const payload = {
      latitude: sourceCtx.lat,
      longitude: sourceCtx.lng,
      eventTime,
      useLiveFirms: true,
      satelliteRadiusKm: 25,
      freshnessHours: 6,
      satelliteMaxAgeHours: 48,
    }
    if (imageVerification.data && imageVerification.data.status) {
      payload.cnnResult = imageVerification.data
    }
    try {
      const data = await confirmFire(payload)
      setConfirmation({ loading: false, error: null, data })
    } catch (err) {
      setConfirmation({ loading: false, error: `Confirmation unavailable: ${err.message}`, data: null })
    }
  }, [sourceCtx, eventTime, imageVerification.data])

  const runSpread = useCallback(async () => {
    if (!sourceCtx) {
      setSpread({ loading: false, error: 'Select a source in REPORT first.', data: null })
      return
    }
    setSpread({ loading: true, error: null, data: null })
    const payload = { latitude: sourceCtx.lat, longitude: sourceCtx.lng }
    if (spreadForm.elapsedHours) payload.elapsedHours = Number(spreadForm.elapsedHours)
    if (spreadForm.windSpeedKmh) payload.windSpeedKmh = Number(spreadForm.windSpeedKmh)
    if (spreadForm.windDirectionFromDegrees) payload.windDirectionFromDegrees = Number(spreadForm.windDirectionFromDegrees)
    if (spreadForm.vegetation) payload.vegetation = spreadForm.vegetation
    try {
      const data = await predictSpread(payload)
      setSpread({ loading: false, error: null, data })
    } catch (err) {
      setSpread({ loading: false, error: `Spread prediction unavailable: ${err.message}`, data: null })
    }
  }, [sourceCtx, spreadForm])

  const runGeofence = useCallback(async () => {
    if (!dangerPolygon) {
      setGeofence({ loading: false, error: 'Run PREDICT SPREAD first to produce a danger-zone polygon.', data: null })
      return
    }
    setGeofence({ loading: true, error: null, data: null })
    const payload = { dangerZonePolygon: dangerPolygon }
    if (sourceCtx?.fireId) payload.fireId = sourceCtx.fireId
    if (sourceCtx?.incidentId) payload.incidentId = sourceCtx.incidentId
    try {
      const data = await evaluateGeofence(payload)
      setGeofence({ loading: false, error: null, data })
    } catch (err) {
      setGeofence({ loading: false, error: `Geofence evaluation unavailable: ${err.message}`, data: null })
    }
  }, [dangerPolygon, sourceCtx])

  const runSms = useCallback(async () => {
    if (!dangerPolygon) {
      setSms({ loading: false, error: 'Run PREDICT SPREAD first to produce a danger-zone polygon.', data: null })
      return
    }
    setSms({ loading: true, error: null, data: null })
    const payload = { dangerZonePolygon: dangerPolygon }
    if (sourceCtx?.fireId) payload.fireId = sourceCtx.fireId
    if (sourceCtx?.incidentId) payload.incidentId = sourceCtx.incidentId
    try {
      const data = await sendSmsNotify(payload)
      setSms({ loading: false, error: null, data })
    } catch (err) {
      setSms({ loading: false, error: `SMS evaluation unavailable: ${err.message}`, data: null })
    }
  }, [dangerPolygon, sourceCtx])

  const runDispatch = useCallback(async () => {
    const payload = {}
    if (sourceCtx?.fireId) payload.fireId = sourceCtx.fireId
    else if (sourceCtx?.incidentId) payload.incidentId = sourceCtx.incidentId
    if (!payload.fireId && !payload.incidentId) {
      setDispatch({ loading: false, error: 'Dispatch needs a fire or incident reference from REPORT.', data: null })
      return
    }
    setDispatch({ loading: true, error: null, data: null })
    try {
      const data = await createDispatch(payload)
      setDispatch({ loading: false, error: null, data })
    } catch (err) {
      setDispatch({ loading: false, error: `Dispatch decision unavailable: ${err.message}`, data: null })
    }
  }, [sourceCtx])

  const runRoadRisk = useCallback(async () => {
    if (!dangerPolygon) {
      setRoadRisk({ loading: false, error: 'Run PREDICT SPREAD first to produce a danger-zone polygon.', data: null })
      return
    }
    setRoadRisk({ loading: true, error: null, data: null })
    const payload = { dangerZonePolygon: dangerPolygon }
    if (sourceCtx?.fireId) payload.fireId = sourceCtx.fireId
    if (sourceCtx?.incidentId) payload.incidentId = sourceCtx.incidentId
    if (confirmation.data?.verdict) payload.confirmationVerdict = confirmation.data.verdict
    if (roadMode === 'demo') payload.roadDataReference = 'demo'
    try {
      const data = await evaluateRoadRisk(payload)
      setRoadRisk({ loading: false, error: null, data })
    } catch (err) {
      setRoadRisk({ loading: false, error: `Road-risk evaluation unavailable: ${err.message}`, data: null })
    }
  }, [dangerPolygon, sourceCtx, confirmation.data, roadMode])

  const runBlockchain = useCallback(async () => {
    setBlockchain({ loading: true, error: null, data: null })
    const [verify, records, capability] = await Promise.allSettled([
      getBlockchainVerify(),
      getBlockchainRecords(),
      getEthereumCapability(),
    ])
    const data = {
      verification: verify.status === 'fulfilled' ? verify.value : null,
      records: records.status === 'fulfilled' && Array.isArray(records.value) ? records.value : [],
      capability: capability.status === 'fulfilled' ? capability.value : null,
    }
    const failed = [verify, records, capability].filter((r) => r.status === 'rejected').length
    setBlockchain({
      loading: false,
      error: failed > 0 ? `Some blockchain evidence was unavailable (${failed} call(s) failed).` : null,
      data,
    })
  }, [])

  const runWorkflow = useCallback(async () => {
    if (!sourceCtx) {
      setWorkflow({ loading: false, error: 'Select a source in INCIDENT first.', data: null })
      return
    }
    setWorkflow({ loading: true, error: null, data: null })
    const payload = {
      promoteIncident: workflowFlags.promoteIncident,
      requestSms: workflowFlags.requestSms,
      recordBlockchain: workflowFlags.recordBlockchain,
    }
    if (sourceCtx.reportId) payload.citizenReportId = sourceCtx.reportId
    if (sourceCtx.fireId) payload.fireId = sourceCtx.fireId
    if (sourceCtx.incidentId) payload.incidentId = sourceCtx.incidentId
    if (spreadForm.elapsedHours) payload.elapsedHours = Number(spreadForm.elapsedHours)
    if (spreadForm.windSpeedKmh) payload.windSpeedKmh = Number(spreadForm.windSpeedKmh)
    if (spreadForm.windDirectionFromDegrees) payload.windDirectionFromDegrees = Number(spreadForm.windDirectionFromDegrees)
    if (spreadForm.vegetation) payload.vegetation = spreadForm.vegetation
    if (roadMode === 'demo') payload.roadDataReference = 'demo'
    try {
      const data = await runIncidentIntelligence(payload)
      setWorkflow({ loading: false, error: null, data })

      // Map every honest section into the existing per-step states so the
      // dashboard stays coherent even when some subsystem was unavailable.
      const sectionState = (section, fallbackError) =>
        section && section.status === 'ok'
          ? { loading: false, error: null, data: section.result }
          : { loading: false, error: section?.error || fallbackError, data: null }
      setImageVerification(sectionState(data.imageEvidence, 'Image evidence unavailable.'))
      setSatelliteList(sectionState(data.satelliteEvidence, 'Satellite evidence unavailable.'))
      setConfirmation(sectionState(data.confirmation, 'Confirmation unavailable.'))
      setSpread(sectionState(data.spread, 'Spread prediction unavailable.'))
      setGeofence(sectionState(data.geofence, 'Geofence evaluation unavailable.'))
      setSms(
        data.sms && data.sms.status === 'not_run'
          ? { loading: false, error: data.sms.error, data: null }
          : sectionState(data.sms, 'SMS evaluation unavailable.')
      )
      setDispatch(sectionState(data.responder, 'Dispatch decision unavailable.'))
      setRoadRisk(sectionState(data.roadRisk, 'Road-risk evaluation unavailable.'))
      setBlockchain({
        loading: false,
        error: data.blockchain && data.blockchain.status === 'ok' ? null : (data.blockchain && data.blockchain.error) || 'Blockchain evidence unavailable.',
        data: data.blockchain && data.blockchain.status === 'ok'
          ? {
              verification: data.blockchain.result?.verification || null,
              records: [],
              capability: data.blockchain.result?.capability || null,
              recorded: data.blockchain.result?.recorded || false,
              duplicate: data.blockchain.result?.duplicate || false,
            }
          : null,
      })
    } catch (err) {
      setWorkflow({ loading: false, error: `Workflow failed: ${err.message}`, data: null })
    }
  }, [sourceCtx, spreadForm, roadMode, workflowFlags])

  const workflowSteps = useMemo(() => {
    const step = (id, ordinal, label, status) => ({ id, ordinal, label, status })
    const doneIf = (state) => (state && state.data ? 'done' : 'idle')
    const statusIf = (state, runningStatus = 'running') => (state?.loading ? runningStatus : state?.error ? 'error' : doneIf(state))
    return [
      step('report', '01', 'report', selected ? 'done' : 'idle'),
      step('verify', '02', 'verify', sourceCtx?.reportId ? statusIf(imageVerification) : 'unavailable'),
      step('confirm', '03', 'confirm', statusIf(confirmation)),
      step('spread', '04', 'predict spread', statusIf(spread)),
      step('geofence', '05', 'geofence', statusIf(geofence)),
      step('sms', '06', 'sms dry run', statusIf(sms)),
      step('responder', '07', 'responder', statusIf(dispatch)),
      step('road-risk', '08', 'road risk', statusIf(roadRisk)),
      step('blockchain', '09', 'blockchain verify', statusIf(blockchain)),
      step('timeline', '10', 'incident timeline', workflow.data ? 'done' : 'idle'),
    ]
  }, [selected, sourceCtx, imageVerification, confirmation, spread, geofence, sms, dispatch, roadRisk, blockchain, workflow.data])

  const firsEvidence = confirmation.data?.satellite || null

  const setField = (field) => (e) => setSpreadForm((f) => ({ ...f, [field]: e.target.value }))

  return (
    <div data-testid="intelligence-dashboard" className="space-y-6">
      <header className="mb-6 rounded-2xl border border-forest-border bg-white p-4 shadow-sm sm:p-5">
        <h2 className="font-display text-lg font-semibold text-forest-text sm:text-xl">Emergency Intelligence Dashboard</h2>
        <p className="mt-1 text-xs text-forest-muted sm:text-sm">
          {DEMO
            ? 'Demo: the results below are recorded from the real backend for the sample citizen report. Nothing is sent or dispatched, and the ledger check runs in your browser.'
            : 'End-to-end demonstration of the live backend pipeline. Every value below is returned by a real API; predictions are never shown as confirmed fires, recommendations never as official orders.'}
        </p>
        <div className="mt-3">
          <Workflow steps={workflowSteps} />
        </div>
      </header>

      {/* 0 · End-to-end orchestration */}
      <Section
        title="0 · Run end-to-end workflow"
        tagline="one request orchestrates every existing subsystem (partial success kept)"
        state={workflow}
        status={workflow.data ? <StatusPill status={'run ' + workflow.data.runId.slice(0, 6)} tone="low" /> : null}
        action={<RunButton onClick={runWorkflow} loading={workflow.loading} disabled={!sourceCtx} label="Run full workflow" />}
        unavailable={!sourceCtx ? 'Select a source in INCIDENT first — the workflow starts from an existing fire, incident, or citizen report.' : null}
      >
        <div className="space-y-3">
          <p className="text-sm text-forest-muted">
            Runs image (CNN), live NASA FIRMS, temporal risk (BiLSTM), confirmation-policy-v1, spread,
            geofence, SMS, responder dispatch, road-risk and blockchain integrity against the selected
            reference in one documented run with an ordered operational timeline.
          </p>
          <div className="flex flex-wrap items-center gap-4">
            <label className="flex items-center gap-1.5 text-xs text-forest-muted">
              <input
                type="checkbox"
                data-testid="flag-promote"
                checked={workflowFlags.promoteIncident}
                onChange={() => setWorkflowFlags((f) => ({ ...f, promoteIncident: !f.promoteIncident }))}
              />
              promote incident (explicit)
            </label>
            <label className="flex items-center gap-1.5 text-xs text-forest-muted">
              <input
                type="checkbox"
                data-testid="flag-sms"
                checked={workflowFlags.requestSms}
                onChange={() => setWorkflowFlags((f) => ({ ...f, requestSms: !f.requestSms }))}
              />
              request SMS (still dry-run)
            </label>
            <label className="flex items-center gap-1.5 text-xs text-forest-muted">
              <input
                type="checkbox"
                data-testid="flag-blockchain"
                checked={workflowFlags.recordBlockchain}
                onChange={() => setWorkflowFlags((f) => ({ ...f, recordBlockchain: !f.recordBlockchain }))}
              />
              record blockchain evidence (explicit)
            </label>
          </div>
          {workflow.data && workflow.data.warnings?.length > 0 && (
            <div data-testid="workflow-warnings" className="rounded-lg border border-risk-medium/40 bg-risk-medium/5 p-3 text-xs text-risk-medium">
              {workflow.data.warnings.map((w, i) => (
                <p key={i}>{w}</p>
              ))}
            </div>
          )}
          {workflow.data && (
            <p className="text-xs text-forest-muted">{workflow.data.notice}</p>
          )}
        </div>
      </Section>

      {/* 1 + 2 + 3: REPORT / VERIFY / CONFIRM / AI-EVIDENCE */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <Section
            title="1 · Incident"
            tagline="source context"
            state={null}
            unavailable={sourceListsLoading ? null : null}
            status={selected ? <StatusPill status={'selected'} tone="low" /> : null}
          >
            {sourceListsLoading ? (
              <div className="rounded-lg border border-forest-border bg-forest-soft/40 p-4 text-sm text-forest-muted">Loading live sources…</div>
            ) : sourceListsError ? (
              <div data-testid="step-error" className="rounded-lg border border-risk-critical/30 bg-risk-critical/5 p-3 text-sm text-risk-critical">{sourceListsError}</div>
            ) : (
              <div className="space-y-3">
                <div className="flex flex-wrap gap-1.5">
                  {[
                    ['report', 'Citizen report'],
                    ['fire', 'Satellite fire'],
                    ['incident', 'Active incident'],
                  ].map(([key, label]) => (
                    <button
                      key={key}
                      onClick={() => { setSourceKind(key); setSelected(null) }}
                      className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                        sourceKind === key
                          ? 'border-forest-primary bg-forest-primary text-white'
                          : 'border-forest-border bg-white text-forest-text hover:bg-forest-soft/40'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <select
                  aria-label="Select source"
                  value={selected ? selected[sourceKind === 'report' ? 'reportId' : sourceKind === 'fire' ? 'fireId' : 'incidentId'] || '' : ''}
                  onChange={(e) => {
                    const id = e.target.value
                    const list = sourceLists[sourceKind === 'report' ? 'reports' : sourceKind === 'fire' ? 'fires' : 'incidents']
                    setSelected(list.find((item) => item[sourceKind === 'report' ? 'reportId' : sourceKind === 'fire' ? 'fireId' : 'incidentId'] === id) || null)
                  }}
                  className="w-full rounded-lg border border-forest-border bg-white px-2.5 py-2 text-sm text-forest-text"
                >
                  <option value="">Choose a source…</option>
                  {sourceLists[sourceKind === 'report' ? 'reports' : sourceKind === 'fire' ? 'fires' : 'incidents'].map((item) => {
                    const id = item[sourceKind === 'report' ? 'reportId' : sourceKind === 'fire' ? 'fireId' : 'incidentId']
                    const name = item.title || item.forestName || `ID ${id}`
                    const label = `${name} (${id})`
                    return <option key={id} value={id}>{label}</option>
                  })}
                </select>
                <IncidentCard
                  source={selected ? { ...selected, kind: sourceKind } : null}
                  loading={false}
                  error={null}
                />
              </div>
            )}
          </Section>

          <Section
            title="2 · Verify"
            tagline="CNN image verification + satellite detections"
            state={null}
            status={imageVerification.data?.status ? <StatusPill status={'verified'} tone="low" /> : null}
            action={
              sourceCtx?.reportId ? (
                <RunButton onClick={runImageVerification} loading={imageVerification.loading} label="Verify image (CNN)" />
              ) : null
            }
            unavailable={!sourceCtx?.reportId ? 'CNN image verification requires a citizen report with an image — show satellite evidence instead.' : null}
          >
            {imageVerification.data && (
              <div data-testid="cnn-result" className="rounded-lg border border-forest-border bg-white p-3 text-sm text-forest-text">
                <p>CNN status <span className="font-semibold">{imageVerification.data.status}</span></p>
                {imageVerification.data.confidence != null && (
                  <p>Confidence <span className="font-semibold">{Number(imageVerification.data.confidence).toFixed(3)}</span></p>
                )}
                {imageVerification.data.model && <p className="font-mono text-xs text-forest-muted">model {imageVerification.data.model}</p>}
                {imageVerification.data.explanation && <p className="mt-1 text-xs text-forest-muted">{imageVerification.data.explanation}</p>}
              </div>
            )}
            {!imageVerification.data && (
              <>
                <div className="flex items-center justify-between gap-2">
                  <p className="text-sm text-forest-muted">Fetch live NASA FIRMS active-fire observations near the source (near-real-time, not official ground truth).</p>
                  <RunButton onClick={runSatelliteList} loading={satelliteList.loading} disabled={!sourceCtx} label="Fetch live FIRMS" />
                </div>
                {satelliteList.data?.status === 'ok' && (
                  <div className="space-y-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span data-testid="live-firms-badge" className="inline-flex items-center rounded-full bg-risk-critical px-2 py-0.5 font-mono text-[10px] font-bold uppercase tracking-wide text-white">LIVE</span>
                      <span className="text-xs text-forest-muted">
                        {satelliteList.data.product} · {satelliteList.data.count} observation{(satelliteList.data.count || 0) === 1 ? '' : 's'}
                      </span>
                    </div>
                    {(satelliteList.data.staleOmitted > 0 || satelliteList.data.spatiallyFilteredOut > 0) && (
                      <p className="text-xs text-forest-muted">
                        omitted {satelliteList.data.staleOmitted} stale · {satelliteList.data.spatiallyFilteredOut} outside radius
                      </p>
                    )}
                    {satelliteList.data.observations?.length > 0 && (
                      <div className="overflow-x-auto rounded-lg border border-forest-border bg-white">
                        <table className="w-full text-left text-sm">
                          <thead className="bg-forest-soft/40 text-[10px] font-mono uppercase tracking-wide text-forest-muted">
                            <tr>
                              <th className="px-3 py-2">Fire</th>
                              <th className="px-3 py-2">Lat / Lng</th>
                              <th className="px-3 py-2">Detected</th>
                              <th className="px-3 py-2">Confidence</th>
                              <th className="px-3 py-2">Source</th>
                            </tr>
                          </thead>
                          <tbody>
                            {satelliteList.data.observations.map((fire) => (
                              <tr key={fire.fireId} className="border-t border-forest-border/60">
                                <td className="px-3 py-1.5 font-medium text-forest-text">{fire.fireId}</td>
                                <td className="px-3 py-1.5 font-mono text-xs text-forest-muted">
                                  {Number(fire.latitude).toFixed(4)}, {Number(fire.longitude).toFixed(4)}
                                </td>
                                <td className="px-3 py-1.5 font-mono text-xs text-forest-muted">
                                  {fire.detectedAt ? String(fire.detectedAt).slice(0, 16) : '—'}
                                </td>
                                <td className="px-3 py-1.5 text-forest-muted">{fire.confidence || '—'}</td>
                                <td className="px-3 py-1.5 text-forest-muted">{fire.satellite ? `${fire.satellite} (${fire.instrument || 'VIIRS'})` : fire.product || fire.source}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    <p className="text-xs text-forest-muted">{satelliteList.data.notice}</p>
                  </div>
                )}
                {satelliteList.data?.status === 'unavailable' && (
                  <div className="rounded-lg border border-risk-critical/30 bg-risk-critical/5 p-3 text-sm text-forest-text">
                    <p className="font-semibold text-risk-critical">FIRMS unavailable</p>
                    <p className="mt-1 text-xs text-forest-muted">{satelliteList.data.reason}</p>
                    {satelliteList.data.notice && <p className="mt-1 text-xs text-forest-muted">{satelliteList.data.notice}</p>}
                  </div>
                )}
              </>
            )}
          </Section>

          <Section
            title="3 · Confirm"
            tagline="deterministic evidence fusion"
            state={confirmation}
            status={confirmation.data?.verdict ? <StatusPill status={confirmation.data.verdict} tone="neutral" /> : null}
            action={<RunButton onClick={runConfirmation} loading={confirmation.loading} disabled={!sourceCtx} label="Run confirmation" />}
            unavailable={!sourceCtx ? 'Select a source in INCIDENT first.' : null}
          >
            {confirmation.data && (
              <div className="space-y-4">
                <div className="rounded-lg border border-forest-border bg-white p-3">
                  <p className="text-sm text-forest-text">
                    Verdict <span className="font-semibold">{confirmation.data.verdict}</span>
                    {confirmation.data.incidentStatusSuggestion && (
                      <> · suggested incident status <span className="font-semibold">{confirmation.data.incidentStatusSuggestion}</span></>
                    )}
                  </p>
                  {confirmation.data.explanation && <p className="mt-1 text-xs text-forest-muted">{confirmation.data.explanation}</p>}
                  {confirmation.data.policyVersion && <p className="font-mono text-xs text-forest-muted">{confirmation.data.policyVersion}</p>}
                </div>
                <EvidenceCard
                  verdict={confirmation.data.verdict}
                  cnn={confirmation.data.cnn}
                  satellite={confirmation.data.satellite}
                  bilstm={confirmation.data.bilstm}
                  fireEvidence={confirmation.data.currentFireEvidence}
                  futureRisk={confirmation.data.futureRisk}
                />
              </div>
            )}
            {!confirmation.data && !confirmation.loading && !confirmation.error && (
              <p className="text-sm text-forest-muted">
                Current-fire evidence (CNN image, FIRMS/VIIRS hotspots) is fused with future-risk prediction (BiLSTM) — the two are always reported separately.
              </p>
            )}
          </Section>

          <Section
            title="4 · Fire Spread"
            tagline="danger-zone polygon (decision-support)"
            state={spread}
            status={spread.data?.modelVersion ? <StatusPill status={spread.data.modelVersion} tone="muted" /> : null}
            action={<RunButton onClick={runSpread} loading={spread.loading} disabled={!sourceCtx} label="Predict spread" />}
            unavailable={!sourceCtx ? 'Select a source in INCIDENT first.' : null}
          >
            <form className="grid grid-cols-1 gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); runSpread() }}>
              {[
                ['elapsedHours', 'Elapsed hours', 'number'],
                ['windSpeedKmh', 'Wind speed (km/h)', 'number'],
                ['windDirectionFromDegrees', 'Wind from (°)', 'number'],
              ].map(([key, label, type]) => (
                <label key={key} className="block">
                  <span className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">{label}</span>
                  <input
                    type={type}
                    value={spreadForm[key]}
                    onChange={setField(key)}
                    placeholder="optional"
                    className="mt-1 w-full rounded-lg border border-forest-border bg-white px-2.5 py-1.5 text-sm text-forest-text focus:border-forest-primary focus:outline-none"
                  />
                </label>
              ))}
              <label className="block">
                <span className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Vegetation / fuel</span>
                <select value={spreadForm.vegetation} onChange={setField('vegetation')} className="mt-1 w-full rounded-lg border border-forest-border bg-white px-2.5 py-1.5 text-sm text-forest-text">
                  {VEGETATION_OPTIONS.map((v) => (
                    <option key={v} value={v}>{v || 'Not supplied'}</option>
                  ))}
                </select>
              </label>
              <div className="sm:col-span-2">
                <SpreadResultView result={spread.data} />
              </div>
            </form>
          </Section>
        </div>

        {/* Right column: public safety, SMS, responder, road risk, blockchain */}
        <div className="space-y-6">
          <Section
            title="5 · Geo-Fence / Public Safety"
            tagline="consenting users inside polygon"
            state={geofence}
            status={geofence.data?.status ? <StatusPill status={geofence.data.status} tone="neutral" /> : null}
            action={<RunButton onClick={runGeofence} loading={geofence.loading} disabled={!dangerPolygon} label="Evaluate geofence" />}
            unavailable={!dangerPolygon ? 'Run PREDICT SPREAD first — the geofence needs the danger-zone polygon.' : null}
          >
            <GeofenceCard result={geofence.data} />
          </Section>

          <Section
            title="6 · SMS"
            tagline="targeted alerts (dry-run by default)"
            state={sms}
            status={sms.data?.dryRun ? <StatusPill status={'dry run'} tone="medium" /> : null}
            action={<RunButton onClick={runSms} loading={sms.loading} disabled={!dangerPolygon} label="Notify users" />}
            unavailable={!dangerPolygon ? 'Run PREDICT SPREAD first — SMS needs the danger-zone polygon.' : null}
          >
            <SmsCard result={sms.data} />
          </Section>

          <Section
            title="7 · Responder"
            tagline="dispatch decision (simulated by default)"
            state={dispatch}
            status={dispatch.data?.dispatchStatus ? <StatusPill status={dispatch.data.dispatchStatus} tone="neutral" /> : null}
            action={<RunButton onClick={runDispatch} loading={dispatch.loading} disabled={!sourceCtx} label="Evaluate dispatch" />}
            unavailable={
              !sourceCtx
                ? 'Select a source in INCIDENT first (needs a fire or incident reference).'
                : null
            }
          >
            <DispatchCard result={dispatch.data} />
          </Section>

          <Section
            title="8 · Road Risk"
            tagline="temporary closure recommendation (decision-support only)"
            state={roadRisk}
            status={roadRisk.data?.status ? <StatusPill status={roadRisk.data.status} tone="neutral" /> : null}
            action={<RunButton onClick={runRoadRisk} loading={roadRisk.loading} disabled={!dangerPolygon} label="Evaluate roads" />}
            unavailable={!dangerPolygon ? 'Run PREDICT SPREAD first — road risk needs the danger-zone polygon.' : null}
          >
            <div className="mb-2 flex flex-wrap gap-1.5">
              {[
                ['demo', 'Demonstration roads'],
                ['none', 'No road data'],
              ].map(([key, label]) => (
                <button
                  key={key}
                  onClick={() => setRoadMode(key)}
                  className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    roadMode === key
                      ? 'border-forest-primary bg-forest-primary text-white'
                      : 'border-forest-border bg-white text-forest-text hover:bg-forest-soft/40'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <RoadRiskCard result={roadRisk.data} />
          </Section>

          <Section
            title="9 · Blockchain / Evidence Integrity"
            tagline="verification + latest evidence record"
            state={blockchain}
            status={blockchain.data?.verification ? <StatusPill status={blockchain.data.verification.valid ? 'verified' : 'invalid'} tone={blockchain.data.verification.valid ? 'low' : 'critical'} /> : null}
            action={<RunButton onClick={runBlockchain} loading={blockchain.loading} label="Verify chain" />}
          >
            <BlockchainCard
              verification={blockchain.data?.verification}
              records={blockchain.data?.records}
              capability={blockchain.data?.capability}
            />
          </Section>
        </div>
      </div>

      {/* 10 · Map */}
      <Section
        title="10 · Map"
        tagline="only geometry the backend supplied"
        state={null}
        status={dangerPolygon ? <StatusPill status={'danger zone'} tone="high" /> : null}
        unavailable={!sourceCtx ? 'Select a source in INCIDENT first to place the map.' : null}
      >
        <DashboardMap
          sourcePoint={sourceCtx ? { lat: sourceCtx.lat, lng: sourceCtx.lng, label: sourceCtx.title } : null}
          dangerPolygon={dangerPolygon}
          resourcePoint={null}
        />
        <p className="mt-2 text-xs text-forest-muted">
          Geofence per-user results, responder resources and road-geometry are not echoed with coordinates by the
          backend, so they are intentionally absent from this map — only backend-supplied geometry is drawn.
        </p>
      </Section>

      {/* 11 · Incident Timeline */}
      <Section
        title="11 · Incident Timeline"
        tagline="ordered operational record of the workflow run (honest record times)"
        state={null}
        status={workflow.data ? <StatusPill status={'run ' + workflow.data.runId.slice(0, 6)} tone="low" /> : null}
        unavailable={!workflow.data ? 'Run the end-to-end workflow first to produce an incident timeline.' : null}
      >
        {workflow.data && (
          <>
            <IncidentTimelineCard timeline={workflow.data.timeline} />
            <p className="mt-2 text-xs text-forest-muted">
              Each event carries the subsystem source and its honest status. Timestamps are the workflow&apos;s
              own record times — no external observation/SMS/blockchain timestamp is ever invented.
            </p>
          </>
        )}
      </Section>
    </div>
  )
}