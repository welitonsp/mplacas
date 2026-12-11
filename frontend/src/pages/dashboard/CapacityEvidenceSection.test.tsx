import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { jsonResponse } from '../../test/dashboardFixtures'
import type { PlantSetup } from '../../lib/dashboard/plant-setup-contracts'

vi.mock('../../env', () => ({ API_BASE_URL: '' }))

const EVIDENCE = {
  id: 'e1',
  device_id: 'd1',
  valid_from: '2026-01-01',
  valid_until: '2026-07-01',
  max_ac_output_kw: '5.000',
  evidence_ref: 'Datasheet SUN-5K',
  timezone: 'America/Sao_Paulo',
}

const ME = (role: 'ADMIN' | 'READ') => ({
  username: 'dono',
  role,
  organization_name: 'Casa',
  is_platform_operator: false,
})

function setup(devices: PlantSetup['devices']): PlantSetup {
  return { plantId: 'p1', devices, deviceCount: devices.length } as PlantSetup
}

const ONE_DEVICE = [{ deviceId: 'd1', serialNumber: 'INV-1', dcCapacityKwp: '5.4', acCapacityKw: '5' }]

async function renderSection(options: {
  role?: 'ADMIN' | 'READ'
  devices?: PlantSetup['devices']
  history?: unknown[]
  add?: () => Promise<Response>
}) {
  vi.resetModules()
  const api = {
    fetchMe: vi.fn(async () => jsonResponse(ME(options.role ?? 'ADMIN'))),
    fetchCapacityEvidence: vi.fn(async () => jsonResponse(options.history ?? [])),
    addCapacityEvidence: vi.fn(options.add ?? (async () => jsonResponse(EVIDENCE, 201))),
  }
  vi.doMock('../../lib/api', () => api)
  const { CapacityEvidenceSection } = await import('./CapacityEvidenceSection')
  const { MeProvider } = await import('../../contexts/MeContext')
  render(
    <MeProvider>
      <CapacityEvidenceSection setup={setup(options.devices ?? ONE_DEVICE)} />
    </MeProvider>,
  )
  return api
}

function fill(values: Record<string, string>) {
  for (const [label, value] of Object.entries(values)) {
    fireEvent.change(screen.getByLabelText(label), { target: { value } })
  }
}

function submit() {
  fireEvent.click(screen.getByRole('button', { name: 'Registrar evidência' }))
}

afterEach(() => {
  cleanup()
  vi.doUnmock('../../lib/api')
})

