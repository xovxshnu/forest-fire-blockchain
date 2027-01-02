import { useState, useEffect, useCallback, useRef } from 'react';
import { useSearchParams } from 'react-router-dom';
import { MapContainer, TileLayer, Marker, Popup, Tooltip, GeoJSON, Polyline, useMap } from 'react-leaflet';
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';
import ForestIntelligencePanel from './ForestIntelligencePanel';
import FireDetectionsLayer from './FireLayer';
import ResponseResourcesLayer from './ResourcesLayer';
import IncidentsLayer from './IncidentsLayer';
import IncidentAssignmentPanel from './IncidentAssignmentPanel';
import CitizenReportsLayer from './CitizenReportsLayer';
import { normalizeLevel, RISK_META } from '../utils/risk';
import {
  getZones,
  searchZones,
  toggleMonitoring,
  getFires,
  getFireCorrelation,
  getResources,
  getActiveIncidents,
  getNearestIncidentResource,
  getCitizenReports,
  getCitizenReportIntelligence,
} from '../services/api';

// Hybrid basemaps — all keyless public tile services:
//  - Satellite (default): Esri World Imagery
//  - Street: OpenStreetMap standard
//  - Terrain: OpenTopoMap
const BASEMAPS = {
  satellite: {
    label: 'Satellite',
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attribution: 'Tiles &copy; Esri &mdash; Esri, Maxar, Earthstar Geographics, and the GIS User Community',
  },
  street: {
    label: 'Street',
    url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  },
  terrain: {
    label: 'Terrain',
    url: 'https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png',
    attribution: 'Map data &copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, &copy; <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)',
  },
};

// Overlay layers that are planned but not implemented yet. They exist in the
// custom layer panel so users can see them, clearly marked as coming soon.
const PLANNED_OVERLAYS = [
  { key: 'weather', label: 'Weather (FWI)' },
];

// The fires overlay is integration-ready: it renders real detections returned
// by GET /fires (NASA FIRMS via the backend). It renders nothing when there
// are zero detections — it never fabricates markers.
const FIRE_OVERLAY = { key: 'fires', label: 'Satellite Fires' };

// The emergency-units overlay is integration-ready: it renders real response
// records returned by GET /resources (verified seeds only). It renders
// nothing when the collection is empty — it never fabricates stations.
const UNITS_OVERLAY = { key: 'units', label: 'Emergency Units' };

// The incidents overlay is integration-ready: it renders real incident records
// returned by GET /incidents/active. It renders nothing when there are no
// active incidents — it never fabricates activity.
const INCIDENTS_OVERLAY = { key: 'incidents', label: 'Active Incidents' };

// The citizen reports overlay is integration-ready: it renders real report
// records returned by GET /citizen/reports (submitted at /report-fire). It
// renders nothing when there are no reports — it never fabricates signals.
const CITIZEN_OVERLAY = { key: 'citizen', label: 'Citizen Reports' };

const DEFAULT_CENTER = [11.2, 77.6];
const DEFAULT_ZOOM = 6;

function forestMarkerIcon(zone) {
  const level = normalizeLevel(zone.level);
  const color = RISK_META[level].hex;
  const pulse = level === 'high' || level === 'critical' ? ' fire-dot--pulse' : '';
  return L.divIcon({
    className: 'fire-marker-wrap',
    html: `<span class="fire-dot${pulse}" style="--fire:${color}"></span>`,
    iconSize: [18, 18],
    iconAnchor: [9, 9],
  });
}

const boundaryStyle = () => ({
  color: '#14532D',
  weight: 2,
  fillColor: '#166534',
  fillOpacity: 0.12,
});

// Programmatic camera control (react-leaflet v4 removed `whenCreated`).
function ViewController({ zones, fitRequest, focusId, focusPoint, onFocusDone }) {
  const map = useMap();
  useEffect(() => {
    if (focusId && zones.length > 0) {
      const zone = zones.find((z) => z.id === focusId);
      if (zone) map.flyTo([zone.lat, zone.lng], 10, { duration: 0.8 });
      onFocusDone();
    }
  }, [focusId, zones, map, onFocusDone]);

  useEffect(() => {
    if (fitRequest > 0 && zones.length > 0) {
      map.fitBounds(zones.map((z) => [z.lat, z.lng]), { padding: [45, 45], maxZoom: 11 });
    }
  }, [fitRequest, zones, map]);

  useEffect(() => {
    if (focusPoint && focusPoint.lat != null && focusPoint.lng != null) {
      map.flyTo([focusPoint.lat, focusPoint.lng], 11, { duration: 0.8 });
    }
    // flyTo whenever a new focus target is requested (keyed by the caller).
  }, [focusPoint, map]);
  return null;
}

