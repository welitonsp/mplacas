import { describe, expect, it } from 'vitest'
import * as publicContracts from './contracts'
import * as models from './contract-models'
import * as parsers from './contract-parsers'

describe('MPL-009 stable dashboard contract entry point', () => {
  it('preserves model helpers and parser identities', () => {
    expect(publicContracts.classifyExecutiveFailure).toBe(models.classifyExecutiveFailure)
    expect(publicContracts.parseExecutiveDashboard).toBe(parsers.parseExecutiveDashboard)
    expect(publicContracts.parseAnomalyDashboard).toBe(parsers.parseAnomalyDashboard)
    expect(publicContracts.parseAnomalyDaily).toBe(parsers.parseAnomalyDaily)
  })
})
