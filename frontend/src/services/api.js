// API base URL: production uses VITE_API_URL (set at build time). Local
// development may fall back to the Vite/uvicorn pairing. Only public
// frontend configuration belongs here — never secrets.
//
// The localhost fallback is DEV-only so a production `dist` does not contain
// http://localhost:8000. Production builds MUST set VITE_API_URL.
const DEV_BASE_URL = 'http://localhost:8000';
const BASE_URL = import.meta.env.VITE_DEMO === '1' ? '' : (
  import.meta.env.VITE_API_URL || (import.meta.env.DEV ? DEV_BASE_URL : '')
).replace(/\/$/, '');

// Static demo build (VITE_DEMO=1): every request below is answered in the
// browser by src/demo, never over the network.
const fetch = import.meta.env.VITE_DEMO === '1'
  ? async (url, options) => (await import('../demo/demoFetch.js')).demoFetch(url, options)
  : (...args) => globalThis.fetch(...args);

async function handleResponse(res) {
  if (!res.ok) {
    const errorBody = await res.text();
    throw new Error(`API Error: ${res.status} ${res.statusText} - ${errorBody}`);
  }
  return res.json();
}

export async function getMonitoringStatus() {
  const res = await fetch(`${BASE_URL}/monitoring/status`);
  return handleResponse(res);
}

export async function getMonitoringHistory(zoneId) {
  const res = await fetch(`${BASE_URL}/monitoring/history/${encodeURIComponent(zoneId)}`);
  return handleResponse(res);
}

export async function getZones() {
  const res = await fetch(`${BASE_URL}/zones`);
  return handleResponse(res);
}

export async function getZone(zoneId) {
  const res = await fetch(`${BASE_URL}/zones/${encodeURIComponent(zoneId)}`);
  return handleResponse(res);
}

export async function getAlerts() {
  const res = await fetch(`${BASE_URL}/alerts`);
  return handleResponse(res);
}

export async function getBlockchainRecords() {
  const res = await fetch(`${BASE_URL}/blockchain/records`);
  return handleResponse(res);
}

export async function getBlockchainVerification() {
  const res = await fetch(`${BASE_URL}/blockchain/verify`);
  return handleResponse(res);
}

export async function getPreventionRecommendation(zoneId) {
  const params = new URLSearchParams({ zone_id: zoneId });
  const res = await fetch(`${BASE_URL}/prevention-recommendation?${params}`);
  return handleResponse(res);
}

export async function searchZones(params = {}) {
  const query = new URLSearchParams(params).toString();
  const res = await fetch(`${BASE_URL}/zones/search?${query}`);
  return handleResponse(res);
}

export async function toggleMonitoring(zoneId, enabled) {
  const res = await fetch(`${BASE_URL}/zones/${encodeURIComponent(zoneId)}/toggle-monitoring?enabled=${enabled}`, {
    method: 'POST',
  });
  return handleResponse(res);
}

export async function predict(payload) {
  const res = await fetch(`${BASE_URL}/predict`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify(payload),
  });
  return handleResponse(res);
}

// ---- Fire detections (NASA FIRMS via backend) -------------------------
// The frontend never holds the FIRMS API key; it only talks to the backend.