describe('CapacityEvidenceSection (DQ-003)', () => {
  it('shows AC and DC side by side, the history, and never prefills the value', async () => {
    await renderSection({ history: [EVIDENCE] })

    expect(screen.getByText('Placas ligadas a ele (DC)')).toBeInTheDocument()
    expect(screen.getByText('5,4 kWp')).toBeInTheDocument()
    expect(screen.getByText('Nominal do inversor (AC)')).toBeInTheDocument()
    expect(await screen.findByText('01/01/2026 a 30/06/2026')).toBeInTheDocument()
    expect(screen.getByText('Documento: Datasheet SUN-5K')).toBeInTheDocument()
    expect(await screen.findByLabelText('Potência AC máxima comprovada (kW)')).toHaveValue('')
  })

  it('explains the empty history without presuming a limit', async () => {
    await renderSection({ history: [] })

    expect(await screen.findByText(/Nenhuma evidência registrada para este inversor/)).toBeInTheDocument()
  })

  it('lets a READ profile see the history but not register', async () => {
    await renderSection({ role: 'READ', history: [EVIDENCE] })

    expect(await screen.findByText(/só administradores registram evidências/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Registrar evidência' })).not.toBeInTheDocument()
  })

  it('sends the inclusive last day as the exclusive valid_until and refreshes the history', async () => {
    const api = await renderSection({ history: [] })
    await screen.findByRole('button', { name: 'Registrar evidência' })

    fill({
      'Potência AC máxima comprovada (kW)': '4,6',
      'Documento que comprova': 'Parecer de acesso 123',
      'Primeiro dia de vigência': '2026-07-01',
      'Último dia de vigência': '2026-12-31',
    })
    submit()

    await waitFor(() => expect(api.addCapacityEvidence).toHaveBeenCalled())
    expect(api.addCapacityEvidence).toHaveBeenCalledWith('p1', 'd1', {
      valid_from: '2026-07-01',
      valid_until: '2027-01-01',
      max_ac_output_kw: '4.600',
      evidence_ref: 'Parecer de acesso 123',
    })
    expect(await screen.findByText('Evidência registrada.')).toBeInTheDocument()
    await waitFor(() => expect(api.fetchCapacityEvidence).toHaveBeenCalledTimes(2))
  })

  it('blocks an overlapping period before sending', async () => {
    const api = await renderSection({ history: [EVIDENCE] })
    await screen.findByRole('button', { name: 'Registrar evidência' })

    fill({
      'Potência AC máxima comprovada (kW)': '5',
      'Documento que comprova': 'Datasheet',
      'Primeiro dia de vigência': '2026-06-30',
      'Último dia de vigência': '2026-12-31',
    })
    submit()

    expect(await screen.findByRole('alert')).toHaveTextContent('cruza a evidência de 01/01/2026 a 30/06/2026')
    expect(api.addCapacityEvidence).not.toHaveBeenCalled()
  })

  it.each([
    [409, { detail: 'invalid or overlapping capacity evidence' }, /se sobrepõe/],
    [422, { detail: 'capacity_implausible_for_installed_dc' }, /mais que o dobro da potência das placas/],
    [422, { detail: 'capacity_exceeds_device_ac_rating' }, /nominal AC deste inversor/],
    [422, { detail: [{ msg: 'schema' }] }, /fora do permitido/],
    [403, { detail: 'forbidden' }, /não tem permissão/],
  ])('maps a %s response to a specific message', async (status, body, message) => {
    await renderSection({ history: [], add: async () => jsonResponse(body, status) })
    await screen.findByRole('button', { name: 'Registrar evidência' })

    fill({
      'Potência AC máxima comprovada (kW)': '5',
      'Documento que comprova': 'Datasheet',
      'Primeiro dia de vigência': '2026-01-01',
      'Último dia de vigência': '2026-01-31',
    })
    submit()

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
  })

  it('validates the form locally before calling the API', async () => {
    const api = await renderSection({ history: [] })
    await screen.findByRole('button', { name: 'Registrar evidência' })

    fill({ 'Potência AC máxima comprovada (kW)': '0' })
    submit()
    expect(await screen.findByRole('alert')).toHaveTextContent(/maior que zero/)

    fill({
      'Potência AC máxima comprovada (kW)': '5',
      'Documento que comprova': 'Datasheet',
      'Primeiro dia de vigência': '2026-02-01',
      'Último dia de vigência': '2026-01-01',
    })
    submit()
    expect(await screen.findByRole('alert')).toHaveTextContent(/não pode ser antes do primeiro/)
    expect(api.addCapacityEvidence).not.toHaveBeenCalled()
  })

  it('switches inverter and loads that inverter history only', async () => {
    const api = await renderSection({
      devices: [...ONE_DEVICE, { deviceId: 'd2', serialNumber: 'INV-2', dcCapacityKwp: null, acCapacityKw: null }],
    })
    await screen.findByRole('button', { name: 'Registrar evidência' })

    fireEvent.change(screen.getByLabelText('Inversor'), { target: { value: 'd2' } })

    await waitFor(() => expect(api.fetchCapacityEvidence).toHaveBeenLastCalledWith('p1', 'd2'))
    const ratings = screen.getByText('Placas ligadas a ele (DC)').closest('dl') as HTMLElement
    expect(within(ratings).getAllByText('não informada')).toHaveLength(2)
  })

  it('says when the plant has no inverter yet', async () => {
    await renderSection({ devices: [] })

    expect(screen.getByText(/Nenhum inversor vinculado a esta usina ainda/)).toBeInTheDocument()
  })
})
