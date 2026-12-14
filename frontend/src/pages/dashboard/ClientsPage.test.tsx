import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { jsonResponse } from '../../test/dashboardFixtures'

vi.mock('../../env', () => ({ API_URL: 'https://api.example.test' }))

const fetchClients = vi.fn()
const createClient = vi.fn()
const reinviteClient = vi.fn()
const fetchClient = vi.fn()
const resetClientAccess = vi.fn()
const setClientActive = vi.fn()
vi.mock('../../lib/api', () => ({
  fetchClients: (...args: unknown[]) => fetchClients(...args),
  createClient: (...args: unknown[]) => createClient(...args),
  reinviteClient: (...args: unknown[]) => reinviteClient(...args),
  fetchClient: (...args: unknown[]) => fetchClient(...args),
  resetClientAccess: (...args: unknown[]) => resetClientAccess(...args),
  setClientActive: (...args: unknown[]) => setClientActive(...args),
}))

let meValue: { me: unknown; loading: boolean } = { me: null, loading: false }
vi.mock('../../contexts/MeContext', () => ({ useMe: () => meValue }))

import { ClientsPage } from './ClientsPage'

const OPERATOR = { username: 'dono@x.com', role: 'ADMIN', organizationName: 'Dono', isPlatformOperator: true }
const CLIENT = {
  organization_id: 'o1',
  name: 'Rogério',
  slug: 'rogerio',
  active: true,
  created_at: '2026-10-31T10:00:00Z',
  users: 0,
  plants: 0,
  connections: 0,
  admin_username: 'rogerio@x.com',
  invitation_pending_until: '2026-11-03T10:00:00Z',
  stage: 'CONVIDADO',
  last_success_at: null,
}

function renderPage() {
  return render(
    <MemoryRouter>
      <ClientsPage />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  fetchClient.mockReset()
  resetClientAccess.mockReset()
  setClientActive.mockReset()
  fetchClients.mockReset()
  createClient.mockReset()
  reinviteClient.mockReset()
})

describe('ClientsPage (ADR-093)', () => {
  it('cliente comum não vê a área nem chama a API', () => {
    meValue = { me: { ...OPERATOR, isPlatformOperator: false }, loading: false }
    renderPage()
    expect(screen.getByText('Esta área é só para o dono da plataforma.')).toBeInTheDocument()
    expect(fetchClients).not.toHaveBeenCalled()
  })

  it('convida e mostra o link uma vez, com o token no fragmento', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [] }))
    createClient.mockResolvedValue(
      jsonResponse(
        {
          organization_id: 'o1',
          name: 'Rogério',
          slug: 'rogerio',
          invitation: { username: 'rogerio@x.com', expires_at: '2026-11-03T10:00:00Z', token: 'tok-123' },
        },
        201,
      ),
    )
    renderPage()
    expect(await screen.findByText('Nenhum cliente ainda. Convide o primeiro no cartão Convidar cliente.')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Nome do cliente'), { target: { value: ' Rogério ' } })
    fireEvent.change(screen.getByLabelText('E-mail do cliente (vira o usuário dele)'), {
      target: { value: 'rogerio@x.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Gerar convite' }))

    const link = (await screen.findByLabelText('Link do convite')) as HTMLInputElement
    expect(createClient).toHaveBeenCalledWith({ name: 'Rogério', admin_username: 'rogerio@x.com' })
    expect(link.value).toMatch(/\/convite#token=tok-123$/)

    fireEvent.click(screen.getByRole('button', { name: 'Já enviei, fechar' }))
    expect(screen.queryByLabelText('Link do convite')).not.toBeInTheDocument()
    expect(document.body.innerHTML).not.toContain('tok-123')
  })

  it('valida o e-mail antes de enviar', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [] }))
    renderPage()
    fireEvent.change(screen.getByLabelText('Nome do cliente'), { target: { value: 'Rogério' } })
    fireEvent.change(screen.getByLabelText('E-mail do cliente (vira o usuário dele)'), { target: { value: 'sem-email' } })
    fireEvent.click(screen.getByRole('button', { name: 'Gerar convite' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('e-mail válido')
    expect(createClient).not.toHaveBeenCalled()
  })

  it('lista clientes e gera novo convite para quem ainda não entrou', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(
      jsonResponse({ items: [CLIENT, { ...CLIENT, organization_id: 'o2', name: 'Maria', users: 1, connections: 1, stage: 'RECEBENDO_DADOS' }] }),
    )
    reinviteClient.mockResolvedValue(
      jsonResponse(
        {
          organization_id: 'o1',
          invitation: { username: 'rogerio@x.com', expires_at: '2026-11-04T10:00:00Z', token: 'tok-novo' },
        },
        201,
      ),
    )
    renderPage()
    const list = await screen.findByRole('list', { name: 'Clientes' })
    expect(within(list).getByText('Convidado')).toBeInTheDocument()
    expect(within(list).getByText('Recebendo dados')).toBeInTheDocument()
    expect(within(list).queryByRole('button', { name: 'Gerar novo convite para Maria' })).not.toBeInTheDocument()

    fireEvent.click(within(list).getByRole('button', { name: 'Gerar novo convite para Rogério' }))
    const link = (await screen.findByLabelText('Link do convite')) as HTMLInputElement
    expect(reinviteClient).toHaveBeenCalledWith('o1')
    expect(link.value).toContain('tok-novo')
  })
})


