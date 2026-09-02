import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import SectionCard from './SectionCard'
import StatusPill from './StatusPill'
import IncidentCard from './IncidentCard'
import EvidenceCard from './EvidenceCard'
import SpreadResultView from './SpreadResultView'
import GeofenceCard from './GeofenceCard'
import SmsCard from './SmsCard'
import DispatchCard from './DispatchCard'
import RoadRiskCard from './RoadRiskCard'
import BlockchainCard from './BlockchainCard'
import Workflow from './Workflow'

describe('StatusPill', () => {
  it('renders the raw status string', () => {
    render(<StatusPill status="CONFIRMED" />)
    expect(screen.getByTestId('pill-CONFIRMED')).toHaveTextContent('CONFIRMED')
  })

  it('renders nothing for empty status', () => {
    const { container } = render(<StatusPill status={null} />)
    expect(container).toBeEmptyDOMElement()
  })
})

describe('SectionCard', () => {
  it('shows a loading state', () => {
    render(<SectionCard title="t" loading>content</SectionCard>)
    expect(screen.getByText('Loading…')).toBeInTheDocument()
  })

  it('shows an error state without rendering children', () => {
    render(<SectionCard title="t" error="boom">content</SectionCard>)
    expect(screen.getByTestId('step-error')).toHaveTextContent('boom')
    expect(screen.queryByText('content')).not.toBeInTheDocument()
  })

  it('shows an unavailable state', () => {
    render(<SectionCard title="t" unavailable="nothing here">content</SectionCard>)
    expect(screen.getByTestId('step-unavailable')).toHaveTextContent('nothing here')
  })
})

describe('Workflow', () => {
  it('renders the guided pipeline in order with statuses', () => {
    render(
      <Workflow
        steps={[
          { id: 'report', ordinal: '01', label: 'report', status: 'done' },
          { id: 'spread', ordinal: '02', label: 'predict spread', status: 'idle' },
        ]}
      />
    )
    expect(screen.getByTestId('wf-report')).toHaveAttribute('data-state', 'done')
    expect(screen.getByTestId('wf-spread')).toHaveAttribute('data-state', 'idle')
  })
})

describe('IncidentCard', () => {
  it('renders backend incident fields', () => {
    render(<IncidentCard source={{ incidentId: 'inc-1', fireId: 'fd-9', status: 'VERIFIED', priority: 'CRITICAL', latitude: 12.99, longitude: 79.16, forestName: 'GKN' }} />)
    expect(screen.getByTestId('incident-detail')).toHaveTextContent('inc-1')
    expect(screen.getByTestId('incident-detail')).toHaveTextContent('fd-9')
    expect(screen.getByTestId('pill-VERIFIED')).toBeInTheDocument()
    expect(screen.getByTestId('pill-CRITICAL')).toBeInTheDocument()
  })

  it('shows unavailable when no source', () => {
    render(<IncidentCard source={null} />)
    expect(screen.getByTestId('step-unavailable')).toHaveTextContent('No source selected')
  })
})

describe('EvidenceCard', () => {
  const confirmation = {
    verdict: 'CONFIRMED',
    currentFireEvidence: true,
    futureRisk: false,
    cnn: { status: 'FIRE', confidence: 0.94, model: 'fire_cnn_v1', isFire: true },
    satellite: { status: 'FRESH', hotspotsConsidered: 2, nearestDistanceKm: 1.2 },
    bilstm: null,
  }

  it('renders the exact verdict and flags without fusing a fake score', () => {
    render(<EvidenceCard {...confirmation} />)
    expect(screen.getByTestId('pill-CONFIRMED')).toBeInTheDocument()
    const flags = screen.getByTestId('verdict-flags')
    expect(flags).toHaveTextContent('Current-fire evidence: yes')
    expect(flags).toHaveTextContent('Future-risk prediction: none')
    expect(screen.getByTestId('evidence-section')).toHaveTextContent('0.940')
    expect(screen.getByTestId('evidence-section')).toHaveTextContent('fire_cnn_v1')
  })

  it('labels CNN, satellite and BiLSTM as separate cards', () => {
    render(<EvidenceCard {...confirmation} />)
    expect(screen.getByText('CNN Image Verification')).toBeInTheDocument()
    expect(screen.getByText('FIRMS / VIIRS Satellite')).toBeInTheDocument()
    expect(screen.getByText('BiLSTM Future Risk')).toBeInTheDocument()
  })

  it('shows future-risk-only verdict clearly separated', () => {
    render(
      <EvidenceCard
        verdict="FUTURE_RISK"
        fireEvidence={false}
        futureRisk
        cnn={null}
        satellite={null}
        bilstm={{ status: 'OK', probability: 0.72, riskLevel: 'HIGH', model: 'bilstm_v1', predictionHorizon: 1 }}
      />
    )
    expect(screen.getByTestId('pill-FUTURE_RISK')).toBeInTheDocument()
    const flags = screen.getByTestId('verdict-flags')
    expect(flags).toHaveTextContent('Current-fire evidence: none')
    expect(flags).toHaveTextContent('Future-risk prediction: present')
    expect(screen.getByTestId('evidence-section')).toHaveTextContent('0.720')
  })
})

