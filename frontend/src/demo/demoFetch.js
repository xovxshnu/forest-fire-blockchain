// Demo build only: answers the requests services/api.js would send to the
// FastAPI backend. Risk prediction, prevention, alerts and the hash chain are
// computed here; the rest replays responses recorded from the real backend.
import recorded from './data/recorded.json'
import sampleImage from './data/sample-fire.jpg'
import { verifyChain } from './chain.js'
import { predictFire, FEATURES } from './forest.js'
import { load, save, appendBlock } from './store.js'

const NOT_AVAILABLE = 'Not available in the demo.'
const SAMPLE_ID = recorded.report.reportId
const RECORDED_NOTE = 'Recorded sample response: form values and options are not applied in the demo.'
const ONLY_SAMPLE = 'Not available in the demo for this location. Choose the recorded sample report.'
const MAX_IMAGE_BYTES = 10 * 1024 * 1024

const reply = (data, status = 200) =>
  new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } })
const fail = (status, detail) => reply({ detail }, status)
const clone = (data) => structuredClone(data)

// Uploaded photos stay in memory only (too large for localStorage).
const uploads = new Map()

function zones() {
  const { monitoring } = load()
  return recorded.zones.map((z) => ({ ...z, monitoringEnabled: monitoring[z.id] ?? z.monitoringEnabled }))
}

const findZone = (id) => zones().find((z) => z.id.toLowerCase() === String(id).toLowerCase())

const RECORD_KEYS = [
  'id', 'timestamp', 'zoneId', 'zoneName', 'action', 'status', 'txHash', 'riskScore', 'index',
  'eventType', 'fireProbability', 'riskLevel', 'previousHash', 'currentHash', 'ethereumTxHash',
  'ethereumBlockNumber', 'ethereumChainId', 'ethereumStatus', 'ethereumErrorMessage',
]
const snake = (key) => key.replace(/[A-Z]/g, (c) => `_${c.toLowerCase()}`)

function records() {
  const chain = load().blocks.map((b) => Object.fromEntries(RECORD_KEYS.map((k) => [k, b[snake(k)] ?? null])))
  return [...recorded.legacyRecords, ...chain]
}

async function predict(body, zoneId) {
  const input = { ...body, wind_speed: body.wind_speed ?? body.windSpeed }
  const bad = FEATURES.find((name) => !Number.isFinite(input[name]))
    ?? ['day', 'month'].find((name) => !Number.isInteger(input[name]))
  if (bad) return fail(422, `Invalid value for ${bad}`)
  const result = predictFire(input)
  if (result.riskLevel === 'HIGH' || result.riskLevel === 'CRITICAL') {
    const zoneName = (zoneId && findZone(zoneId)?.name) || 'UNKNOWN'
    const block = await appendBlock({
      zoneId, zoneName, riskLevel: result.riskLevel, fireProbability: result.fireProbability,
      action: `AI predicted ${result.riskLevel} forest fire risk`,
    })
    const p = result.fireProbability
    load().alerts.push({
      id: crypto.randomUUID(),
      tier: result.riskLevel === 'CRITICAL' ? 'emergency_alert' : 'critical_prevention_alert',
      title: `Forest Fire Risk: ${result.riskLevel}`,
      message: `AI predicted ${result.riskLevel} forest fire risk for ${zoneName} (Prob: ${Number.isInteger(p) ? p.toFixed(1) : p})`,
      timestamp: block.timestamp,
      zoneId: zoneId || '0',
      zoneName,
      blockchainRecordId: block.id,
    })
    save()
  }
  return reply(result)
}

function prevention(zoneId) {
  const zone = findZone(zoneId)
  if (!zone) return fail(404, `Zone ${zoneId} not found`)
  if (zone.isRealForest && (!zone.recommended?.length || !zone.preventionPriority)) {
    return reply({
      recommended: ['Enable live monitoring for this forest to generate risk-based prevention actions.'],
      preventionPriority: 'unknown',
    })
  }
  return reply({ recommended: zone.recommended || [], preventionPriority: zone.preventionPriority || 'unknown' })
}