function detailPayload(overrides: Record<string, unknown> = {}) {
  return {
    organization_id: 'o1',
    name: 'Rogério',
    active: true,
    created_at: '2026-10-31T10:00:00Z',
    stage: 'ENTROU',
    admin_username: 'rogerio@x.com',
    users: [{ username: 'rogerio@x.com', role: 'ADMIN', active: true, created_at: '2026-10-31T11:00:00Z' }],
    plants: [],
    connection: null,
    pending_link: null,
    activity: [
      {
        action: 'provider_account.verify_failed',
        outcome: 'FAILED',
        at: '2026-11-02T16:53:00Z',
        details: { provider: 'GROWATT', reason: 'provider_login_blocked' },
      },
      { action: 'invitations.accept', outcome: 'SUCCEEDED', at: '2026-10-31T11:00:00Z', details: {} },
    ],
    ...overrides,
  }
}

describe('ClientsPage — ficha do cliente (ADR-095)', () => {
  it('abre a ficha com etapa e histórico traduzido', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [{ ...CLIENT, users: 1, stage: 'ENTROU' }] }))
    fetchClient.mockResolvedValue(jsonResponse(detailPayload()))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir ficha de Rogério' }))

    expect(await screen.findByRole('heading', { name: 'Rogério' })).toBeInTheDocument()
    expect(fetchClient).toHaveBeenCalledWith('o1')
    const history = screen.getByRole('list', { name: 'Histórico do cliente' })
    expect(within(history).getByText(/a Growatt bloqueou o login por senha/)).toBeInTheDocument()
    expect(within(history).getByText('Cliente aceitou o convite e criou a senha')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Novo convite' })).not.toBeInTheDocument()
  })

  it('histórico traduz marca descontinuada e token da Growatt sem pedir ação', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [{ ...CLIENT, users: 1, stage: 'ENTROU' }] }))
    fetchClient.mockResolvedValue(
      jsonResponse(
        detailPayload({
          activity: [
            {
              action: 'provider_account.verify_failed',
              outcome: 'FAILED',
              at: '2026-11-25T10:00:00Z',
              details: { provider: 'GROWATT_TOKEN', reason: 'provider_unsupported' },
            },
            {
              action: 'provider_account.history_import_failed',
              outcome: 'FAILED',
              at: '2026-11-24T10:00:00Z',
              details: { provider: 'GROWATT_TOKEN', reason: 'provider_token_failed' },
            },
          ],
        }),
      ),
    )
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir ficha de Rogério' }))
    const history = await screen.findByRole('list', { name: 'Histórico do cliente' })
    expect(within(history).getByText('Tentativa de conexão com a marca recusada: marca descontinuada')).toBeInTheDocument()
    expect(within(history).getByText('Importação da produção falhou: token da Growatt recusado')).toBeInTheDocument()
    expect(within(history).queryByText(/use o token|ShinePhone/)).not.toBeInTheDocument()
  })

  it('redefinir acesso mostra o link uma vez, com a frase certa', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [{ ...CLIENT, users: 1, stage: 'ENTROU' }] }))
    fetchClient.mockResolvedValue(jsonResponse(detailPayload()))
    resetClientAccess.mockResolvedValue(
      jsonResponse(
        {
          organization_id: 'o1',
          invitation: { username: 'rogerio@x.com', expires_at: '2026-11-05T10:00:00Z', token: 'tok-reset' },
        },
        201,
      ),
    )
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir ficha de Rogério' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Redefinir acesso' }))

    expect(await screen.findByRole('heading', { name: 'Link para Rogério redefinir o acesso' })).toBeInTheDocument()
    expect((screen.getByLabelText('Link do convite') as HTMLInputElement).value).toMatch(/#token=tok-reset$/)
    expect(resetClientAccess).toHaveBeenCalledWith('o1')
  })

  it('desativar pede confirmação', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [{ ...CLIENT, users: 1, stage: 'ENTROU' }] }))
    fetchClient
      .mockResolvedValueOnce(jsonResponse(detailPayload()))
      .mockResolvedValue(jsonResponse(detailPayload({ active: false, stage: 'DESATIVADO' })))
    setClientActive.mockResolvedValue(jsonResponse({ organization_id: 'o1', active: false }))
    renderPage()
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir ficha de Rogério' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Desativar cliente' }))
    expect(setClientActive).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Sim, desativar' }))

    expect(await screen.findByRole('button', { name: 'Reativar cliente' })).toBeInTheDocument()
    expect(setClientActive).toHaveBeenCalledWith('o1', false)
    expect(screen.getByText('Desativado')).toBeInTheDocument()
  })
})


