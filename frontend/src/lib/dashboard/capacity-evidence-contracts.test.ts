import { describe, expect, it } from 'vitest'
import {
  overlappingEvidence,
  parseCapacityEvidence,
  parseCapacityEvidenceList,
  shiftIsoDate,
} from './capacity-evidence-contracts'

const raw = {
  id: 'e1',
  device_id: 'd1',
  valid_from: '2026-01-01',
  valid_until: '2026-07-01',
  max_ac_output_kw: '5.000',
  evidence_ref: 'Datasheet SUN-5K',
  timezone: 'America/Sao_Paulo',
}

describe('capacity evidence contract (DQ-003)', () => {
  it('turns the exclusive valid_until into the inclusive last day', () => {
    const parsed = parseCapacityEvidence(raw)

    expect(parsed.validFrom).toBe('2026-01-01')
    expect(parsed.lastDay).toBe('2026-06-30')
    expect(parsed.maxAcOutputKw).toBe('5.000')
  })

  it('shifts calendar days across month, year and leap day without time zones', () => {
    expect(shiftIsoDate('2026-12-31', 1)).toBe('2027-01-01')
    expect(shiftIsoDate('2028-03-01', -1)).toBe('2028-02-29')
    expect(shiftIsoDate('2026-03-01', -1)).toBe('2026-02-28')
  })

  it('rejects malformed or impossible payloads instead of guessing', () => {
    expect(() => parseCapacityEvidence({ ...raw, valid_until: '2026-01-01' })).toThrow(/valid_until/)
    expect(() => parseCapacityEvidence({ ...raw, max_ac_output_kw: '0' })).toThrow(/max_ac_output_kw/)
    expect(() => parseCapacityEvidence({ ...raw, max_ac_output_kw: 'NaN' })).toThrow(/max_ac_output_kw/)
    expect(() => parseCapacityEvidence({ ...raw, valid_from: '01/01/2026' })).toThrow(/valid_from/)
    expect(() => parseCapacityEvidence({ ...raw, evidence_ref: ' ' })).toThrow(/evidence_ref/)
    expect(() => parseCapacityEvidence({ ...raw, valid_from: '2026-02-30' })).toThrow(/valid_from/)
    expect(() => parseCapacityEvidence({ ...raw, valid_until: '2026-13-01' })).toThrow(/valid_until/)
    expect(() => parseCapacityEvidenceList({})).toThrow()
  })

  it('sorts the history chronologically', () => {
    const list = parseCapacityEvidenceList([
      { ...raw, id: 'e2', valid_from: '2026-07-01', valid_until: '2027-01-01' },
      raw,
    ])
    expect(list.map((item) => item.id)).toEqual(['e1', 'e2'])
  })

  it('detects overlap with inclusive bounds, and accepts touching periods', () => {
    const existing = [parseCapacityEvidence(raw)] // 2026-01-01 .. 2026-06-30

    expect(overlappingEvidence(existing, '2026-06-30', '2026-12-31')?.id).toBe('e1')
    expect(overlappingEvidence(existing, '2025-12-01', '2026-01-01')?.id).toBe('e1')
    expect(overlappingEvidence(existing, '2026-07-01', '2026-12-31')).toBeNull()
    expect(overlappingEvidence(existing, '2025-01-01', '2025-12-31')).toBeNull()
  })
})

describe('operating period contract (INT-002)', () => {
  it('turns the exclusive retired_on into the inclusive last day', async () => {
    const { parseOperatingPeriods } = await import('./operating-period-contracts')
    expect(parseOperatingPeriods([{ device_id: 'd1', active_from: '2025-09-01', retired_on: '2026-01-01' }])).toEqual([
      { deviceId: 'd1', firstDay: '2025-09-01', lastDay: '2025-12-31' },
    ])
    expect(parseOperatingPeriods([{ device_id: 'd1', active_from: null, retired_on: null }])).toEqual([
      { deviceId: 'd1', firstDay: null, lastDay: null },
    ])
  })

  it('rejects an end without a start or before it', async () => {
    const { parseOperatingPeriods } = await import('./operating-period-contracts')
    expect(() => parseOperatingPeriods([{ device_id: 'd1', active_from: null, retired_on: '2026-01-01' }])).toThrow()
    expect(() =>
      parseOperatingPeriods([{ device_id: 'd1', active_from: '2026-01-01', retired_on: '2026-01-01' }]),
    ).toThrow()
    expect(() => parseOperatingPeriods({})).toThrow()
  })
})
