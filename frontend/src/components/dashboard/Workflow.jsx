// Guided end-to-end workflow: REPORT → VERIFY → CONFIRM → PREDICT SPREAD →
// GEOFENCE → SMS DRY RUN → RESPONDER → ROAD RISK → BLOCKCHAIN VERIFY.
//
// Each step reports its state ('idle' | 'running' | 'done' | 'error' |
// 'unavailable'), purely as a function of what actually happened. The stepper
// never claims a step completed that did not.
const TONE = {
  done: 'bg-forest-primary text-white',
  running: 'bg-risk-medium text-white animate-pulse',
  error: 'bg-risk-critical text-white',
  unavailable: 'bg-forest-muted text-white',
  idle: 'bg-forest-border text-forest-muted',
}

export default function Workflow({ steps }) {
  return (
    <ol data-testid="workflow" className="flex flex-wrap gap-2">
      {steps.map((step) => {
        const state = step.status || 'idle'
        return (
          <li key={step.id} className="flex items-center gap-2">
            <span
              data-testid={`wf-${step.id}`}
              data-state={state}
              className={`inline-flex items-center gap-1.5 rounded-full border border-white/20 px-2.5 py-1 font-mono text-[10px] font-semibold uppercase tracking-wide ${TONE[state] || TONE.idle}`}
            >
              <span className="opacity-80">{step.ordinal}</span>
              <span>{step.label}</span>
            </span>
            {state === 'running' && <span className="sr-only">running</span>}
          </li>
        )
      })}
    </ol>
  )
}