describe('ClientsPage — padrão de painel (2026-12)', () => {
  const MIX = [
    CLIENT,
    { ...CLIENT, organization_id: 'o2', name: 'Maria', users: 1, connections: 1, stage: 'RECEBENDO_DADOS' },
    { ...CLIENT, organization_id: 'o3', name: 'João', users: 1, connections: 1, stage: 'COM_FALHA' },
    { ...CLIENT, organization_id: 'o4', name: 'Ana', stage: 'CONVITE_VENCIDO' },
    { ...CLIENT, organization_id: 'o5', name: 'Bia', active: false, stage: 'DESATIVADO' },
  ]

  it('mostra a faixa do funil com um número por cartão', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: MIX }))
    renderPage()
    const strip = await screen.findByRole('region', { name: 'Resumo dos clientes' })
    await within(strip).findByText('5')
    const tiles = within(strip).getAllByTestId('kpi-tile')
    expect(tiles.map((tile) => tile.textContent)).toEqual([
      expect.stringContaining('Clientes5clientes1 desativado'),
      expect.stringContaining('Recebendo dados'),
      expect.stringContaining('Em andamento'),
      expect.stringContaining('Precisam de atenção'),
    ])
    expect(within(tiles[1]).getByText('1')).toBeInTheDocument()
    expect(within(tiles[2]).getByText('1')).toBeInTheDocument()
    expect(within(tiles[3]).getByText('2')).toBeInTheDocument()
    expect(within(tiles[3]).getByText('Confira')).toBeInTheDocument()
    expect(screen.getByTestId('clients-attention')).toHaveTextContent(
      'Confira: João (com falha na leitura), Ana (convite vencido).',
    )
  })

  it('sem pendências não mostra a faixa de alerta', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [CLIENT] }))
    renderPage()
    await screen.findByRole('list', { name: 'Clientes' })
    expect(screen.getByText('Tudo certo')).toBeInTheDocument()
    expect(screen.queryByTestId('clients-attention')).not.toBeInTheDocument()
  })

  it('a trilha do funil marca o passo de cada cliente', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: MIX }))
    renderPage()
    await screen.findByRole('list', { name: 'Clientes' })
    expect(screen.getAllByTestId('funnel-track').map((track) => track.getAttribute('data-step'))).toEqual([
      '1',
      '4',
      '3',
      '1',
      '0',
    ])
  })

  it('a ficha abre ao lado da lista, que continua à vista, e fecha voltando ao convite', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [{ ...CLIENT, users: 1, stage: 'ENTROU' }] }))
    fetchClient.mockResolvedValue(jsonResponse(detailPayload()))
    renderPage()
    expect(await screen.findByRole('form', { name: 'Convidar cliente' })).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Abrir ficha de Rogério' }))

    expect(await screen.findByRole('heading', { name: 'Rogério' })).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Clientes' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Abrir ficha de Rogério' })).toHaveAttribute('aria-current', 'true')
    expect(screen.queryByRole('form', { name: 'Convidar cliente' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: /Fechar ficha/ }))
    expect(await screen.findByRole('form', { name: 'Convidar cliente' })).toBeInTheDocument()
  })
})

