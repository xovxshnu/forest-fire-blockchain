// @vitest-environment node
// Checks the static demo's in-browser logic against what the real backend does.
import { describe, it, expect, beforeEach, vi } from 'vitest'
import cases from './data/parity.json'
import recorded from './data/recorded.json'
import { fireProbability, predictFire } from './forest.js'
import { verifyChain, hashBlock } from './chain.js'
import { demoFetch } from './demoFetch.js'
import { reset, tamper, restore } from './store.js'

const call = async (url, options) => (await demoFetch(url, options)).json()
const post = (url, body) => call(url, { method: 'POST', body: JSON.stringify(body) })
const hot = { day: 15, month: 7, temperature: 35, humidity: 30, wind_speed: 18, rain: 0, ffmc: 92, dmc: 150, dc: 700, isi: 15, bui: 160 }
const wet = { day: 10, month: 6, temperature: 24, humidity: 85, wind_speed: 10, rain: 10, ffmc: 45, dmc: 4, dc: 15, isi: 0.8, bui: 4 }

beforeEach(() => reset())

describe('random forest port', () => {
  it(`matches scikit-learn and the backend risk policy on ${cases.length} inputs`, () => {
    expect(cases.length).toBeGreaterThanOrEqual(200)
    for (const { input, proba, expected } of cases) {
      expect(Math.abs(fireProbability(input) - proba)).toBeLessThan(1e-12)
      expect(predictFire(input)).toEqual({
        fireProbability: expected.fire_probability,
        predictedClass: expected.predicted_class,
        riskLevel: expected.risk_level,
      })
    }
  })

  it('rates a hot dry day CRITICAL and a wet day LOW', () => {
    expect(predictFire(hot).riskLevel).toBe('CRITICAL')
    expect(predictFire(wet).riskLevel).toBe('LOW')
  })
})

describe('ledger', () => {
  it('verifies the blocks hashed by the Python backend', async () => {
    expect(recorded.blocks.length).toBe(3)
    for (const block of recorded.blocks) expect(await hashBlock(block)).toBe(block.current_hash)
    expect(await verifyChain(recorded.blocks)).toMatchObject({ valid: true, blocks_checked: 3 })
  })

  it('appends a linked block and an alert for a CRITICAL prediction only', async () => {
    await post('/predict', wet)
    expect((await call('/blockchain/verify')).blocks_checked).toBe(3)
    await post('/predict', hot)
    expect(await call('/blockchain/verify')).toMatchObject({ valid: true, blocks_checked: 4 })
    const records = await call('/blockchain/records')
    expect((await call('/alerts')).at(-1).blockchainRecordId).toBe(records.at(-1).id)
  })

  it('detects tampering and recovers after a restore', async () => {
    tamper()
    expect(await call('/blockchain/verify')).toMatchObject({ valid: false, invalid_block: 1, reason: 'HASH_MISMATCH' })
    restore()
    expect((await call('/blockchain/verify')).valid).toBe(true)
  })

  it('detects a re-hashed edit through the broken link', async () => {
    const blocks = structuredClone(recorded.blocks)
    blocks[1].risk_level = 'LOW'
    blocks[1].current_hash = await hashBlock(blocks[1])
    expect(await verifyChain(blocks)).toMatchObject({ valid: false, invalid_block: 2, reason: 'PREVIOUS_HASH_MISMATCH' })
  })
})

describe('demo API', () => {
  it('never touches the network', async () => {
    const spy = vi.spyOn(globalThis, 'fetch')
    for (const url of ['/zones', '/alerts', '/monitoring/status', '/fires', '/incidents/active', '/citizen/reports',
      '/firms/active-fires?lat=11&lng=76', '/prevention-recommendation?zone_id=A-17']) {
      expect((await demoFetch(url)).ok).toBe(true)
    }
    expect(spy).not.toHaveBeenCalled()
    spy.mockRestore()
  })

  it('returns the zone prevention plan', async () => {
    const plan = await call('/prevention-recommendation?zone_id=A-17')
    expect(plan.preventionPriority).toBe('critical')
    expect(plan.recommended).toContain('Deploy patrol team')
  })

  it('replays the pipeline for the sample report only, as a dry run with no phone numbers', async () => {
    const here = { latitude: recorded.report.latitude, longitude: recorded.report.longitude }
    const { dangerZonePolygon } = await post('/spread/predict', here)
    const sms = await post('/sms/notify', { dangerZonePolygon })
    expect(sms.dryRun).toBe(true)
    expect(sms.notifications.every((n) => n.status === 'DRY_RUN' && n.phoneMasked === null)).toBe(true)
    expect((await demoFetch('/spread/predict', { method: 'POST', body: JSON.stringify({ latitude: 1, longitude: 1 }) })).status).toBe(501)
    expect((await call('/firms/active-fires?lat=11&lng=76')).status).toBe('unavailable')
  })

  it('stores a visitor report locally and claims no analysis for it', async () => {
    const form = new FormData()
    form.append('title', 'Smoke')
    form.append('latitude', '11.5')
    form.append('longitude', '76.5')
    const report = await call('/citizen/reports', { method: 'POST', body: form })
    expect(report.status).toBe('NEW')
    expect((await call('/citizen/reports')).map((r) => r.reportId)).toContain(report.reportId)
    const intel = await call(`/citizen/reports/${report.reportId}/intelligence`)
    expect(intel.imageVerification.status).toBe('UNAVAILABLE')
  })
})
