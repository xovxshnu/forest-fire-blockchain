// ResponseResourcesLayer — map integration point for real emergency response
// records returned by the backend (GET /resources).
//
// Rendering is strictly data-driven: it renders the `resources` array it is
// given and nothing else. With zero records it renders nothing at all, so the
// map keeps working and an empty layer is never mistaken for "no resources".
// This component contains no hardcoded coordinates and no fabricated data.
import { CircleMarker, Tooltip } from 'react-leaflet';

const TYPE_META = {
  FIRE_STATION: { color: '#DC2626', label: 'Fire Station' },
  FOREST_OFFICE: { color: '#166534', label: 'Forest Office' },
  POLICE_STATION: { color: '#1D4ED8', label: 'Police Station' },
};

function labelFor(type) {
  return (TYPE_META[type] || {}).label || String(type ?? '').replace(/_/g, ' ') || 'Resource';
}

export default function ResponseResourcesLayer({ resources = [] }) {
  if (!Array.isArray(resources) || resources.length === 0) return null;

  return (
    <>
      {resources.map((resource) => {
        const meta = TYPE_META[resource.resourceType] || { color: '#64748B' };
        const key = resource.resourceId ?? `${resource.latitude}-${resource.longitude}`;
        return (
          <CircleMarker
            key={key}
            center={[resource.latitude, resource.longitude]}
            radius={6}
            pathOptions={{ color: meta.color, weight: 1, fillColor: meta.color, fillOpacity: 0.85 }}
          >
            <Tooltip direction="top" offset={[0, -8]}>
              <div className="min-w-[160px]">
                <p className="text-[10px] font-mono uppercase text-forest-muted">Response Resource</p>
                <p className="text-sm font-semibold text-forest-text">{resource.name}</p>
                <p className="text-xs text-forest-muted">
                  {labelFor(resource.resourceType)}
                  {resource.district ? ` · ${resource.district}` : ''}
                </p>
                {resource.source && (
                  <p className="text-[10px] text-forest-muted mt-0.5">{resource.source}</p>
                )}
              </div>
            </Tooltip>
          </CircleMarker>
        );
      })}
    </>
  );
}