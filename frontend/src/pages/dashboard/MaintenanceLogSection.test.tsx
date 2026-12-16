import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { jsonResponse, maintenanceEventsPayload } from '../../test/dashboardFixtures'
import { parseMaintenanceEvents } from '../../lib/dashboard/maintenance-contracts'

vi.mock('../../env', () => ({ API_BASE_URL: '' }))

const ME = (role: 'ADMIN' | 'READ') => ({
  username: 'dono',
  role,
  organization_name: 'Casa',
  is_platform_operator: false,
})

const DATA = parseMaintenanceEvents(maintenanceEventsPayload)
const EVENT_ID = maintenanceEventsPayload.events[0].id

async function renderSection(options: {
  role?: 'ADMIN' | 'READ'
  data?: ReturnType<typeof parseMaintenanceEvents> | null
  error?: string | null
  add?: () => Promise<Response>
  remove?: () => Promise<Response>
}) {
  vi.resetModules()
  vi.doMock('../../lib/api', () => ({ fetchMe: vi.fn(async () => jsonResponse(ME(options.role ?? 'ADMIN'))) }))
  const api = {
    addMaintenanceEvent: vi.fn(options.add ?? (async () => jsonResponse({ id: 'novo' }, 201))),
    deleteMaintenanceEvent: vi.fn(options.remove ?? (async () => new Response(null, { status: 204 }))),
  }
  vi.doMock('../../lib/dashboard/maintenance-api', () => api)
  const { MaintenanceLogSection } = await import('./MaintenanceLogSection')
  const { MeProvider } = await import('../../contexts/MeContext')
  const onChanged = vi.fn()
  const onRetry = vi.fn()
  render(
    <MeProvider>
      <MaintenanceLogSection
        plantId="p1"
        data={options.data === undefined ? DATA : options.data}
        loading={false}
        error={options.error ?? null}
        onRetry={onRetry}
        onChanged={onChanged}
      />
    </MeProvider>,
  )
  return { api, onChanged, onRetry }
}

afterEach(() => {
  cleanup()
  vi.doUnmock('../../lib/api')
  vi.doUnmock('../../lib/dashboard/maintenance-api')
})

describe('MaintenanceLogSection (ADR-112)', () => {
  it('lists each entry with its before/after result', async () => {
    await renderSection({ role: 'READ' })

    const list = screen.getByRole('list', { name: 'Manutenções registradas' })
    expect(within(list).getByText('Limpeza de 29/07/2026 (lavou com água)')).toBeInTheDocument()
    expect(
      within(list).getByText('Na semana depois, a usina aproveitou o sol 20% melhor que nas duas semanas antes.'),
    ).toBeInTheDocument()
  })

  it('only admins see the form and the remove button', async () => {
    await renderSection({ role: 'READ' })

    expect(await screen.findByText('Seu perfil pode consultar o diário; só administradores registram.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Registrar manutenção' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Remover/ })).not.toBeInTheDocument()
  })

  it('records a cleaning with date, kind and note, then refreshes', async () => {
    const { api, onChanged } = await renderSection({})

    await screen.findByRole('button', { name: 'Registrar manutenção' })
    fireEvent.change(screen.getByLabelText('Dia do serviço'), { target: { value: '2026-12-01' } })
    fireEvent.change(screen.getByLabelText('Tipo'), { target: { value: 'TECHNICIAN_VISIT' } })
    fireEvent.change(screen.getByLabelText('Observação (opcional)'), { target: { value: '  trocou o disjuntor ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Registrar manutenção' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1))
    expect(api.addMaintenanceEvent).toHaveBeenCalledWith('p1', {
      occurred_on: '2026-12-01',
      kind: 'TECHNICIAN_VISIT',
      note: 'trocou o disjuntor',
    })
    expect(screen.getByRole('status')).toHaveTextContent('Visita técnica registrada.')
    expect(screen.getByLabelText('Observação (opcional)')).toHaveValue('')
  })

  it('sends no note when the field is blank and explains a rejected date', async () => {
    const { api, onChanged } = await renderSection({
      add: async () => jsonResponse({ detail: 'maintenance_date_in_future' }, 422),
    })

    await screen.findByRole('button', { name: 'Registrar manutenção' })
    fireEvent.change(screen.getByLabelText('Dia do serviço'), { target: { value: '2026-12-01' } })
    fireEvent.click(screen.getByRole('button', { name: 'Registrar manutenção' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('O dia do serviço não pode estar no futuro.')
    expect(api.addMaintenanceEvent).toHaveBeenCalledWith('p1', { occurred_on: '2026-12-01', kind: 'CLEANING', note: null })
    expect(onChanged).not.toHaveBeenCalled()
  })

  it('blocks an empty date and leaves the future check to the plant timezone on the server', async () => {
    const { api } = await renderSection({})

    await screen.findByRole('button', { name: 'Registrar manutenção' })
    expect(screen.getByLabelText('Dia do serviço')).not.toHaveAttribute('max')
    fireEvent.change(screen.getByLabelText('Dia do serviço'), { target: { value: '' } })
    fireEvent.click(screen.getByRole('button', { name: 'Registrar manutenção' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Informe o dia do serviço.')
    expect(api.addMaintenanceEvent).not.toHaveBeenCalled()

    fireEvent.change(screen.getByLabelText('Dia do serviço'), { target: { value: '2026-12-17' } })
    fireEvent.click(screen.getByRole('button', { name: 'Registrar manutenção' }))
    await waitFor(() => expect(api.addMaintenanceEvent).toHaveBeenCalledTimes(1))
  })

  it('ignores a save that finishes after the section is gone', async () => {
    let finish: (response: Response) => void = () => {}
    const { onChanged } = await renderSection({
      add: () => new Promise<Response>((resolve) => (finish = resolve)),
    })

    await screen.findByRole('button', { name: 'Registrar manutenção' })
    fireEvent.click(screen.getByRole('button', { name: 'Registrar manutenção' }))
    cleanup()
    finish(jsonResponse({ id: 'novo' }, 201))
    await new Promise((resolve) => setTimeout(resolve, 0))

    expect(onChanged).not.toHaveBeenCalled()
  })

  it('removes an entry only after confirming', async () => {
    const { api, onChanged } = await renderSection({})

    fireEvent.click(await screen.findByRole('button', { name: 'Remover Limpeza de 29/07/2026 (lavou com água)' }))
    expect(api.deleteMaintenanceEvent).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar' }))
    expect(screen.queryByText('Remover este registro?')).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Remover Limpeza de 29/07/2026 (lavou com água)' }))
    fireEvent.click(screen.getByRole('button', { name: 'Sim, remover' }))

    await waitFor(() => expect(onChanged).toHaveBeenCalledTimes(1))
    expect(api.deleteMaintenanceEvent).toHaveBeenCalledWith('p1', EVENT_ID)
  })

  it('shows an empty state and a retryable error', async () => {
    await renderSection({ data: { ...DATA, events: [] } })
    expect(screen.getByText('Nenhuma manutenção registrada ainda.')).toBeInTheDocument()
    cleanup()

    const { onRetry } = await renderSection({ data: null, error: 'Erro ao buscar o diário de manutenção.' })
    fireEvent.click(screen.getByRole('button', { name: /Tentar/ }))
    expect(onRetry).toHaveBeenCalledTimes(1)
  })
})
