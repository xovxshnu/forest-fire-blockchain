// IncidentsLayer — map integration point for real fire incidents returned by
// GET /incidents/active.
//
// Rendering is strictly data-driven: it renders the `incidents` array it is
// given and nothing else. With zero incidents it renders nothing at all, so
// an empty layer is never mistaken for "no incidents" — the incident records
// only ever come from correlated NASA FIRMS detections. This component
// contains no hardcoded coordinates and no fabricated data.
import { Marker, Tooltip } from 'react-leaflet';
import L from 'leaflet';

const PRIORITY_COLOR = {
  CRITICAL: '#DC2626',
  HIGH: '#EA580C',
  MEDIUM: '#D97706',
  LOW: '#65A30D',
};

// Diamonds instead of circles so incidents can never be confused with the
// flat red satellite-fire markers or the forest risk dots on the same map.
function incidentMarkerIcon(incident) {
  const priority = String(incident.priority ?? '').toUpperCase();
  const color = PRIORITY_COLOR[priority] ?? '#EA580C';
  const pulse = priority === 'CRITICAL' || priority === 'HIGH' ? ' incident-diamond--pulse' : '';
  return L.divIcon({
    className: 'incident-marker-wrap',
    html: `<span class="incident-diamond${pulse}" style="--incident:${color}"></span>`,
    iconSize: [16, 16],
    iconAnchor: [8, 8],
  });
}

function formatTime(iso) {
  if (!iso) return 'Time unknown';
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function IncidentsLayer({ incidents = [], onSelect }) {
  if (!Array.isArray(incidents) || incidents.length === 0) return null;

  return (
    <>
      {incidents.map((incident) => {
        const key = incident.incidentId
          ?? incident.incident_id
          ?? `incident-${incident.latitude}-${incident.longitude}`;
        return (
          <Marker
            key={key}
            position={[incident.latitude, incident.longitude]}
            icon={incidentMarkerIcon(incident)}
            eventHandlers={{ click: () => onSelect?.(incident) }}
          >
            <Tooltip className="forest-tooltip" direction="top" offset={[0, -10]}>
              <div className="min-w-[170px]">
                <p className="text-[10px] font-mono uppercase text-forest-muted">
                  Fire Incident · {incident.incidentId ?? incident.incident_id}
                </p>
                <p className="text-sm font-semibold text-forest-text">
                  {incident.status ?? 'Status unknown'}
                  {incident.priority ? ` · ${String(incident.priority).toUpperCase()} priority` : ''}
                </p>
                {incident.forestName && (
                  <p className="text-xs text-forest-muted">
                    Correlated forest: {incident.forestName}
                  </p>
                )}
                {incident.distanceKm != null && (
                  <p className="text-xs text-forest-muted">{incident.distanceKm} km from forest</p>
                )}
                <p className="text-xs text-forest-muted">
                  {formatTime(incident.satelliteDetectedAt ?? incident.startedAt)}
                </p>
              </div>
            </Tooltip>
          </Marker>
        );
      })}
    </>
  );
}