// ---- citizen reports ------------------------------------------------------

function reports() {
  const { reports: mine, sampleStatus } = load()
  const sample = { ...recorded.report, imageUrl: sampleImage, status: sampleStatus }
  return [...mine, sample]
    .map((r) => (r.reportId === SAMPLE_ID ? r : { ...r, imageUrl: uploads.get(r.reportId) ?? null }))
    .sort((a, b) => Date.parse(b.reportedAt) - Date.parse(a.reportedAt))
}

function createReport(form) {
  const title = String(form.get('title') ?? '').trim()
  const latitude = Number(form.get('latitude'))
  const longitude = Number(form.get('longitude'))
  const image = form.get('image')
  if (!title) return fail(422, 'title is required')
  if (!(Math.abs(latitude) <= 90 && Math.abs(longitude) <= 180)) return fail(422, 'invalid location')
  if (image && image.size > MAX_IMAGE_BYTES) return fail(413, 'Image too large')
  const state = load()
  const now = new Date().toISOString()
  const number = state.reports.length + 2
  const report = {
    reportId: `FR-DEMO-${String(number).padStart(6, '0')}`,
    title,
    description: form.get('description') || null,
    latitude,
    longitude,
    imageUrl: null,
    status: 'NEW',
    incidentId: null,
    reportedAt: now,
    createdAt: now,
    updatedAt: now,
  }
  if (image) uploads.set(report.reportId, URL.createObjectURL(image))
  state.reports.push(report)
  save()
  return reply({ ...report, imageUrl: uploads.get(report.reportId) ?? null }, 201)
}

const noImageModel = {
  status: 'UNAVAILABLE', confidence: null, model: null, isFire: null,
  explanation: 'The photo CNN runs on the server and is not available in the demo.',
}

function intelligence(report) {
  if (report.reportId === SAMPLE_ID) {
    const base = clone(report.status === 'NEW' ? recorded.reportIntelligence : recorded.analyze)
    base.report = { ...base.report, imageUrl: sampleImage }
    base.citizenEvidence = { ...base.citizenEvidence, imageUrl: sampleImage }
    base.imageVerification.explanation = `Recorded sample result. ${base.imageVerification.explanation}`
    return base
  }
  return {
    reportId: report.reportId,
    status: report.status,
    report,
    forestCorrelation: { nearestForest: null, relationship: 'not assessed in the demo' },
    firmsDetections: [],
    firmsNote: NOT_AVAILABLE,
    aiRiskLevel: null,
    aiNote: NOT_AVAILABLE,
    imageVerification: noImageModel,
    resources: { note: NOT_AVAILABLE },
    incidentId: null,
    timeline: [],
  }
}

function citizen(method, parts, query, body) {
  const [, , id, action] = parts
  if (!id) {
    if (method === 'POST') return createReport(body)
    const status = query.get('status')
    const limit = Number(query.get('limit')) || 100
    return reply(reports().filter((r) => !status || r.status === status).slice(0, limit))
  }
  const report = reports().find((r) => r.reportId === id)
  if (!report) return fail(404, `Report ${id} not found`)
  if (!action) return reply(report)
  if (action === 'intelligence') return reply(intelligence(report))
  if (action === 'image-verification') {
    if (id !== SAMPLE_ID) return reply(noImageModel)
    const sample = clone(recorded.imageVerification)
    sample.explanation = `Recorded sample result. ${sample.explanation}`
    return reply(sample)
  }
  if (action === 'analyze' && method === 'POST') {
    if (id !== SAMPLE_ID) return reply(intelligence(report))
    load().sampleStatus = recorded.analyze.status
    save()
    return reply(intelligence({ ...report, status: recorded.analyze.status }))
  }
  return fail(404, NOT_AVAILABLE)
}

// ---- emergency pipeline (recorded for the sample report only) -------------

const atSample = (body) =>
  body.latitude === recorded.report.latitude && body.longitude === recorded.report.longitude
const inSampleZone = (body) =>
  JSON.stringify(body.dangerZonePolygon) === JSON.stringify(recorded.spread.dangerZonePolygon)