export async function getFires({ start, end, limit } = {}) {
  const params = new URLSearchParams();
  if (start) params.set('start', start);
  if (end) params.set('end', end);
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/fires${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

export async function getFire(fireId) {
  const res = await fetch(`${BASE_URL}/fires/${encodeURIComponent(fireId)}`);
  return handleResponse(res);
}

export async function getNearbyFires({ lat, lng, radiusKm = 50, limit } = {}) {
  const params = new URLSearchParams();
  if (lat !== undefined && lat !== null) params.set('lat', String(lat));
  if (lng !== undefined && lng !== null) params.set('lng', String(lng));
  if (radiusKm !== undefined) params.set('radius_km', String(radiusKm));
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/fires/nearby${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

// ---- Live NASA FIRMS (near-real-time active-fire observations) ------------
// Point query keeps requests small: a bbox is derived server-side and exact
// radius filtering reuses the geo utilities. The response is never fabricated
// when FIRMS is unavailable — the backend returns status "unavailable".

export async function getFirmsActiveFires({ west, south, east, north, lat, lng, radiusKm, days = 1, source } = {}) {
  const params = new URLSearchParams();
  if (west !== undefined && west !== null) params.set('west', String(west));
  if (south !== undefined && south !== null) params.set('south', String(south));
  if (east !== undefined && east !== null) params.set('east', String(east));
  if (north !== undefined && north !== null) params.set('north', String(north));
  if (lat !== undefined && lat !== null) params.set('lat', String(lat));
  if (lng !== undefined && lng !== null) params.set('lng', String(lng));
  if (radiusKm !== undefined && radiusKm !== null) params.set('radius_km', String(radiusKm));
  if (days !== undefined) params.set('days', String(days));
  if (source) params.set('source', source);
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/firms/active-fires${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

export async function getFirmsCapability() {
  const res = await fetch(`${BASE_URL}/firms/capability`);
  return handleResponse(res);
}

// ---- Fire→forest spatial correlation (read-only, computed on demand) ----

export async function getFireCorrelation(fireId) {
  const res = await fetch(`${BASE_URL}/fires/${encodeURIComponent(fireId)}/correlation`);
  return handleResponse(res);
}

export async function getFireCorrelations({ limit } = {}) {
  const params = new URLSearchParams();
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/fires/correlations${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

// ---- Fire incidents (fire-intelligence engine, idempotent, no fabrication) --
// Incidents only exist when they were created from a real, meaningfully
// correlated FIRMS detection. These helpers expose that capability; the UI
// never invents incident data.

export async function getIncidents({ status, priority, forestId, limit } = {}) {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  if (priority) params.set('priority', priority);
  if (forestId) params.set('forest_id', forestId);
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/incidents${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

export async function getActiveIncidents({ limit } = {}) {
  const params = new URLSearchParams();
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/incidents/active${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

export async function getIncident(incidentId) {
  const res = await fetch(`${BASE_URL}/incidents/${encodeURIComponent(incidentId)}`);
  return handleResponse(res);
}

export async function createIncidentFromFire(fireId) {
  const res = await fetch(`${BASE_URL}/incidents/from-fire/${encodeURIComponent(fireId)}`, {
    method: 'POST',
  });
  return handleResponse(res);
}

export async function updateIncidentStatus(incidentId, status) {
  const res = await fetch(`${BASE_URL}/incidents/${encodeURIComponent(incidentId)}/status`, {
    method: 'PATCH',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ status }),
  });
  return handleResponse(res);
}

// ---- Emergency response resources (verified records only, read-only) ------
// The backend only ever returns real, provenance-carrying resource records.
// An empty result means no verified resources are seeded — never fabricated.

export async function getResources({ resourceType, district, state, includeTest, limit } = {}) {
  const params = new URLSearchParams();
  if (resourceType) params.set('resource_type', resourceType);
  if (district) params.set('district', district);
  if (state) params.set('state', state);
  if (includeTest) params.set('include_test', 'true');
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/resources${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

export async function getResource(resourceId) {
  const res = await fetch(`${BASE_URL}/resources/${encodeURIComponent(resourceId)}`);
  return handleResponse(res);
}

export async function getResourceTypes() {
  const res = await fetch(`${BASE_URL}/resources/types`);
  return handleResponse(res);
}

export async function getIncidentResources({ incidentId, resourceType, radiusKm, limit } = {}) {
  const params = new URLSearchParams();
  if (resourceType) params.set('resource_type', resourceType);
  if (radiusKm) params.set('radius_km', String(radiusKm));
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(
    `${BASE_URL}/incidents/${encodeURIComponent(incidentId)}/resources${qs ? `?${qs}` : ''}`
  );
  return handleResponse(res);
}

export async function getNearestIncidentResource({ incidentId, resourceType, radiusKm } = {}) {
  const params = new URLSearchParams();
  if (resourceType) params.set('resource_type', resourceType);
  if (radiusKm) params.set('radius_km', String(radiusKm));
  const qs = params.toString();
  const res = await fetch(
    `${BASE_URL}/incidents/${encodeURIComponent(incidentId)}/resources/nearest${qs ? `?${qs}` : ''}`
  );
  return handleResponse(res);
}

// ------------------------------------------------ Citizen fire reports (14.7)
// The citizen portal posts multipart/form-data via FormData. We deliberately
// do NOT set a Content-Type header: the browser generates the boundary.

export async function createCitizenReport({ title, description, latitude, longitude, image } = {}) {
  const formData = new FormData();
  formData.append('title', title);
  formData.append('latitude', String(latitude));
  formData.append('longitude', String(longitude));
  if (description && String(description).trim()) formData.append('description', String(description));
  if (image) formData.append('image', image);
  const res = await fetch(`${BASE_URL}/citizen/reports`, {
    method: 'POST',
    body: formData,
  });
  return handleResponse(res);
}

export async function getCitizenReports({ status, limit } = {}) {
  const params = new URLSearchParams();
  if (status) params.set('status', status);
  if (limit) params.set('limit', String(limit));
  const qs = params.toString();
  const res = await fetch(`${BASE_URL}/citizen/reports${qs ? `?${qs}` : ''}`);
  return handleResponse(res);
}

export async function getCitizenReport(reportId) {
  const res = await fetch(`${BASE_URL}/citizen/reports/${encodeURIComponent(reportId)}`);
  return handleResponse(res);
}

// Resolve a stored report's relative imageUrl to an absolute URL for <img>.
export function citizenReportImageUrl(report) {
  if (!report || !report.imageUrl) return null;
  // The demo's image URLs are already browser URLs (bundled asset or blob).
  if (import.meta.env.VITE_DEMO === '1') return report.imageUrl;
  if (/^https?:\/\//i.test(report.imageUrl)) return report.imageUrl;
  return `${BASE_URL}${report.imageUrl.startsWith('/') ? report.imageUrl : `/${report.imageUrl}`}`;
}

// ---- Citizen report live intelligence + promotion (14.7.3) ----------------
// GET /intelligence is a read-only assessment (never mutates state). Only the
// explicit POST /analyze operator action can promote a report into the
// incident engine. The Home command center polls the read-only endpoint.

export async function getCitizenReportIntelligence(reportId) {
  const res = await fetch(`${BASE_URL}/citizen/reports/${encodeURIComponent(reportId)}/intelligence`);
  return handleResponse(res);
}

export async function analyzeCitizenReport(reportId) {
  const res = await fetch(`${BASE_URL}/citizen/reports/${encodeURIComponent(reportId)}/analyze`, {
    method: 'POST',
  });
  return handleResponse(res);
}

// ---- AI image verification (14.7.6) ----------------------------------------
// Read-only classification status for a report's photo. With no image model
// configured the backend honestly returns status UNAVAILABLE — the UI renders
// whatever the backend says, never a fabricated label.
export async function getCitizenReportImageVerification(reportId) {
  const res = await fetch(`${BASE_URL}/citizen/reports/${encodeURIComponent(reportId)}/image-verification`);
  return handleResponse(res);
}

// ---- Incident response workflow: assignments + timeline (14.7.9/14.7.10) ---
// Dispatch stays incident-scoped: assign verified resources, advance their
// assignment status, and read the operational timeline. All records are real.

export async function getIncidentAssignments(incidentId) {
  const res = await fetch(`${BASE_URL}/incidents/${encodeURIComponent(incidentId)}/resources/assignments`);
  return handleResponse(res);
}

export async function assignIncidentResource(incidentId, resourceId) {
  const res = await fetch(`${BASE_URL}/incidents/${encodeURIComponent(incidentId)}/resources`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ resourceId }),
  });
  return handleResponse(res);
}

export async function updateIncidentResourceAssignment(incidentId, resourceId, status) {
  const res = await fetch(
    `${BASE_URL}/incidents/${encodeURIComponent(incidentId)}/resources/${encodeURIComponent(resourceId)}`,
    {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ status }),
    }
  );
  return handleResponse(res);
}

export async function getIncidentTimeline(incidentId) {
  const res = await fetch(`${BASE_URL}/incidents/${encodeURIComponent(incidentId)}/timeline`);
  return handleResponse(res);
}

// ---------------------------------------------------------------------------
// Emergency intelligence dashboard (Phase 9) — end-to-end pipeline wrappers.
//
// Every function below calls a REAL existing backend endpoint. The dashboard
// is data-driven: it renders whatever these return and never fabricates
// confirmation verdicts, danger-zone geometry, geofenced users, SMS sends,
// responder identity, road risk or blockchain hashes.
// ---------------------------------------------------------------------------

async function postJson(path, body) {
  const res = await fetch(`${BASE_URL}${path}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  return handleResponse(res);
}

// Phase 3 — multi-source fire confirmation.
export async function confirmFire(payload) {
  return postJson('/confirmation/fire', payload);
}

// Phase 4 — fire-spread danger-zone prediction.
export async function predictSpread(payload) {
  return postJson('/spread/predict', payload);
}

// Phase 5 — geofence evaluation of consenting demo users vs a polygon.
export async function evaluateGeofence(payload) {
  return postJson('/geofence/evaluate', payload);
}

// Phase 6 — targeted SMS safety alerts (recipients derived server-side from
// the DemoUser registry + polygon; the endpoint NEVER accepts phone numbers).
export async function sendSmsNotify(payload) {
  return postJson('/sms/notify', payload);
}

// Phase 7 — responder dispatch decision (dry-run by default; the engine —
// never the caller — selects the nearest eligible verified resource).
export async function createDispatch(payload) {
  return postJson('/response/dispatch', payload);
}

// Phase 8 — road risk / temporary closure recommendation (decision-support
// only; never an official order).
export async function evaluateRoadRisk(payload) {
  return postJson('/road-risk/evaluate', payload);
}

// Phase 2 — BiLSTM temporal risk sequence evaluation.
export async function evaluateTemporalRisk(payload) {
  return postJson('/temporal-risk', payload);
}

// Blockchain evidence read-only surface used by the dashboard.
export async function getBlockchainVerify() {
  const res = await fetch(`${BASE_URL}/blockchain/verify`);
  return handleResponse(res);
}

export async function getEthereumCapability() {
  const res = await fetch(`${BASE_URL}/ethereum/capability`);
  return handleResponse(res);
}

// Phase 11 — end-to-end incident workflow orchestration. Runs every existing
// subsystem against one EXISTING reference (fireId | incidentId |
// citizenReportId) and returns the structured sections + honest timeline.
export async function runIncidentIntelligence(payload) {
  return postJson('/intelligence/run', payload);
}

export async function getIncidentIntelligenceRun(runId) {
  const res = await fetch(`${BASE_URL}/intelligence/runs/${encodeURIComponent(runId)}`);
  return handleResponse(res);
}