describe('ClientsPage — filtro por etapa', () => {
  const MIX = [
    CLIENT,
    { ...CLIENT, organization_id: 'o2', name: 'Maria', users: 1, connections: 1, stage: 'RECEBENDO_DADOS' },
    { ...CLIENT, organization_id: 'o3', name: 'João', users: 1, connections: 1, stage: 'COM_FALHA' },
    { ...CLIENT, organization_id: 'o5', name: 'Bia', active: false, stage: 'DESATIVADO' },
  ]

  it('mostra só os clientes da etapa escolhida, e volta a todos', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: MIX }))
    renderPage()
    const list = await screen.findByRole('list', { name: 'Clientes' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(4)
    const filters = screen.getByRole('group', { name: 'Filtrar clientes por etapa' })
    expect(within(filters).getByRole('button', { name: 'Todos' })).toHaveAttribute('aria-pressed', 'true')

    fireEvent.click(within(filters).getByRole('button', { name: 'Precisam de atenção' }))
    expect(within(filters).getByRole('button', { name: 'Precisam de atenção' })).toHaveAttribute('aria-pressed', 'true')
    const filtered = screen.getByRole('list', { name: 'Clientes' })
    expect(within(filtered).getAllByRole('listitem')).toHaveLength(1)
    expect(within(filtered).getByText('João')).toBeInTheDocument()

    fireEvent.click(within(filters).getByRole('button', { name: 'Recebendo dados' }))
    expect(within(screen.getByRole('list', { name: 'Clientes' })).getByText('Maria')).toBeInTheDocument()

    fireEvent.click(within(filters).getByRole('button', { name: 'Em andamento' }))
    expect(within(screen.getByRole('list', { name: 'Clientes' })).getByText('Rogério')).toBeInTheDocument()

    fireEvent.click(within(filters).getByRole('button', { name: 'Todos' }))
    expect(within(screen.getByRole('list', { name: 'Clientes' })).getAllByRole('listitem')).toHaveLength(4)
  })

  it('etapa sem ninguém diz isso, sem sumir com os filtros', async () => {
    meValue = { me: OPERATOR, loading: false }
    fetchClients.mockResolvedValue(jsonResponse({ items: [CLIENT] }))
    renderPage()
    await screen.findByRole('list', { name: 'Clientes' })
    fireEvent.click(screen.getByRole('button', { name: 'Desativados' }))
    expect(screen.getByText('Nenhum cliente nesta etapa agora.')).toBeInTheDocument()
    expect(screen.queryByRole('list', { name: 'Clientes' })).not.toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'Filtrar clientes por etapa' })).toBeInTheDocument()
  })
})
