import { describe, expect, it, vi } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'

// The map is a react-leaflet component; tests stub it out so the page is
// testable in jsdom and the rendered markup stays deterministic.
vi.mock('../components/dashboard/DashboardMap', () => ({
  default: ({ sourcePoint, dangerPolygon }) => (
    <div data-testid="dashboard-map">
      <span>{sourcePoint ? `map-source ${sourcePoint.lat}` : 'map-no-source'}</span>
      <span>{dangerPolygon ? 'map-polygon' : 'map-no-polygon'}</span>
    </div>
  ),
}))

const api = vi.hoisted(() => ({
  getCitizenReports: vi.fn().mockResolvedValue([
    { reportId: 'rpt-1', title: 'Smoke near ridge', latitude: 11.02, longitude: 76.95, reportedAt: '2026-09-01T08:00:00Z' },
  ]),
  getFires: vi.fn().mockResolvedValue([
    { fireId: 'fd-9', latitude: 11.03, longitude: 76.96, detectedAt: '2026-09-01T08:00:00Z', confidence: 'high', satellite: 'VIIRS' },
  ]),
  getActiveIncidents: vi.fn().mockResolvedValue([
    { incidentId: 'inc-1', fireId: 'fd-9', status: 'VERIFIED', priority: 'CRITICAL', latitude: 11.03, longitude: 76.96, osatelliteDetectedAt: null, createdAt: '2026-09-01T08:00:00Z' },
  ]),
  getCitizenReportImageVerification: vi.fn().mockResolvedValue({ status: 'FIRE', confidence: 0.91, model: 'fire_cnn_v1', isFire: true, explanation: '' }),
  getNearbyFires: vi.fn().mockResolvedValue([{ fireId: 'fd-9', latitude: 11.03, longitude: 76.96, confidence: 'high', satellite: 'VIIRS', instrument: 'VIIRS' }]),
  getFirmsActiveFires: vi.fn().mockResolvedValue({
    status: 'ok', provider: 'NASA FIRMS', product: 'VIIRS_SNPP_NRT', count: 1,
    retrievedAt: '2026-09-01T09:00:00Z', staleOmitted: 0, spatiallyFilteredOut: 0,
    observations: [{ fireId: 'fd-9', latitude: 11.03, longitude: 76.96, confidence: 'high', satellite: 'VIIRS', instrument: 'VIIRS', detectedAt: '2026-09-01T08:00:00Z', detectionAgeHours: 1.0 }],
    capability: { enabled: true, configured: true, provider: 'NASA FIRMS' },
  }),
  getFirmsCapability: vi.fn().mockResolvedValue({ enabled: true, configured: true, provider: 'NASA FIRMS', defaultArea: '76.0,8.0,80.5,13.5' }),
  confirmFire: vi.fn().mockResolvedValue({
    verdict: 'CONFIRMED', currentFireEvidence: true, futureRisk: false,
    policyVersion: 'confirmation-policy-v1',
    cnn: { status: 'FIRE', confidence: 0.91, model: 'fire_cnn_v1', isFire: true },
    satellite: { status: 'FRESH', hotspotsConsidered: 1, nearestDistanceKm: 0.4 },
    bilstm: null,
    incidentStatusSuggestion: 'VERIFIED',
  }),
  predictSpread: vi.fn().mockResolvedValue({
    modelVersion: 'spread-vector-v1', spreadDistanceKm: 2.5, spreadDirectionFromDegrees: 30,
    dangerZonePolygon: { type: 'Polygon', coordinates: [[[76.9, 11.0], [77.0, 11.0], [76.95, 11.05], [76.9, 11.0]]] },
    assumptions: ['PREDICTED / ESTIMATED spread.'],
    warnings: ['Neutral defaults used.'],
    inputMetadata: { provided: { vegetation: null }, defaults: {} },
  }),
  evaluateGeofence: vi.fn().mockResolvedValue({ status: 'OK', totalRegistered: 5, evaluated: 5, inside: 2, outside: 3, invalidUsers: 0, consentExcluded: 1, eligibleForAlert: 2, users: [{ id: 'u1', name: 'A', role: 'villager', district: 'Nilgiris', status: 'INSIDE' }], warnings: [] }),
  sendSmsNotify: vi.fn().mockResolvedValue({ status: 'OK', dryRun: true, provider: 'dryrun', totalEvaluated: 5, eligibleRecipients: 2, sentCount: 2, skippedCount: 0, failedCount: 0, duplicateCount: 0, disabledCount: 0, notifications: [{ id: 'n1', recipientId: 'u1', recipientDisplay: 'A', status: 'DRY_RUN', phoneMasked: '+91********10' }] }),
  createDispatch: vi.fn().mockResolvedValue({ status: 'DISPATCH_RECOMMENDED', dispatchStatus: 'RECOMMENDED', priority: 'CRITICAL', assignmentSimulated: true, humanReviewRequired: false, recommendedResource: { resourceId: 'R1', name: 'Station A', resourceType: 'FIRE_STATION', distanceKm: 2.05, availabilityStatus: 'AVAILABLE', source: 'Tamil Nadu FRS', contactExcluded: true }, reason: 'Nearest eligible resource.', responseResourceSummary: { ranked: [], count: 0 } }),
  evaluateRoadRisk: vi.fn().mockResolvedValue({ status: 'NO_ROAD_DATA', policyVersion: 'road-risk-policy-v1', bufferKm: 1.0, results: [], warnings: ['No road data was provided or resolvable — no roads evaluated.'], notice: 'Decision-support recommendation; not an official closure order.' }),
  getBlockchainVerify: vi.fn().mockResolvedValue({ valid: true, blocksChecked: 3, invalidBlock: null, reason: null }),
  getBlockchainRecords: vi.fn().mockResolvedValue([{ id: 'bk-9', action: 'verify_fire', currentHash: '0xaa', ethereumTxHash: null, status: 'pending' }]),
  getEthereumCapability: vi.fn().mockResolvedValue({ configured: true, dryRun: true, broadcastEnabled: false, chainId: 11155111 }),
}))

