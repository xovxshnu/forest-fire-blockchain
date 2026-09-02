import { describe, expect, it } from 'vitest'
import {
  VERDICTS,
  ROAD_RISK_META,
  toneClasses,
  fmtKm,
  fmtCount,
  shortHash,
  splitWords,
} from './dashboard'

describe('dashboard vocabulary helpers', () => {
  it('exposes every exact backend confirmation verdict', () => {
    expect(Object.keys(VERDICTS).sort()).toEqual([
      'CONFIRMED',
      'FUTURE_RISK',
      'NEEDS_CONFIRMATION',
      'NO_CURRENT_FIRE_EVIDENCE',
      'PROBABLE',
      'UNAVAILABLE',
    ])
    expect(VERDICTS.FUTURE_RISK.label).toContain('Future')
    expect(VERDICTS.CONFIRMED.tone).toBe('critical')
  })

  it('exposes exact road-risk vocabulary without renaming', () => {
    expect(Object.keys(ROAD_RISK_META).sort()).toEqual([
      'MONITOR',
      'NO_CURRENT_ROAD_RISK',
      'NO_ROAD_DATA',
      'ROAD_AT_RISK',
    ])
  })

  it('toneClasses falls back to neutral for unknown tones', () => {
    expect(toneClasses('critical').border).toContain('risk-critical')
    expect(toneClasses('bogus')).toEqual(toneClasses('neutral'))
  })

  it('formats distances honestly and never lies with —', () => {
    expect(fmtKm(2.05)).toBe('2.05 km')
    expect(fmtKm(0)).toBe('0.00 km')
    expect(fmtKm(null)).toBe('—')
    expect(fmtKm(undefined)).toBe('—')
    expect(fmtCount(12)).toBe('12')
    expect(fmtCount(null)).toBe('—')
  })

  it('shortens hashes only for display, preserving the supplied value', () => {
    expect(shortHash('abc123')).toBe('abc123')
    expect(shortHash('0x9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08')).toContain('…')
    expect(shortHash(null)).toBeNull()
  })

  it('splits underscore/hyphen vocabulary into readable words', () => {
    expect(splitWords('NO_CURRENT_ROAD_RISK')).toBe('no current road risk')
    expect(splitWords('needs-confirmation')).toBe('needs confirmation')
  })
})