async function workflow(body) {
  if (body.citizenReportId !== SAMPLE_ID) return fail(501, ONLY_SAMPLE)
  const run = clone(body.requestSms ? recorded.workflowSms : recorded.workflow)
  if (body.roadDataReference !== 'demo') run.roadRisk.result = clone(recorded.roadRiskNone)
  run.blockchain.result.verification = await verifyChain(load().blocks)
  run.warnings = [RECORDED_NOTE, ...(run.warnings || [])]
  return reply(run)
}

const PIPELINE = {
  '/confirmation/fire': (body) => (atSample(body) ? reply(recorded.confirmation) : fail(501, ONLY_SAMPLE)),
  '/spread/predict': (body) => {
    if (!atSample(body)) return fail(501, ONLY_SAMPLE)
    const spread = clone(recorded.spread)
    spread.assumptions = [RECORDED_NOTE, ...(spread.assumptions || [])]
    return reply(spread)
  },
  '/geofence/evaluate': (body) => (inSampleZone(body) ? reply(recorded.geofence) : fail(501, ONLY_SAMPLE)),
  '/sms/notify': (body) => (inSampleZone(body) ? reply(recorded.sms) : fail(501, ONLY_SAMPLE)),
  '/road-risk/evaluate': (body) => {
    if (!inSampleZone(body)) return fail(501, ONLY_SAMPLE)
    return reply(body.roadDataReference === 'demo' ? recorded.roadRiskDemo : recorded.roadRiskNone)
  },
  '/intelligence/run': workflow,
}

// ---- router ---------------------------------------------------------------

export async function demoFetch(url, { method = 'GET', body } = {}) {
  const { pathname, searchParams: query } = new URL(url, 'http://demo.invalid')
  const parts = pathname.split('/').filter(Boolean).map(decodeURIComponent)
  const [root, second, third] = parts

  if (root === 'citizen' && second === 'reports') return citizen(method, parts, query, body)
  const json = typeof body === 'string' ? JSON.parse(body) : {}
  if (method === 'POST' && PIPELINE[pathname]) return PIPELINE[pathname](json)
  if (pathname === '/predict') return predict(json, query.get('zone_id'))

  if (root === 'zones') {
    if (!second) return reply(zones())
    if (second === 'search') {
      const wanted = ['name', 'state', 'district'].filter((k) => query.get(k))
      return reply(zones().filter((z) =>
        wanted.every((k) => String(z[k] ?? '').toLowerCase().includes(query.get(k).toLowerCase()))))
    }
    const zone = findZone(second)
    if (!zone) return fail(404, `Zone ${second} not found`)
    if (third !== 'toggle-monitoring') return reply(zone)
    if (zone.isRealForest) return fail(400, `Monitoring cannot be enabled for ${zone.name}: no telemetry sensors deployed yet`)
    load().monitoring[zone.id] = query.get('enabled') === 'true'
    save()
    return reply({ message: 'Monitoring updated' })
  }

  switch (pathname) {
    case '/alerts': return reply(load().alerts)
    case '/blockchain/records': return reply(records())
    case '/blockchain/verify': return reply(await verifyChain(load().blocks))
    case '/prevention-recommendation': return prevention(query.get('zone_id'))
    case '/monitoring/status':
      return reply({ ...recorded.monitoringStatus, monitored_zone_count: zones().filter((z) => z.monitoringEnabled).length })
    case '/resources': return reply(recorded.resources)
    case '/resources/types': return reply(recorded.resourceTypes)
    case '/fires':
    case '/fires/nearby': return reply(recorded.fires)
    case '/fires/correlations': return reply(recorded.fireCorrelations)
    case '/incidents':
    case '/incidents/active': return reply(recorded.incidents)
    case '/firms/capability': return reply(recorded.firmsCapability)
    case '/firms/active-fires':
      return reply({ ...recorded.firmsActive, reason: 'Live NASA FIRMS data is not available in the demo.' })
    case '/ethereum/capability': return reply(recorded.ethereumCapability)
    default:
      if (root === 'monitoring' && second === 'history') return reply([])
      return fail(404, NOT_AVAILABLE)
  }
}