vi.mock('../services/api', () => api)

import EmergencyIntelligence from './EmergencyIntelligence'

async function waitForLists() {
  await waitFor(() => expect(api.getCitizenReports).toHaveBeenCalled())
}

describe('EmergencyIntelligence dashboard', () => {
  it('renders all nine workflow sections and the guided pipeline', async () => {
    render(<EmergencyIntelligence />)
    await waitForLists()
    expect(screen.getByTestId('intelligence-dashboard')).toBeInTheDocument()
    for (const label of ['Incident', 'Verify', 'Confirm', 'Fire Spread', 'Geo-Fence', 'SMS', 'Responder', 'Road Risk', 'Blockchain', 'Map']) {
      expect(screen.getAllByText(label, { exact: false }).length).toBeGreaterThan(0)
    }
    for (const id of ['report', 'verify', 'confirm', 'spread', 'geofence', 'sms', 'responder', 'road-risk', 'blockchain']) {
      expect(screen.getByTestId(`wf-${id}`)).toBeInTheDocument()
    }
  })

  it('uses a responsive layout that degrades to one column on mobile', async () => {
    render(<EmergencyIntelligence />)
    await waitForLists()
    const dashboard = screen.getByTestId('intelligence-dashboard')
    expect(dashboard.querySelector('.grid')).toHaveClass('grid-cols-1')
    expect(dashboard.querySelector('.grid')).toHaveClass('lg:grid-cols-3')
  })

  it('walks the full workflow end-to-end and renders real backend data', async () => {
    render(<EmergencyIntelligence />)
    await waitForLists()

    fireEvent.change(screen.getByLabelText('Select source'), { target: { value: 'rpt-1' } })
    await waitFor(() => expect(screen.getByTestId('incident-detail')).toHaveTextContent('rpt-1'))
    expect(screen.getByTestId('wf-report')).toHaveAttribute('data-state', 'done')

    fireEvent.click(screen.getByRole('button', { name: 'Verify image (CNN)' }))
    await waitFor(() => expect(screen.getByTestId('cnn-result')).toHaveTextContent('fire_cnn_v1'))

    fireEvent.click(screen.getByRole('button', { name: 'Run confirmation' }))
    await waitFor(() => expect(screen.getAllByTestId('pill-CONFIRMED').length).toBeGreaterThan(0))

    fireEvent.change(screen.getByLabelText('Elapsed hours'), { target: { value: '3' } })
    fireEvent.change(screen.getByLabelText('Wind speed (km/h)'), { target: { value: '8' } })
    fireEvent.click(screen.getByRole('button', { name: 'Predict spread' }))
    await waitFor(() => expect(screen.getByTestId('spread-result')).toHaveTextContent('spread-vector-v1'))
    expect(screen.getByTestId('danger-zone-indicator')).toHaveTextContent('NOT an official evacuation boundary')

    fireEvent.click(screen.getByRole('button', { name: 'Evaluate geofence' }))
    await waitFor(() => expect(screen.getByTestId('pill-INSIDE')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Notify users' }))
    await waitFor(() => expect(screen.getByTestId('sms-dryrun-badge')).toBeInTheDocument())
    expect(screen.getByTestId('sms-result')).toHaveTextContent('+91********10')

    fireEvent.click(screen.getByRole('button', { name: 'Evaluate dispatch' }))
    await waitFor(() => expect(screen.getByText(/Dispatch needs a fire or incident reference/)).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Evaluate roads' }))
    await waitFor(() => expect(screen.getByTestId('no-road-data')).toBeInTheDocument())

    fireEvent.click(screen.getByRole('button', { name: 'Verify chain' }))
    await waitFor(() => expect(screen.getByTestId('blockchain-result')).toHaveTextContent('bk-9'))

    expect(screen.getByTestId('dashboard-map')).toHaveTextContent('map-polygon')
  })

  it('renders a simulated dispatch recommendation for a satellite-fire source', async () => {
    render(<EmergencyIntelligence />)
    await waitForLists()
    fireEvent.click(screen.getByRole('button', { name: 'Satellite fire' }))
    const select = screen.getByLabelText('Select source')
    fireEvent.change(select, { target: { value: 'fd-9' } })
    await waitFor(() => expect(screen.getByTestId('incident-detail')).toHaveTextContent('fd-9'))
    fireEvent.click(screen.getByRole('button', { name: 'Evaluate dispatch' }))
    await waitFor(() => expect(screen.getByTestId('dispatch-simulated-badge')).toBeInTheDocument())
    expect(screen.getByTestId('dispatch-result')).toHaveTextContent('Station A')
  })

  it('gates dependent steps until a danger-zone polygon exists', async () => {
    api.evaluateGeofence.mockClear()
    render(<EmergencyIntelligence />)
    await waitForLists()
    fireEvent.click(screen.getByRole('button', { name: 'Evaluate geofence' }))
    expect(api.evaluateGeofence).not.toHaveBeenCalled()
    const section = screen.getByText('5 · Geo-Fence / Public Safety').closest('section')
    expect(section).toHaveTextContent('Run PREDICT SPREAD first')
  })

  it('renders an error state for a failed step without crashing the page', async () => {
    api.predictSpread.mockRejectedValueOnce(new Error('spread engine down'))
    render(<EmergencyIntelligence />)
    await waitForLists()
    fireEvent.change(screen.getByLabelText('Select source'), { target: { value: 'rpt-1' } })
    await waitFor(() => expect(screen.getByTestId('incident-detail')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Predict spread' }))
    await waitFor(() => expect(screen.getByTestId('step-error')).toBeInTheDocument())
    expect(screen.getByTestId('step-error')).toHaveTextContent('Spread prediction unavailable')
    expect(screen.getByTestId('intelligence-dashboard')).toBeInTheDocument()
  })

  it('renders demo roads and the emergency-access warning when the backend returns roads', async () => {
    api.evaluateRoadRisk.mockResolvedValueOnce({
      status: 'OK', policyVersion: 'road-risk-policy-v1', bufferKm: 1.0,
      results: [
        { roadId: 'DEMO-ROAD-01', roadName: 'Demo Forest Road 01', roadStatus: 'EVALUATED', riskStatus: 'ROAD_AT_RISK', closureRecommendation: 'CLOSURE_RECOMMENDED', intersectsDangerZone: true, distanceToDangerZoneKm: 0, isDemo: true, source: 'DEMONSTRATION DATA', emergencyAccessWarning: true, warnings: [], reason: 'Road crosses the predicted danger-zone polygon.' },
      ],
      warnings: [], notice: 'Decision-support recommendation; not an official closure order.',
    })
    render(<EmergencyIntelligence />)
    await waitForLists()
    fireEvent.change(screen.getByLabelText('Select source'), { target: { value: 'rpt-1' } })
    await waitFor(() => expect(screen.getByTestId('incident-detail')).toBeInTheDocument())
    fireEvent.change(screen.getByLabelText('Elapsed hours'), { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Predict spread' }))
    await waitFor(() => expect(screen.getByTestId('spread-result')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Evaluate roads' }))
    await waitFor(() => expect(screen.getByTestId('road-risk-result')).toBeInTheDocument())
    expect(screen.getByTestId('demo-road-label')).toBeInTheDocument()
    expect(screen.getByTestId('pill-ROAD_AT_RISK')).toBeInTheDocument()
    expect(screen.getByTestId('emergency-access-warning')).toBeInTheDocument()
    const roadCard = screen.getByTestId('road-risk-result')
    expect(roadCard.textContent).not.toMatch(/officially closed|legal closure/i)
  })

  it('keeps the NO_ROAD_DATA state when no roads exist', async () => {
    render(<EmergencyIntelligence />)
    await waitForLists()
    fireEvent.change(screen.getByLabelText('Select source'), { target: { value: 'rpt-1' } })
    await waitFor(() => expect(screen.getByTestId('incident-detail')).toBeInTheDocument())
    fireEvent.change(screen.getByLabelText('Elapsed hours'), { target: { value: '3' } })
    fireEvent.click(screen.getByRole('button', { name: 'Predict spread' }))
    await waitFor(() => expect(screen.getByTestId('spread-result')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: 'Evaluate roads' }))
    await waitFor(() => expect(screen.getByTestId('no-road-data')).toBeInTheDocument())
    expect(screen.getByTestId('road-risk-result')).toHaveTextContent('not an official closure order')
  })

  it('renders blockchain verification state', async () => {
    render(<EmergencyIntelligence />)
    await waitForLists()
    fireEvent.click(screen.getByRole('button', { name: 'Verify chain' }))
    await waitFor(() => expect(screen.getByTestId('blockchain-result')).toBeInTheDocument())
    expect(screen.getByTestId('blockchain-result')).toHaveTextContent('valid')
    expect(screen.getByTestId('blockchain-result')).toHaveTextContent('dry-run')
  })
})