describe('SpreadResultView (danger-zone rendering)', () => {
  const spread = {
    modelVersion: 'spread-vector-v1',
    spreadDistanceKm: 3.4,
    spreadDirectionFromDegrees: 42,
    dangerZonePolygon: { type: 'Polygon', coordinates: [[[76.9, 11.0], [77.0, 11.0], [76.9, 11.0]]] },
    assumptions: ['PREDICTED / ESTIMATED spread.'],
    warnings: ['Neutral defaults used.'],
    inputMetadata: { provided: { vegetation: 'Dry' }, defaults: {} },
  }

  it('renders the polygon indicator with the non-official disclaimer', () => {
    render(<SpreadResultView result={spread} />)
    expect(screen.getByTestId('spread-result')).toHaveTextContent('3.40 km')
    expect(screen.getByTestId('spread-result')).toHaveTextContent('spread-vector-v1')
    expect(screen.getByTestId('danger-zone-indicator')).toHaveTextContent('3 ring points')
    expect(screen.getByTestId('danger-zone-indicator')).toHaveTextContent('NOT an official evacuation boundary')
    expect(screen.getByText('PREDICTED / ESTIMATED spread.')).toBeInTheDocument()
  })
})

describe('GeofenceCard', () => {
  it('renders counts and per-user status without coordinates or phones', () => {
    render(
      <GeofenceCard
        result={{
          status: 'OK',
          totalRegistered: 5,
          evaluated: 4,
          inside: 2,
          outside: 2,
          invalidUsers: 1,
          consentExcluded: 1,
          eligibleForAlert: 2,
          users: [
            { id: 'u1', name: 'A', role: 'villager', district: 'Nilgiris', status: 'INSIDE' },
            { id: 'u2', name: 'B', role: 'forest-guard', district: 'Nilgiris', status: 'OUTSIDE' },
          ],
        }}
      />
    )
    expect(screen.getByTestId('geofence-result')).toHaveTextContent('2')
    expect(screen.getByTestId('pill-INSIDE')).toBeInTheDocument()
    expect(screen.getByTestId('pill-OUTSIDE')).toBeInTheDocument()
    expect(screen.getByTestId('geofence-result').textContent).not.toContain('+91')
    expect(screen.getByTestId('geofence-result').textContent).not.toContain('latitude')
  })
})

describe('SmsCard', () => {
  it('labels dry-run sends and masks all recipients', () => {
    render(
      <SmsCard
        result={{
          status: 'OK',
          dryRun: true,
          provider: 'dryrun',
          totalEvaluated: 3,
          eligibleRecipients: 2,
          sentCount: 2,
          skippedCount: 1,
          failedCount: 0,
          duplicateCount: 0,
          disabledCount: 0,
          notifications: [
            { id: 'n1', recipientId: 'u1', recipientDisplay: 'A', status: 'DRY_RUN', phoneMasked: '+91********10' },
          ],
        }}
      />
    )
    expect(screen.getByTestId('sms-dryrun-badge')).toHaveTextContent('DRY RUN')
    expect(screen.getByTestId('sms-result')).toHaveTextContent('+91********10')
    expect(screen.getByTestId('sms-result')).toHaveTextContent('demonstration / non-government notification')
    expect(screen.getByTestId('sms-result').textContent).not.toMatch(/\+91\d{6,}/)
  })
})

describe('DispatchCard', () => {
  it('labels simulated responder decisions and never claims real dispatch', () => {
    render(
      <DispatchCard
        result={{
          status: 'DISPATCH_RECOMMENDED',
          dispatchStatus: 'RECOMMENDED',
          priority: 'CRITICAL',
          assignmentSimulated: true,
          humanReviewRequired: false,
          recommendedResource: { resourceId: 'R1', name: 'Station A', resourceType: 'FIRE_STATION', distanceKm: 2.05, availabilityStatus: 'AVAILABLE', source: 'Tamil Nadu FRS', contactExcluded: true },
          reason: 'Nearest eligible verified resource.',
        }}
      />
    )
    expect(screen.getByTestId('dispatch-simulated-badge')).toHaveTextContent('SIMULATED')
    expect(screen.getByTestId('dispatch-result')).toHaveTextContent('no real emergency dispatch')
    expect(screen.getByTestId('dispatch-result')).toHaveTextContent('2.05 km')
    expect(screen.getByTestId('dispatch-result')).toHaveTextContent('Station A')
  })

  it('flags human-review requirement for probable cases', () => {
    render(
      <DispatchCard
        result={{
          status: 'DISPATCH_RECOMMENDED',
          dispatchStatus: 'RECOMMENDED',
          priority: 'HIGH',
          assignmentSimulated: true,
          humanReviewRequired: true,
          recommendedResource: null,
          reason: 'Probable case — human review.',
        }}
      />
    )
    expect(screen.getByTestId('human-review')).toHaveTextContent('Human review required')
  })
})

