import { MapContainer, TileLayer, Marker, Popup, GeoJSON } from 'react-leaflet'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

const BASEMAPS = {
  satellite: {
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attribution: 'Tiles &copy; Esri — Esri, Maxar, Earthstar Geographics, and the GIS User Community',
  },
  street: {
    url: 'https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  },
}

const DEFAULT_CENTER = [11.2, 77.6]
const DEFAULT_ZOOM = 6

function sourceIcon(color) {
  return L.divIcon({
    className: '',
    html: `<div style="width:14px;height:14px;border-radius:9999px;background:${color};border:3px solid white;box-shadow:0 1px 4px rgba(0,0,0,0.45)"></div>`,
    iconSize: [14, 14],
    iconAnchor: [7, 7],
  })
}

// Danger-zone GeoJSON fill + popup. The polygon is a decision-support danger
// zone (Phase-4 spread), never an official evacuation boundary.
function DangerZoneLayer({ polygon }) {
  if (!polygon || !polygon.coordinates) return null
  return (
    <GeoJSON
      data={polygon}
      pathOptions={{ color: '#F97316', weight: 2, fillColor: '#F97316', fillOpacity: 0.22 }}
    >
      <Popup>
        <p className="m-0 text-xs font-semibold text-forest-text">Predicted danger zone</p>
        <p className="m-0 text-[10px] text-forest-muted">Decision-support estimate — NOT an official evacuation boundary.</p>
      </Popup>
    </GeoJSON>
  )
}

// Only geometry the backend actually supplied is drawn. Geofence per-user
// output deliberately carries no coordinates and dispatch resources carry no
// coordinates either, so neither gains a layer here — honest by omission.
export default function DashboardMap({ sourcePoint, dangerPolygon, resourcePoint, base = 'satellite' }) {
  const bounds = dangerPolygon?.coordinates?.[0]
    ? dangerPolygon.coordinates[0].map(([lng, lat]) => [lat, lng])
    : null

  return (
    <div data-testid="dashboard-map" className="relative h-[320px] sm:h-[420px] overflow-hidden rounded-xl border border-forest-border">
      <MapContainer
        bounds={bounds || null}
        center={sourcePoint ? [sourcePoint.lat, sourcePoint.lng] : DEFAULT_CENTER}
        zoom={DEFAULT_ZOOM}
        className="h-full w-full"
        scrollWheelZoom={false}
      >
        <TileLayer url={BASEMAPS[base].url} attribution={BASEMAPS[base].attribution} />
        {sourcePoint && (
          <Marker position={[sourcePoint.lat, sourcePoint.lng]} icon={sourceIcon('#DC2626')}>
            <Popup>
              <p className="m-0 text-xs font-semibold text-forest-text">{sourcePoint.label}</p>
              <p className="m-0 font-mono text-[10px] text-forest-muted">
                {Number(sourcePoint.lat).toFixed(5)}, {Number(sourcePoint.lng).toFixed(5)}
              </p>
            </Popup>
          </Marker>
        )}
        <DangerZoneLayer polygon={dangerPolygon} />
        {resourcePoint && resourcePoint.lat !== undefined && resourcePoint.lng !== undefined && (
          <Marker position={[resourcePoint.lat, resourcePoint.lng]} icon={sourceIcon('#166534')}>
            <Popup>
              <p className="m-0 text-xs font-semibold text-forest-text">{resourcePoint.label || 'Responder resource'}</p>
            </Popup>
          </Marker>
        )}
      </MapContainer>
      <div className="absolute bottom-3 left-3 z-[1000] space-y-1 rounded-xl border border-forest-border bg-white/95 p-2 shadow-lg backdrop-blur">
        {dangerPolygon && (
          <p className="flex items-center gap-1.5 text-[10px] text-forest-muted">
            <span className="inline-block h-3 w-3 rounded-sm bg-orange-500/60" /> Danger zone (estimate)
          </p>
        )}
        {sourcePoint && (
          <p className="flex items-center gap-1.5 text-[10px] text-forest-muted">
            <span className="inline-block h-3 w-3 rounded-full bg-risk-critical" /> Source location
          </p>
        )}
      </div>
    </div>
  )
}