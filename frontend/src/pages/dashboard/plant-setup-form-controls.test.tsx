import { describe, expect, it } from 'vitest'
import { jsonResponse } from '../../test/dashboardFixtures'
import { saveErrorMessage } from './plant-setup-form-controls'

describe('saveErrorMessage', () => {
  it('names the business rule when the API rejects a future commissioning month (DQ-002)', async () => {
    const response = jsonResponse({ detail: 'commissioned_on_in_future' }, 422)

    expect(await saveErrorMessage(response)).toBe('O mês de ligação não pode estar no futuro.')
  })

  it('keeps the generic message for schema errors and unknown codes', async () => {
    const schema = jsonResponse({ detail: [{ loc: ['body', 'dc_capacity_kwp'], msg: 'x' }] }, 422)
    const unknown = jsonResponse({ detail: 'something_else' }, 422)
    const notJson = new Response('oops', { status: 422 })
    const generic = 'Algum valor está fora do permitido. Revise os campos e tente de novo.'

    expect(await saveErrorMessage(schema)).toBe(generic)
    expect(await saveErrorMessage(unknown)).toBe(generic)
    expect(await saveErrorMessage(notJson)).toBe(generic)
  })

  it('maps permission and missing plant before reading the body', async () => {
    expect(await saveErrorMessage(jsonResponse({}, 403))).toMatch(/permissão/)
    expect(await saveErrorMessage(jsonResponse({}, 404))).toBe('Usina não encontrada.')
  })
})
