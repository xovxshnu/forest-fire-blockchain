import StatusPill from './StatusPill'

// INCIDENT TIMELINE step — renders the Phase-11 workflow's ordered operational
// record. Timestamps are always the workflow's OWN record times; external
// timestamps (satellite acquisition, SMS delivery, blockchain block time) are
// never invented here — they only appear inside the step result payloads above.
const TONE = {
  ok: 'low',
  unavailable: 'muted',
  not_run: 'muted',
  error: 'critical',
}

export default function IncidentTimelineCard({ timeline }) {
  if (!timeline || timeline.length === 0) return null

  return (
    <div data-testid="incident-timeline" className="space-y-3">
      <p className="text-xs text-forest-muted">
        Ordered operational record. Every timestamp shown is the workflow&apos;s own record time;
        no external observation/delivery/block time is fabricated.
      </p>
      <ol className="rounded-lg border border-forest-border bg-white">
        {timeline.map((event) => (
          <li
            key={`${event.sequence}-${event.event}`}
            data-testid={`timeline-event-${event.sequence}`}
            className="flex gap-3 border-t border-forest-border/40 px-3 py-2.5 first:border-t-0"
          >
            <span className="font-mono text-[10px] leading-5 text-forest-muted">
              {String(event.sequence).padStart(2, '0')}
            </span>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium text-forest-text">{event.event}</span>
                <StatusPill status={event.status} tone={TONE[event.status] || 'muted'} />
                <span className="font-mono text-[10px] text-forest-muted">{event.source}</span>
              </div>
              {event.detail && <p className="mt-0.5 text-xs text-forest-muted">{event.detail}</p>}
              {event.at && (
                <p className="mt-0.5 font-mono text-[10px] text-forest-muted">
                  record time {String(event.at).slice(0, 16).replace('T', ' ')} UTC
                </p>
              )}
            </div>
          </li>
        ))}
      </ol>
    </div>
  )
}