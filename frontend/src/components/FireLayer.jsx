// FireDetectionsLayer — map integration point for real NASA FIRMS detections.
//
// Rendering is strictly data-driven: it renders the `fires` array it is
// given and nothing else. With zero detections it renders nothing at all, so
// the map keeps working and an empty layer is never mistaken for "no fires".
// This component contains no hardcoded coordinates and no fake data.
import { CircleMarker, Tooltip } from 'react-leaflet';

function formatTime(iso) {
  if (!iso) return 'Time unknown';
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function FireDetectionsLayer({ fires = [], onSelect }) {
  if (!Array.isArray(fires) || fires.length === 0) return null;

  return (
    <>
      {fires.map((detection) => {
        const brightness = Number(detection.brightness);
        const key = detection.fireId ?? detection.fire_id
          ?? `fire-${detection.latitude}-${detection.longitude}`;
        return (
          <CircleMarker
            key={key}
            center={[detection.latitude, detection.longitude]}
            radius={7}
            pathOptions={{ color: '#7F1D1D', weight: 1, fillColor: '#EF4444', fillOpacity: 0.9 }}
            eventHandlers={{ click: () => onSelect?.(detection) }}
          >
            <Tooltip direction="top" offset={[0, -8]}>
              <div className="min-w-[150px]">
                <p className="text-[10px] font-mono uppercase text-forest-muted">NASA FIRMS Detection</p>
                <p className="text-sm font-semibold text-forest-text">
                  {Number.isFinite(brightness) ? `${Math.round(brightness)} K` : 'Thermal'}
                </p>
                <p className="text-xs text-forest-muted">
                  {detection.satellite || 'Satellite'} · {detection.instrument || 'Unknown instrument'}
                </p>
                <p className="text-xs text-forest-muted">{formatTime(detection.detectedAt)}</p>
              </div>
            </Tooltip>
          </CircleMarker>
        );
      })}
    </>
  );
}