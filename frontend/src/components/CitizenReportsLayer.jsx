// CitizenReportsLayer — map integration point for real citizen fire reports
// returned by GET /citizen/reports.
//
// Rendering is strictly data-driven: it renders the `reports` array it is
// given and nothing else. With zero reports it renders nothing at all, so an
// empty layer is never mistaken for "no reports". Positions always come from
// the real GPS recorded with each report. This component contains no
// hardcoded coordinates and no fabricated data.
import { Marker, Tooltip } from 'react-leaflet';
import L from 'leaflet';

function reportPinIcon(report) {
  const isNew = String(report.status ?? '').toUpperCase() === 'NEW';
  const pulse = isNew ? ' citizen-report-pin--pulse' : '';
  return L.divIcon({
    className: 'citizen-report-marker-wrap',
    html: `<span class="citizen-report-pin${pulse}" style="--citizen:#0F766E"></span>`,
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

export default function CitizenReportsLayer({ reports = [], onSelect }) {
  if (!Array.isArray(reports) || reports.length === 0) return null;

  return (
    <>
      {reports.map((report) => (
        <Marker
          key={report.reportId}
          position={[report.latitude, report.longitude]}
          icon={reportPinIcon(report)}
          eventHandlers={{ click: () => onSelect?.(report) }}
        >
          <Tooltip className="forest-tooltip" direction="top" offset={[0, -10]}>
            <div className="min-w-[170px]">
              <p className="text-[10px] font-mono uppercase text-forest-muted">
                Citizen Report · {report.reportId}
              </p>
              <p className="text-sm font-semibold text-forest-text">
                {report.title || 'Untitled report'}
              </p>
              <p className="text-xs text-forest-muted">
                {String(report.status ?? 'NEW')} · {formatTime(report.reportedAt)}
              </p>
            </div>
          </Tooltip>
        </Marker>
      ))}
    </>
  );
}