describe('RoadRiskCard', () => {
  it('renders an honest NO_ROAD_DATA state', () => {
    render(
      <RoadRiskCard
        result={{
          status: 'NO_ROAD_DATA',
          policyVersion: 'road-risk-policy-v1',
          bufferKm: 1.0,
          results: [],
          warnings: ['No road data was provided or resolvable — no roads evaluated.'],
          notice: 'Decision-support recommendation; not an official closure order.',
        }}
      />
    )
    expect(screen.getByTestId('no-road-data')).toHaveTextContent('No road data')
    expect(screen.getByTestId('road-risk-result')).toHaveTextContent('not an official closure order')
  })

  it('labels demo roads and works with road at risk', () => {
    render(
      <RoadRiskCard
        result={{
          status: 'OK',
          policyVersion: 'road-risk-policy-v1',
          bufferKm: 1.0,
          results: [
            {
              roadId: 'DEMO-ROAD-01',
              roadName: 'Demo Forest Road 01',
              roadStatus: 'EVALUATED',
              riskStatus: 'ROAD_AT_RISK',
              closureRecommendation: 'CLOSURE_RECOMMENDED',
              intersectsDangerZone: true,
              distanceToDangerZoneKm: 0,
              isDemo: true,
              source: 'DEMONSTRATION DATA',
              emergencyAccessWarning: true,
              warnings: [],
              reason: 'Road crosses the predicted danger-zone polygon.',
            },
          ],
          warnings: [],
          notice: 'Decision-support recommendation; not an official closure order.',
        }}
      />
    )
    expect(screen.getByTestId('pill-ROAD_AT_RISK')).toBeInTheDocument()
    expect(screen.getByTestId('pill-CLOSURE_RECOMMENDED')).toBeInTheDocument()
    expect(screen.getByTestId('demo-road-label')).toHaveTextContent('DEMONSTRATION DATA')
    expect(screen.getByTestId('emergency-access-warning')).toHaveTextContent('emergency access')
  })

  it('never calls a recommendation an official closure', () => {
    render(
      <RoadRiskCard
        result={{
          status: 'OK',
          policyVersion: 'road-risk-policy-v1',
          bufferKm: 1.0,
          results: [
            {
              roadId: 'r1',
              roadStatus: 'EVALUATED',
              riskStatus: 'ROAD_AT_RISK',
              closureRecommendation: 'CLOSURE_RECOMMENDED',
              distanceToDangerZoneKm: 0,
              isDemo: false,
              emergencyAccessWarning: false,
              reason: 'Temporary closure is recommended (decision-support only).',
            },
          ],
          warnings: [],
          notice: 'Decision-support recommendation; not an official closure order.',
        }}
      />
    )
    expect(screen.getByTestId('road-risk-result').textContent).not.toMatch(/officially closed|has been closed|legal closure/i)
  })
})

describe('BlockchainCard', () => {
  it('renders verification state and only backend-supplied hashes', () => {
    render(
      <BlockchainCard
        verification={{ valid: true, blocksChecked: 12, reason: null }}
        records={[
          { id: 'bk-3', action: 'earthquake_block_hash', currentHash: '0x9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08', ethereumTxHash: '0xabc', status: 'pending' },
        ]}
        capability={{ configured: true, dryRun: true, broadcastEnabled: false, chainId: 11155111 }}
      />
    )
    expect(screen.getByTestId('blockchain-result')).toHaveTextContent('valid')
    expect(screen.getByTestId('blockchain-result')).toHaveTextContent('12 blocks checked')
    expect(screen.getByTestId('blockchain-result')).toHaveTextContent('dry-run')
    expect(screen.getByTestId('blockchain-result')).toHaveTextContent('bk-3')
    expect(screen.getByTestId('blockchain-result').textContent).not.toContain('0xabc'.concat(Array(64).fill('0').join('')))
  })

  it('shows that no records exist when none were returned', () => {
    render(<BlockchainCard verification={null} records={[]} capability={null} />)
    expect(screen.getByTestId('blockchain-result')).toHaveTextContent('No evidence records returned')
  })
})