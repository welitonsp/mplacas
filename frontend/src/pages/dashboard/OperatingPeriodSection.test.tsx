import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { jsonResponse } from '../../test/dashboardFixtures'
import type { PlantSetup } from '../../lib/dashboard/plant-setup-contracts'

vi.mock('../../env', () => ({ API_BASE_URL: '' }))

const DEVICES = [{ deviceId: 'd1', serialNumber: 'INV-1', dcCapacityKwp: null, acCapacityKw: null }]
const ME = (role: 'ADMIN' | 'READ') => ({ username: 'dono', role, organization_name: 'Casa', is_platform_operator: false })

async function renderSection(options: {
  role?: 'ADMIN' | 'READ'
  periods?: unknown[]
  update?: () => Promise<Response>
  devices?: PlantSetup['devices']
}) {
  vi.resetModules()
  const api = {
    fetchMe: vi.fn(async () => jsonResponse(ME(options.role ?? 'ADMIN'))),
    fetchOperatingPeriods: vi.fn(async () =>
      jsonResponse(options.periods ?? [{ device_id: 'd1', active_from: null, retired_on: null }]),
    ),
    updateOperatingPeriod: vi.fn(
      options.update ?? (async () => jsonResponse({ device_id: 'd1', active_from: '2025-09-01', retired_on: null })),
    ),
  }
  vi.doMock('../../lib/api', () => api)
  const { OperatingPeriodSection } = await import('./OperatingPeriodSection')
  const { MeProvider } = await import('../../contexts/MeContext')
  const devices = options.devices ?? DEVICES
  render(
    <MeProvider>
      <OperatingPeriodSection setup={{ plantId: 'p1', devices, deviceCount: devices.length } as PlantSetup} />
    </MeProvider>,
  )
  return api
}

function setDates(first: string, last: string) {
  fireEvent.change(screen.getByLabelText('Primeiro dia em operação'), { target: { value: first } })
  fireEvent.change(screen.getByLabelText('Último dia em operação (vazio se ainda opera)'), { target: { value: last } })
}

afterEach(() => {
  cleanup()
  vi.doUnmock('../../lib/api')
})

describe('OperatingPeriodSection (INT-002)', () => {
  it('explains the default when no dates are informed and never prefills them', async () => {
    await renderSection({})

    expect(await screen.findByText(/considerado em operação desde a primeira leitura\./)).toBeInTheDocument()
    expect(await screen.findByLabelText('Primeiro dia em operação')).toHaveValue('')
  })

  it('saves the start date without confirmation', async () => {
    const api = await renderSection({})
    await screen.findByRole('button', { name: 'Salvar datas' })

    setDates('2025-09-01', '')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar datas' }))

    await waitFor(() =>
      expect(api.updateOperatingPeriod).toHaveBeenCalledWith('p1', 'd1', { active_from: '2025-09-01', retired_on: null }),
    )
    expect(await screen.findByText('Datas de operação salvas.')).toBeInTheDocument()
  })

  it('asks for confirmation before retiring and sends the exclusive end day', async () => {
    const api = await renderSection({})
    await screen.findByRole('button', { name: 'Salvar datas' })

    setDates('2025-09-01', '2025-12-31')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar datas' }))

    expect(await screen.findByRole('alertdialog')).toHaveTextContent('A partir de 01/01/2026')
    expect(api.updateOperatingPeriod).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar e salvar' }))

    await waitFor(() =>
      expect(api.updateOperatingPeriod).toHaveBeenCalledWith('p1', 'd1', {
        active_from: '2025-09-01',
        retired_on: '2026-01-01',
      }),
    )
  })

  it('cancelling the confirmation sends nothing', async () => {
    const api = await renderSection({})
    await screen.findByRole('button', { name: 'Salvar datas' })
    setDates('2025-09-01', '2025-12-31')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar datas' }))

    fireEvent.click(await screen.findByRole('button', { name: 'Cancelar' }))

    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument()
    expect(api.updateOperatingPeriod).not.toHaveBeenCalled()
  })

  it('explains a conflict with existing readings (409)', async () => {
    await renderSection({ update: async () => jsonResponse({ detail: 'conflict' }, 409) })
    await screen.findByRole('button', { name: 'Salvar datas' })

    setDates('2026-01-01', '')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar datas' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(/contradizem leituras já registradas/)
  })

  it('blocks future dates and an end without a start locally', async () => {
    const api = await renderSection({})
    await screen.findByRole('button', { name: 'Salvar datas' })

    setDates('2999-01-01', '')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar datas' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/não podem estar no futuro/)

    setDates('', '2025-01-01')
    fireEvent.click(screen.getByRole('button', { name: 'Salvar datas' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/informe também o primeiro/)
    expect(api.updateOperatingPeriod).not.toHaveBeenCalled()
  })

  it('shows stored dates read-only for a READ profile', async () => {
    await renderSection({
      role: 'READ',
      periods: [{ device_id: 'd1', active_from: '2025-09-01', retired_on: '2026-01-01' }],
    })

    expect(await screen.findByText('Desde 01/09/2025 até 31/12/2025')).toBeInTheDocument()
    expect(screen.getByText('Fora de operação desde 01/01/2026.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Salvar datas' })).not.toBeInTheDocument()
  })

  it('renders nothing when the plant has no inverter', async () => {
    const { container } = { container: document.body }
    await renderSection({ devices: [] })
    expect(container.querySelector('#datas-operacao')).toBeNull()
  })
})