export default function ForestMap({ heightClass = 'h-[70vh]', minHeight = 420, focusCitizenReport = null }) {
  const [searchParams] = useSearchParams();
  const zoneParam = searchParams.get('zone');
  const handledParamRef = useRef(false);

  const [zones, setZones] = useState([]);
  const [base, setBase] = useState('satellite');
  const [selectedZone, setSelectedZone] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [searchForm, setSearchForm] = useState({ name: '', state: '', district: '' });
  const [activeQuery, setActiveQuery] = useState(null);
  const [fitRequest, setFitRequest] = useState(0);
  const [focusId, setFocusId] = useState(null);
  const [firesOverlay, setFiresOverlay] = useState(false);
  const [fires, setFires] = useState([]);
  const [firesLoading, setFiresLoading] = useState(false);
  const [firesError, setFiresError] = useState(null);
  const [unitsOverlay, setUnitsOverlay] = useState(false);
  const [resources, setResources] = useState([]);
  const [resourcesLoading, setResourcesLoading] = useState(false);
  const [resourcesError, setResourcesError] = useState(null);
  const [incidentsOverlay, setIncidentsOverlay] = useState(false);
  const [incidents, setIncidents] = useState([]);
  const [incidentsLoading, setIncidentsLoading] = useState(false);
  const [incidentsError, setIncidentsError] = useState(null);
  const [selectedIncident, setSelectedIncident] = useState(null);
  const [incidentNearest, setIncidentNearest] = useState(null);
  const [selectedCorrelation, setSelectedCorrelation] = useState(null);
  const [correlationError, setCorrelationError] = useState(null);
  const [citizenOverlay, setCitizenOverlay] = useState(false);
  const [citizenReports, setCitizenReports] = useState([]);
  const [citizenReportsLoading, setCitizenReportsLoading] = useState(false);
  const [citizenReportsError, setCitizenReportsError] = useState(null);
  const [selectedReport, setSelectedReport] = useState(null);
  const [reportIntelligence, setReportIntelligence] = useState(null);
  const [reportIntelligenceLoading, setReportIntelligenceLoading] = useState(false);
  const [reportIntelligenceError, setReportIntelligenceError] = useState(null);
  const [focusPoint, setFocusPoint] = useState(null);
  const [pendingFocus, setPendingFocus] = useState(null);

  const fetchZones = useCallback(async (params = {}) => {
    setLoading(true);
    setError(null);
    try {
      const hasParams = params.name || params.state || params.district;
      const data = hasParams ? await searchZones(params) : await getZones();
      const arr = Array.isArray(data) ? data : [];
      setZones(arr);
      setActiveQuery(hasParams ? params : null);
      if (arr.length === 1) {
        setFocusId(arr[0].id);
      } else {
        setFitRequest((r) => r + 1);
      }
    } catch (err) {
      console.error('Error fetching zones', err);
      setError('Could not load forest zones. Check that the backend is running.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchZones(); }, [fetchZones]);

  // Support /map?zone=<id> — fly to that forest and open its panel.
  useEffect(() => {
    if (zoneParam && zones.length > 0 && !handledParamRef.current) {
      const zone = zones.find((z) => z.id === zoneParam);
      if (zone) {
        setSelectedZone(zone);
        setFocusId(zone.id);
      }
      handledParamRef.current = true;
    }
  }, [zoneParam, zones]);

  const handleSearch = (e) => {
    e?.preventDefault();
    const params = {};
    if (searchForm.name?.trim()) params.name = searchForm.name.trim();
    if (searchForm.state?.trim()) params.state = searchForm.state.trim();
    if (searchForm.district?.trim()) params.district = searchForm.district.trim();
    fetchZones(params);
  };

  const handleClear = () => {
    setSearchForm({ name: '', state: '', district: '' });
    fetchZones();
  };

  const handleSelect = (zone) => {
    setSelectedZone(zone);
    setFocusId(zone.id);
  };

  const handleToggle = async (zoneId, currentStatus) => {
    try {
      await toggleMonitoring(zoneId, !currentStatus);
      fetchZones(activeQuery || {});
    } catch (err) {
      console.error('Error toggling monitoring', err);
    }
  };

  // Fetches real detections from the backend only when the fires overlay is
  // switched on. An empty result renders an empty layer (honest, not "no
  // fires"): the overlay is a read-only rendering of NASA FIRMS data.
  const handleFiresToggle = async () => {
    const next = !firesOverlay;
    setFiresOverlay(next);
    if (!next) {
      setFires([]);
      setFiresError(null);
      return;
    }
    setFiresLoading(true);
    setFiresError(null);
    try {
      const data = await getFires();
      setFires(Array.isArray(data) ? data : []);
    } catch (err) {
      console.error('Error fetching fire detections', err);
      setFiresError('Satellite fire detections unavailable.');
      setFires([]);
    } finally {
      setFiresLoading(false);
    }
  };

  // Fetches real response resources from the backend only when the units
  // overlay is switched on. An empty result renders an empty layer (honest,
  // not "no resources"): the overlay is a read-only rendering of verified
  // resource records.
  const handleUnitsToggle = async () => {
    const next = !unitsOverlay;
    setUnitsOverlay(next);
    if (!next) {
      setResources([]);
      setResourcesError(null);
      return;
    }
    setResourcesLoading(true);
    setResourcesError(null);
    try {
      const data = await getResources();
      setResources(Array.isArray(data) ? data : []);
    } catch (err) {
      console.error('Error fetching response resources', err);
      setResourcesError('Emergency response resources unavailable.');
      setResources([]);
    } finally {
      setResourcesLoading(false);
    }
  };

  const handleFocusDone = useCallback(() => setFocusId(null), []);

  // Fetches real incident records from the backend only when the incidents
  // overlay is switched on. An empty result renders an empty layer (honest,
  // not "no incidents"): incidents are created only from correlated NASA
  // FIRMS detections, never fabricated.
  const handleIncidentsToggle = async () => {
    const next = !incidentsOverlay;
    setIncidentsOverlay(next);
    if (!next) {
      setIncidents([]);
      setIncidentsError(null);
      setSelectedIncident(null);
      setIncidentNearest(null);
      return;
    }
    setIncidentsLoading(true);
    setIncidentsError(null);
    try {
      const data = await getActiveIncidents();
      setIncidents(Array.isArray(data) ? data : []);
    } catch (err) {
      console.error('Error fetching active incidents', err);
      setIncidentsError('Active incident data unavailable.');
      setIncidents([]);
    } finally {
      setIncidentsLoading(false);
    }
  };

  // Incident marker click → load the real nearest eligible resource (the
  // ranked pool + dispatch live inside IncidentAssignmentPanel). Read-only;
  // an empty result stays empty (honest).
  const handleIncidentSelect = useCallback(async (incident) => {
    const incidentId = incident?.incidentId ?? incident?.incident_id;
    if (!incidentId) return;
    setSelectedIncident(incident);
    setSelectedCorrelation(null);
    setIncidentNearest(null);
    try {
      const nearest = await getNearestIncidentResource({ incidentId });
      setIncidentNearest(nearest);
    } catch (err) {
      console.error('Error loading nearest incident resource', err);
      setIncidentNearest(null);
    }
  }, []);

  const closeIncidentIntelligence = () => {
    setSelectedIncident(null);
    setIncidentNearest(null);
  };

  // Fetches real citizen fire reports from the backend only when the citizen
  // overlay is switched on (or a report is being focused). An empty result
  // renders an empty layer (honest, not "no reports"): a read-only rendering
  // of reports submitted at /report-fire.
  const loadCitizenReports = useCallback(async () => {
    setCitizenReportsLoading(true);
    setCitizenReportsError(null);
    try {
      const data = await getCitizenReports();
      setCitizenReports(Array.isArray(data) ? data : []);
    } catch (err) {
      console.error('Error fetching citizen reports', err);
      setCitizenReportsError('Citizen report data unavailable.');
      setCitizenReports([]);
    } finally {
      setCitizenReportsLoading(false);
    }
  }, []);

  const handleCitizensToggle = async () => {
    const next = !citizenOverlay;
    setCitizenOverlay(next);
    if (!next) {
      setCitizenReports([]);
      setSelectedReport(null);
      setReportIntelligence(null);
      setReportIntelligenceError(null);
      setCitizenReportsError(null);
      return;
    }
    loadCitizenReports();
  };

  // External focus request (e.g. Home "VIEW REPORT") — enable the overlay,
  // refresh real reports, then select + fly to the target report when ready.
  useEffect(() => {
    if (!focusCitizenReport) return;
    setCitizenOverlay(true);
    setPendingFocus(focusCitizenReport);
    loadCitizenReports();
  }, [focusCitizenReport, loadCitizenReports]);

  useEffect(() => {
    if (!pendingFocus || !citizenOverlay) return;
    const found = citizenReports.find((r) => r.reportId === pendingFocus.reportId);
    if (found) {
      handleReportSelect(found);
      setPendingFocus(null);
    }
  }, [pendingFocus, citizenOverlay, citizenReports, focusCitizenReport]);

  // Report pin click → fly to the report's real GPS and load its read-only
  // live intelligence (forest correlation, FIRMS signal, stored AI risk,
  // incident link, and verified resources). Read-only: no promotion happens
  // from the map.
  const handleReportSelect = useCallback(async (report) => {
    const reportId = report?.reportId;
    if (!reportId) return;
    closeIncidentIntelligence();
    setSelectedCorrelation(null);
    setSelectedReport(report);
    setFocusPoint({ lat: report.latitude, lng: report.longitude, key: reportId });
    setReportIntelligence(null);
    setReportIntelligenceLoading(true);
    setReportIntelligenceError(null);
    try {
      const intelligence = await getCitizenReportIntelligence(reportId);
      setReportIntelligence(intelligence);
    } catch (err) {
      console.error('Error loading citizen report intelligence', err);
      setReportIntelligenceError(report);
    } finally {
      setReportIntelligenceLoading(false);
    }
  }, []);

  const closeReportIntelligence = () => {
    setSelectedReport(null);
    setReportIntelligence(null);
    setReportIntelligenceError(null);
  };

  // Fire marker click → load the real fire→forest correlation for that
  // detection from GET /fires/{fireId}/correlation. Purely data-driven: no
  // correlation is shown unless the backend returned one.
  const handleFireSelect = useCallback(async (detection) => {
    const fireId = detection?.fireId ?? detection?.fire_id;
    if (!fireId) return;
    closeIncidentIntelligence();
    setSelectedCorrelation(null);
    setCorrelationError(null);
    try {
      const correlation = await getFireCorrelation(fireId);
      setSelectedCorrelation(correlation);
    } catch (err) {
      console.error('Error loading fire correlation', err);
      setCorrelationError(detection);
    }
  }, []);

  const searchActive = Boolean(activeQuery);

  return (
    <div className={`relative overflow-hidden rounded-xl border border-forest-border ${heightClass}`} style={{ minHeight }}>
      <MapContainer center={DEFAULT_CENTER} zoom={DEFAULT_ZOOM} scrollWheelZoom className="h-full w-full">
        <TileLayer key={BASEMAPS[base].url} url={BASEMAPS[base].url} attribution={BASEMAPS[base].attribution} />
        <ViewController zones={zones} fitRequest={fitRequest} focusId={focusId} focusPoint={focusPoint} onFocusDone={handleFocusDone} />

        {zones.map((zone) => (
          <Marker
            key={zone.id}
            position={[zone.lat, zone.lng]}
            icon={forestMarkerIcon(zone)}
            eventHandlers={{ click: () => handleSelect(zone) }}
          >
            <Tooltip className="forest-tooltip" direction="top" offset={[0, -12]}>
              {zone.name}
            </Tooltip>
            <Popup maxWidth={280}>
              <div className="min-w-[190px]">
                <p className="text-[10px] font-mono uppercase text-forest-muted">
                  {zone.protectedAreaType || 'Forest Zone'} · {zone.id}
                </p>
                <h4 className="font-display font-bold text-forest-text">{zone.name}</h4>
                {zone.district && (
                  <p className="text-xs text-forest-muted">
                    {zone.district}{zone.state ? `, ${zone.state}` : ''}
                  </p>
                )}
                <p className="text-xs mt-1">
                  <span
                    className="font-mono font-semibold uppercase"
                    style={{ color: RISK_META[normalizeLevel(zone.level)].hex }}
                  >
                    {RISK_META[normalizeLevel(zone.level)].label}
                  </span>
                  {' '}risk
                </p>
                <div className="mt-2.5 flex gap-2">
                  <button
                    onClick={() => handleSelect(zone)}
                    className="bg-forest-primary hover:bg-forest-dark text-white text-xs font-semibold px-2.5 py-1 rounded-md"
                  >
                    Open Panel
                  </button>
                  {zone.is_real_forest ? (
                    <button
                      type="button"
                      disabled
                      title="No telemetry sensors deployed yet for this forest."
                      className="text-xs font-semibold px-2.5 py-1 rounded-md bg-gray-200 text-gray-500 cursor-not-allowed"
                    >
                      No Telemetry
                    </button>
                  ) : (
                    <button
                      onClick={() => handleToggle(zone.id, zone.monitoringEnabled)}
                      className={`text-xs font-semibold px-2.5 py-1 rounded-md ${
                        zone.monitoringEnabled
                          ? 'bg-risk-critical text-white'
                          : 'bg-forest-bg text-forest-primary border border-forest-border'
                      }`}
                    >
                      {zone.monitoringEnabled ? 'Disable Monitoring' : 'Enable Monitoring'}
                    </button>
                  )}
                </div>
              </div>
            </Popup>
          </Marker>
        ))}

        {/* Real GeoJSON boundaries — rendered whenever a source provides them. */}
        {zones.map((zone) =>
          zone.boundary ? (
            <GeoJSON key={`boundary-${zone.id}`} data={zone.boundary} style={boundaryStyle} />
          ) : null
        )}

        {/* Real satellite fire detections — renders nothing when empty. */}
        <FireDetectionsLayer fires={fires} onSelect={handleFireSelect} />

        {/* Real emergency resources — renders nothing when empty. */}
        <ResponseResourcesLayer resources={resources} />

        {/* Real active incidents — renders nothing when empty. */}
        <IncidentsLayer incidents={incidents} onSelect={handleIncidentSelect} />

        {/* Real citizen fire reports — renders nothing when empty. */}
        <CitizenReportsLayer reports={citizenReports} onSelect={handleReportSelect} />

        {/* Incident → nearest-resource routing line. Connects the incident's
            real recorded position to the real nearest eligible resource. It
            is a routing reference (straight-line distance readout), never a
            boundary or a claim about actual travel. */}
        {selectedIncident && incidentNearest?.nearest?.latitude != null && (
          <Polyline
            positions={[
              [selectedIncident.latitude, selectedIncident.longitude],
              [incidentNearest.nearest.latitude, incidentNearest.nearest.longitude],
            ]}
            pathOptions={{ color: '#166534', weight: 2, dashArray: '4 6', opacity: 0.6 }}
          />
        )}

        {/* Spatial correlation line — connects the actual fire coordinate to the
            actual nearest-forest coordinate. It represents correlation only,
            never a fire boundary. */}
        {selectedCorrelation?.nearestForest?.lat != null && selectedCorrelation?.fire && (
          <Polyline
            positions={[
              [selectedCorrelation.fire.latitude, selectedCorrelation.fire.longitude],
              [selectedCorrelation.nearestForest.lat, selectedCorrelation.nearestForest.lng],
            ]}
            pathOptions={{ color: '#7F1D1D', weight: 2, dashArray: '6 6', opacity: 0.55 }}
          />
        )}
      </MapContainer>

      {/* Loading / empty / error overlays */}
      {loading && (
        <div className="absolute inset-0 z-[1100] flex items-center justify-center bg-white/70">
          <p className="text-sm text-forest-muted font-medium">Loading forest zones…</p>
        </div>
      )}
      {!loading && zones.length === 0 && !error && (
        <div className="absolute inset-0 z-[1100] flex items-center justify-center bg-white/90">
          <p className="text-sm text-forest-muted">No forest zones match your search.</p>
        </div>
      )}
      {error && (
        <div className="absolute inset-x-0 top-0 z-[1100] bg-risk-critical/90 text-white text-sm px-4 py-2">
          {error}
        </div>
      )}

      {/* Floating search control (top-left) */}
      <form
        onSubmit={handleSearch}
        className="absolute left-3 top-3 z-[1000] w-60 sm:w-72 rounded-xl border border-forest-border bg-white/95 backdrop-blur shadow-lg p-3"
      >
        <p className="text-[10px] uppercase tracking-wide text-forest-muted font-mono mb-2">Search Forests</p>
        <div className="space-y-1.5">
          <input
            type="text"
            placeholder="Forest name…"
            value={searchForm.name}
            onChange={(e) => setSearchForm({ ...searchForm, name: e.target.value })}
            className="w-full p-2 rounded-lg bg-forest-bg text-forest-text border border-forest-border text-sm focus:outline-none focus:ring-2 focus:ring-forest-primary/40"
          />
          <div className="flex gap-1.5">
            <input
              type="text"
              placeholder="State…"
              value={searchForm.state}
              onChange={(e) => setSearchForm({ ...searchForm, state: e.target.value })}
              className="w-1/2 p-2 rounded-lg bg-forest-bg text-forest-text border border-forest-border text-sm focus:outline-none focus:ring-2 focus:ring-forest-primary/40"
            />
            <input
              type="text"
              placeholder="District…"
              value={searchForm.district}
              onChange={(e) => setSearchForm({ ...searchForm, district: e.target.value })}
              className="w-1/2 p-2 rounded-lg bg-forest-bg text-forest-text border border-forest-border text-sm focus:outline-none focus:ring-2 focus:ring-forest-primary/40"
            />
          </div>
        </div>
        <div className="mt-2 flex gap-2">
          <button type="submit" className="cmd-button-primary flex-1 !py-1.5 !px-2 text-sm">Search</button>
          <button type="button" onClick={handleClear} className="cmd-button-secondary !py-1.5 !px-2 text-sm">Clear</button>
        </div>
        <p className="mt-2 text-[11px] font-mono text-forest-muted">
          {searchActive ? `${zones.length} matching forest${zones.length === 1 ? '' : 's'}` : `${zones.length} forest zones`}
        </p>
      </form>

      {/* Custom layer control (top-right) — basemaps + planned overlays */}
      <div className="absolute right-3 top-3 z-[1000] w-44 rounded-xl border border-forest-border bg-white/95 backdrop-blur shadow-lg p-2">
        <p className="text-[10px] uppercase tracking-wide text-forest-muted font-mono mb-1.5 px-1">Basemap</p>
        <div className="flex flex-col gap-1">
          {Object.entries(BASEMAPS).map(([key, bm]) => (
            <button
              key={key}
              onClick={() => setBase(key)}
              className={`text-xs font-semibold rounded-lg px-2.5 py-1.5 text-left transition-colors ${
                base === key
                  ? 'bg-forest-primary text-white shadow-sm'
                  : 'text-forest-text hover:bg-forest-bg border border-transparent'
              }`}
            >
              {base === key ? '● ' : '○ '}{bm.label}
            </button>
          ))}
        </div>
        <div className="my-2 border-t border-forest-border" />
        <p className="text-[10px] uppercase tracking-wide text-forest-muted font-mono mb-1.5 px-1">Overlays</p>
        <div className="flex flex-col gap-1">
          <button
            type="button"
            onClick={handleFiresToggle}
            className={`flex items-center justify-between text-xs font-medium rounded-lg px-2.5 py-1.5 text-left ${
              firesOverlay
                ? 'bg-forest-primary text-white shadow-sm'
                : 'text-forest-text hover:bg-forest-bg border border-transparent'
            }`}
            title="Render real NASA FIRMS satellite detections (read-only)"
          >
            <span>{firesOverlay ? '● ' : '○ '}{FIRE_OVERLAY.label}</span>
            <span className="text-[9px] font-mono uppercase rounded px-1"
              style={{ backgroundColor: firesOverlay ? 'rgba(255,255,255,0.25)' : undefined }}
            >
              {firesOverlay ? (firesLoading ? 'Loading' : `${fires.length} detected`) : 'Ready'}
            </span>
          </button>
          <button
            type="button"
            onClick={handleUnitsToggle}
            className={`flex items-center justify-between text-xs font-medium rounded-lg px-2.5 py-1.5 text-left ${
              unitsOverlay
                ? 'bg-forest-primary text-white shadow-sm'
                : 'text-forest-text hover:bg-forest-bg border border-transparent'
            }`}
            title="Render real emergency response records (read-only, verified seeds only)"
          >
            <span>{unitsOverlay ? '● ' : '○ '}{UNITS_OVERLAY.label}</span>
            <span className="text-[9px] font-mono uppercase rounded px-1"
              style={{ backgroundColor: unitsOverlay ? 'rgba(255,255,255,0.25)' : undefined }}
            >
              {unitsOverlay ? (resourcesLoading ? 'Loading' : `${resources.length} records`) : 'Ready'}
            </span>
          </button>
          {unitsOverlay && resourcesError && (
            <p className="px-1 pt-1 text-[10px] leading-tight text-risk-critical">{resourcesError}</p>
          )}
          <button
            type="button"
            onClick={handleIncidentsToggle}
            className={`flex items-center justify-between text-xs font-medium rounded-lg px-2.5 py-1.5 text-left ${
              incidentsOverlay
                ? 'bg-forest-primary text-white shadow-sm'
                : 'text-forest-text hover:bg-forest-bg border border-transparent'
            }`}
            title="Render real active incident records (read-only, correlated FIRMS detections)"
          >
            <span>{incidentsOverlay ? '● ' : '○ '}{INCIDENTS_OVERLAY.label}</span>
            <span className="text-[9px] font-mono uppercase rounded px-1"
              style={{ backgroundColor: incidentsOverlay ? 'rgba(255,255,255,0.25)' : undefined }}
            >
              {incidentsOverlay ? (incidentsLoading ? 'Loading' : `${incidents.length} active`) : 'Ready'}
            </span>
          </button>
          {incidentsOverlay && incidentsError && (
            <p className="px-1 pt-1 text-[10px] leading-tight text-risk-critical">{incidentsError}</p>
          )}
          <button
            type="button"
            onClick={handleCitizensToggle}
            className={`flex items-center justify-between text-xs font-medium rounded-lg px-2.5 py-1.5 text-left ${
              citizenOverlay
                ? 'bg-teal-700 text-white shadow-sm'
                : 'text-forest-text hover:bg-forest-bg border border-transparent'
            }`}
            title="Render real citizen fire reports (read-only, reported at /report-fire)"
          >
            <span>{citizenOverlay ? '● ' : '○ '}{CITIZEN_OVERLAY.label}</span>
            <span className="text-[9px] font-mono uppercase rounded px-1"
              style={{ backgroundColor: citizenOverlay ? 'rgba(255,255,255,0.25)' : undefined }}
            >
              {citizenOverlay ? (citizenReportsLoading ? 'Loading' : `${citizenReports.length} reports`) : 'Ready'}
            </span>
          </button>
          {citizenOverlay && citizenReportsError && (
            <p className="px-1 pt-1 text-[10px] leading-tight text-risk-critical">{citizenReportsError}</p>
          )}
          {PLANNED_OVERLAYS.map((o) => (
            <button
              key={o.key}
              type="button"
              disabled
              className="flex items-center justify-between text-xs font-medium rounded-lg px-2.5 py-1.5 text-left text-forest-muted/70 cursor-not-allowed"
              title="Coming soon"
            >
              <span className="opacity-70">{o.label}</span>
              <span className="text-[9px] font-mono uppercase bg-gray-200 text-gray-500 rounded px-1">Soon</span>
            </button>
          ))}
          {firesError && firesOverlay && (
            <p className="px-1 pt-1 text-[10px] leading-tight text-risk-critical">{firesError}</p>
          )}
        </div>
      </div>

      {/* Risk legend (bottom-right) */}
      <div className="absolute right-3 bottom-3 z-[1000] rounded-xl border border-forest-border bg-white/95 backdrop-blur shadow-lg px-3 py-2 text-xs">
        <p className="font-semibold text-forest-muted mb-1.5 uppercase tracking-wide text-[10px]">Risk Level</p>
        <div className="flex flex-col gap-1">
          {['low', 'moderate', 'high', 'critical', 'unknown'].map((lvl) => (
            <div key={lvl} className="flex items-center gap-1.5">
              <span
                className="h-2.5 w-2.5 rounded-full"
                style={{ backgroundColor: RISK_META[lvl].hex }}
              />
              <span className="text-forest-text">{RISK_META[lvl].label}</span>
            </div>
          ))}
        </div>
        <div className="mt-2 border-t border-forest-border pt-1.5">
          <p className="text-[10px] leading-tight text-forest-muted">
            Forest locations &amp; boundaries from verified official geographic records.
          </p>
          {firesOverlay && (
            <p className="mt-1 text-[10px] leading-tight text-forest-muted">
              {import.meta.env.VITE_DEMO === '1'
                ? 'Live NASA FIRMS data is not available in the demo.'
                : 'Satellite fires shown from NASA FIRMS detections, presented read-only.'}
            </p>
          )}
          {unitsOverlay && (
            <p className="mt-1 text-[10px] leading-tight text-forest-muted">
              Emergency units shown from verified resource records only; an empty layer
              means no verified records are seeded.
            </p>
          )}
          {incidentsOverlay && (
            <p className="mt-1 text-[10px] leading-tight text-forest-muted">
              Incidents shown from real correlated NASA FIRMS detections only; an empty
              layer means no active incident records exist.
            </p>
          )}
          {citizenOverlay && (
            <p className="mt-1 text-[10px] leading-tight text-forest-muted">
              Citizen reports shown from real submissions at /report-fire only; an empty
              layer means no reports exist yet.
            </p>
          )}
        </div>
      </div>

      {/* Selected-forest intelligence panel (drawer on desktop, sheet on mobile) */}
      {selectedZone && (
        <ForestIntelligencePanel zone={selectedZone} onClose={() => setSelectedZone(null)} />
      )}

      {/* Satellite fire correlation card — appears only after clicking a real
          fire marker and receiving its correlation from the backend. */}
      {(selectedCorrelation || correlationError) && (
        <div className="absolute left-3 bottom-3 z-[1000] w-72 rounded-xl border border-forest-border bg-white/95 backdrop-blur shadow-lg p-3 text-sm">
          <div className="flex items-start justify-between gap-2">
            <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
              Satellite Fire Correlation
            </p>
            <button
              onClick={() => { setSelectedCorrelation(null); setCorrelationError(null); }}
              className="text-forest-muted hover:text-forest-text shrink-0 p-0.5 rounded hover:bg-forest-bg"
              aria-label="Close correlation card"
            >
              ✕
            </button>
          </div>
          {correlationError ? (
            <p className="mt-1 text-xs text-forest-muted">
              Correlation for this detection is temporarily unavailable.
            </p>
          ) : selectedCorrelation && (
            <>
              <p className="mt-1 text-base font-bold text-forest-text">
                {selectedCorrelation.correlationLevel}
                <span className="text-forest-muted font-medium text-xs ml-1.5">correlation</span>
              </p>
              {selectedCorrelation.nearestForest ? (
                <>
                  <p className="mt-0.5 text-xs">
                    <span className="font-semibold text-forest-text">
                      {selectedCorrelation.nearestForest.forestName}
                    </span>
                    <span className="text-forest-muted"> · {selectedCorrelation.distanceKm} km</span>
                  </p>
                  {selectedCorrelation.forestRisk && (
                    <p className="mt-0.5 text-xs text-forest-text">
                      Forest risk:{' '}
                      <span className="font-mono font-semibold uppercase">
                        {selectedCorrelation.forestRisk.riskLevel}
                      </span>
                      {selectedCorrelation.forestRisk.riskScore != null
                        ? ` (${Math.round(selectedCorrelation.forestRisk.riskScore * 100)}%)`
                        : ''}
                    </p>
                  )}
                  <p className="mt-1 text-[10px] leading-tight text-forest-muted">
                    Dashed line shows the spatial fire→forest correlation only — it is not a
                    fire boundary.
                  </p>
                </>
              ) : (
                <p className="mt-0.5 text-xs text-forest-muted">
                  No forest zone within the proximity radius
                  ({selectedCorrelation.distanceKm != null ? `${selectedCorrelation.distanceKm} km away` : 'distance unknown'})
                  {' '}— {selectedCorrelation.relationship}.
                </p>
              )}
              <p className="mt-1.5 border-t border-forest-border/50 pt-1.5 text-[10px] text-forest-muted">
                {selectedCorrelation.fire?.source ?? 'NASA FIRMS'} ·{' '}
                {selectedCorrelation.fire?.satellite || 'Satellite'} ·{' '}
                {selectedCorrelation.fire?.detectedAt
                  ? new Date(selectedCorrelation.fire.detectedAt).toLocaleString()
                  : 'Time unknown'}
                {' · '}Confidence {selectedCorrelation.fire?.confidence ?? 'n/a'}
              </p>
            </>
          )}
        </div>
      )}

      {/* Incident intelligence card — appears only after clicking a real
          incident marker on the incidents overlay. Resource intelligence is
          loaded read-only from the backend; an empty pool is shown honestly
          instead of being fabricated. */}
      {selectedIncident && (
        <div className="absolute left-3 bottom-3 z-[1000] w-[19rem] max-h-[70vh] overflow-y-auto rounded-xl border border-forest-border bg-white/95 backdrop-blur shadow-lg p-3 text-sm">
          <div className="flex items-start justify-between gap-2">
            <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
              Incident Intelligence
            </p>
            <button
              onClick={closeIncidentIntelligence}
              className="text-forest-muted hover:text-forest-text shrink-0 p-0.5 rounded hover:bg-forest-bg"
              aria-label="Close incident card"
            >
              ✕
            </button>
          </div>

          <p className="mt-1 text-[10px] font-mono text-forest-muted">
            {selectedIncident.incidentId ?? selectedIncident.incident_id}
          </p>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span
              className="inline-flex items-center gap-1 font-mono font-semibold uppercase text-[10px] px-2 py-0.5 rounded-full border border-forest-border bg-forest-soft/60 text-forest-text"
            >
              {String(selectedIncident.status ?? 'DETECTED').toUpperCase()}
            </span>
            {selectedIncident.priority && (
              <span
                className="inline-flex items-center gap-1 font-mono font-semibold uppercase text-[10px] px-2 py-0.5 rounded-full text-white"
                style={{ backgroundColor: { CRITICAL: '#DC2626', HIGH: '#EA580C', MEDIUM: '#D97706', LOW: '#65A30D' }[String(selectedIncident.priority).toUpperCase()] ?? '#EA580C' }}
              >
                {String(selectedIncident.priority).toUpperCase()} priority
              </span>
            )}
          </div>

          {selectedIncident.forestName && (
            <p className="mt-2 text-xs text-forest-text">
              Correlated forest:{' '}
              <span className="font-semibold">{selectedIncident.forestName}</span>
              {selectedIncident.distanceKm != null
                ? <span className="text-forest-muted"> · {selectedIncident.distanceKm} km away</span>
                : null}
            </p>
          )}
          {(selectedIncident.correlationLevel || selectedIncident.forestRiskLevel) && (
            <p className="mt-0.5 text-[11px] text-forest-muted">
              {selectedIncident.correlationLevel ? `${selectedIncident.correlationLevel} spatial correlation` : ''}
              {selectedIncident.correlationLevel && selectedIncident.forestRiskLevel ? ' · ' : ''}
              {selectedIncident.forestRiskLevel
                ? `forest risk ${String(selectedIncident.forestRiskLevel).toLowerCase()}`
                : ''}
            </p>
          )}
          <p className="mt-1 text-[11px] text-forest-muted">
            Detected{' '}
            {selectedIncident.satelliteDetectedAt
              ? new Date(selectedIncident.satelliteDetectedAt).toLocaleString()
              : selectedIncident.createdAt
                ? new Date(selectedIncident.createdAt).toLocaleString()
                : 'time unknown'}
          </p>

          <div className="mt-2.5 border-t border-forest-border/60 pt-2">
            <IncidentAssignmentPanel
              incidentId={selectedIncident.incidentId ?? selectedIncident.incident_id}
            />
          </div>

          {incidentNearest?.nearest && (
            <div className="mt-2 rounded-lg border border-forest-border/70 bg-forest-soft/40 p-2 text-xs">
              <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Nearest Eligible Resource</p>
              <p className="mt-0.5 font-semibold text-forest-text">
                {incidentNearest.nearest.name}
                <span className="ml-1.5 font-mono text-forest-primary">{incidentNearest.nearest.distanceKm} km</span>
              </p>
              <p className="text-[11px] text-forest-muted">
                {String(incidentNearest.nearest.resourceType ?? '').replace(/_/g, ' ')}
                {incidentNearest.nearest.district ? ` · ${incidentNearest.nearest.district}` : ''}
              </p>
            </div>
          )}

          <p className="mt-2 text-[10px] leading-tight text-forest-muted">
            Dashed line is a straight-line routing reference to the nearest verified resource — not a
            boundary and not a travel claim.
          </p>
        </div>
      )}

      {/* Citizen report intelligence card — appears only after clicking a real
          report pin on the citizen overlay (or via HOME's VIEW REPORT focus).
          The read-only GET /intelligence assessment is shown; promotion only
          ever happens from the operator Analyze action in /reports. */}
      {selectedReport && (
        <div className="absolute left-3 bottom-3 z-[1000] w-[19rem] max-h-[70vh] overflow-y-auto rounded-xl border border-forest-border bg-white/95 backdrop-blur shadow-lg p-3 text-sm">
          <div className="flex items-start justify-between gap-2">
            <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
              Citizen Report Intelligence
            </p>
            <button
              onClick={closeReportIntelligence}
              className="text-forest-muted hover:text-forest-text shrink-0 p-0.5 rounded hover:bg-forest-bg"
              aria-label="Close citizen report card"
            >
              ✕
            </button>
          </div>

          <p className="mt-1 font-mono text-[10px] text-forest-muted">{selectedReport.reportId}</p>
          <p className="font-display font-bold text-forest-text">{selectedReport.title || 'Untitled report'}</p>
          <div className="mt-1 flex flex-wrap items-center gap-1.5">
            <span className="inline-flex items-center gap-1 font-mono font-semibold uppercase text-[10px] px-2 py-0.5 rounded-full border border-forest-border bg-forest-soft/60 text-forest-text">
              {String(selectedReport.status ?? 'NEW')}
            </span>
            {reportIntelligence?.evidence?.confidenceLevel && (
              <span
                className="inline-flex items-center gap-1 font-mono font-semibold uppercase text-[10px] px-2 py-0.5 rounded-full text-white"
                style={{ backgroundColor: { HIGH: '#059669', MEDIUM: '#D97706', LOW: '#94A3B8', UNKNOWN: '#94A3B8' }[String(reportIntelligence.evidence.confidenceLevel).toUpperCase()] ?? '#94A3B8' }}
              >
                Evidence {reportIntelligence.evidence.confidenceLevel}
              </span>
            )}
          </div>

          {reportIntelligenceLoading && (
            <p className="mt-2 text-xs text-forest-muted">Assessing against live systems…</p>
          )}

          {!reportIntelligenceLoading && reportIntelligenceError && (
            <div className="mt-2">
              <p className="text-xs text-forest-muted">
                Live intelligence temporarily unavailable.
              </p>
              <p className="mt-1 text-[10px] font-mono text-forest-muted">
                📍 {selectedReport.latitude.toFixed(4)}, {selectedReport.longitude.toFixed(4)}
              </p>
            </div>
          )}

          {!reportIntelligenceLoading && reportIntelligence && (
            <>
              {/* Forest correlation */}
              <div className="mt-2.5 border-t border-forest-border/60 pt-2">
                <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Forest Correlation</p>
                {reportIntelligence.forestCorrelation?.nearestForest ? (
                  <p className="mt-1 text-xs text-forest-text">
                    <span className="font-semibold">{reportIntelligence.forestCorrelation.nearestForest.forestName}</span>
                    {reportIntelligence.forestCorrelation.distanceKm != null
                      ? <span className="text-forest-muted"> · {reportIntelligence.forestCorrelation.distanceKm} km</span>
                      : null}
                    <br />
                    <span className="font-mono font-semibold uppercase">{reportIntelligence.forestCorrelation.correlationLevel}</span>
                    {' '}spatial correlation
                    {reportIntelligence.forestCorrelation.nearestForest.riskLevel ? (
                      <> · forest risk <span className="font-mono font-semibold uppercase">{reportIntelligence.forestCorrelation.nearestForest.riskLevel}</span></>
                    ) : null}
                  </p>
                ) : (
                  <p className="mt-1 text-xs text-forest-muted">
                    No forest zone within the proximity radius —{' '}
                    {String(reportIntelligence.forestCorrelation?.relationship ?? 'unassessed')}.
                  </p>
                )}
              </div>

              {/* Satellite + AI signals */}
              <div className="mt-2 grid grid-cols-2 gap-2 border-t border-forest-border/60 pt-2 text-xs">
                <div>
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">NASA FIRMS</p>
                  {reportIntelligence.firmsDetections?.length > 0 ? (
                    <p className="mt-0.5 font-semibold text-forest-text">
                      {reportIntelligence.firmsDetections.length} nearby detection{reportIntelligence.firmsDetections.length === 1 ? '' : 's'}
                    </p>
                  ) : (
                    <p className="mt-0.5 text-forest-muted">{reportIntelligence.firmsNote ?? 'No FIRMS evidence.'}</p>
                  )}
                </div>
                <div>
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">AI Forest Risk</p>
                  {reportIntelligence.aiRiskLevel ? (
                    <p className="mt-0.5 font-mono font-semibold uppercase text-forest-text">
                      {reportIntelligence.aiRiskLevel}
                      {reportIntelligence.aiRiskScore != null
                        ? <span className="text-forest-muted normal-case"> ({Math.round(reportIntelligence.aiRiskScore * 100)}%)</span>
                        : null}
                    </p>
                  ) : (
                    <p className="mt-0.5 text-forest-muted">{reportIntelligence.aiNote ?? 'AI risk data unavailable.'}</p>
                  )}
                </div>
              </div>

              {/* AI image verification (14.7.6) */}
              <div className="mt-2 border-t border-forest-border/60 pt-2">
                <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">AI Image Verification</p>
                {reportIntelligence.imageVerification ? (
                  <>
                    <p className="mt-1 text-xs">
                      <span
                        className="inline-block rounded px-1.5 py-0.5 font-mono font-bold uppercase text-[10px] text-white"
                        style={{ backgroundColor: {
                          FIRE: '#DC2626', NO_FIRE: '#16A34A', UNCERTAIN: '#D97706', UNAVAILABLE: '#64748B',
                        }[String(reportIntelligence.imageVerification.status).toUpperCase()] ?? '#64748B' }}
                      >
                        {reportIntelligence.imageVerification.status}
                      </span>
                      {reportIntelligence.imageVerification.confidence != null && (
                        <span className="ml-1.5 text-forest-muted">
                          {Math.round(reportIntelligence.imageVerification.confidence * 100)}% confidence
                        </span>
                      )}
                    </p>
                    {reportIntelligence.imageVerification.explanation && (
                      <p className="mt-0.5 text-[11px] text-forest-muted">
                        {reportIntelligence.imageVerification.explanation}
                      </p>
                    )}
                  </>
                ) : (
                  <p className="mt-1 text-xs text-forest-muted">Image verification unavailable.</p>
                )}
              </div>

              {/* Citizen corroboration (14.7.7) */}
              <div className="mt-2 border-t border-forest-border/60 pt-2">
                <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">
                  Citizen Corroboration
                </p>
                {reportIntelligence.corroboration?.corroboratingCount > 0 ? (
                  <>
                    <p className="mt-1 text-xs font-semibold text-forest-text">
                      {reportIntelligence.corroboration.corroboratingCount} corroborating report
                      {reportIntelligence.corroboration.corroboratingCount === 1 ? '' : 's'}
                      <span className="font-normal text-forest-muted">
                        {' '}within {reportIntelligence.corroboration.corroborationRadiusKm} km /{' '}
                        {reportIntelligence.corroboration.corroborationTimeWindowMinutes} min
                      </span>
                    </p>
                    <ul className="mt-1 space-y-0.5">
                      {reportIntelligence.corroboration.corroboratingReports.slice(0, 4).map((cr) => (
                        <li key={cr.reportId} className="flex items-baseline justify-between gap-2 text-[10px] font-mono text-forest-text">
                          <span className="truncate">{cr.reportId}</span>
                          <span className="shrink-0 text-forest-muted">
                            {cr.distanceKm} km · {cr.timeDifferenceMinutes} min
                          </span>
                        </li>
                      ))}
                    </ul>
                  </>
                ) : (
                  <p className="mt-1 text-xs text-forest-muted">
                    No other citizen reports within the corroboration window — this is the only signal here.
                  </p>
                )}
              </div>

              {/* Incident + resources */}
              <div className="mt-2 border-t border-forest-border/60 pt-2">
                <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Incident</p>
                {reportIntelligence.incidentId ? (
                  <p className="mt-1 text-xs text-forest-text">
                    Promoted to <span className="font-mono font-semibold">{reportIntelligence.incidentId}</span>
                  </p>
                ) : reportIntelligence.eligible ? (
                  <p className="mt-1 text-xs text-forest-muted">
                    Eligible — awaiting operator Analyze action in /reports.
                  </p>
                ) : (
                  <p className="mt-1 text-xs text-forest-muted">
                    Not eligible for automatic incident promotion.
                  </p>
                )}

                <p className="mt-2 text-[10px] font-mono uppercase tracking-wide text-forest-muted">Response Resources</p>
                {['fireStation', 'forestOffice', 'policeStation'].map((key) => {
                  const r = reportIntelligence.resources?.[key];
                  return r ? (
                    <p key={key} className="mt-0.5 text-xs text-forest-text capitalize">
                      <span className="font-semibold">{r.name}</span>
                      <span className="text-forest-muted"> · {r.distanceKm} km · {String(r.resourceType ?? '').replace(/_/g, ' ')}</span>
                    </p>
                  ) : null;
                })}
                {reportIntelligence.resources && !reportIntelligence.resources.fireStation && !reportIntelligence.resources.forestOffice && !reportIntelligence.resources.policeStation && (
                  <p className="mt-1 text-xs text-forest-muted">
                    {reportIntelligence.resources.note ?? 'No verified response resources available.'}
                  </p>
                )}
              </div>

              {/* Timeline */}
              {reportIntelligence.timeline?.length > 0 && (
                <div className="mt-2 border-t border-forest-border/60 pt-2">
                  <p className="text-[10px] font-mono uppercase tracking-wide text-forest-muted">Assessment Timeline</p>
                  <ul className="mt-1 space-y-1">
                    {reportIntelligence.timeline.map((step, idx) => (
                      <li key={`${step.event}-${idx}`} className="flex items-baseline justify-between gap-2 text-[10px]">
                        <span className="font-mono text-forest-text">{String(step.event).replace(/_/g, ' ')}</span>
                        <span className="shrink-0 text-forest-muted">
                          {step.at ? new Date(step.at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : ''}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <p className="mt-2 border-t border-forest-border/50 pt-1.5 text-[10px] leading-tight text-forest-muted">
                {reportIntelligence.evidence?.disclaimer}
              </p>
            </>
          )}
        </div>
      )}
    </div>
  );
}