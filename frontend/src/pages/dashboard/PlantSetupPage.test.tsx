import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { jsonResponse, singlePlant } from '../../test/dashboardFixtures'

vi.mock('../../env', () => ({
  API_URL: 'https://api.example.test',
}))

const ITEM_KEYS = [
  'LOCATION',
  'DC_CAPACITY',
  'COMMISSIONED_ON',
  'ORIENTATION',
  'MODULE_TECHNOLOGY',
  'INVESTMENT',
  'CONFIRMED_BILL',
]

function setupPayload(overrides: Record<string, unknown> = {}, done: string[] = []) {
  return {
    plant_id: singlePlant.id,
    name: 'Casa do Lago',
    technical: {
      plant_id: singlePlant.id,
      dc_capacity_kwp: null,
      ac_capacity_kw: null,
      array_tilt_degrees: null,
      array_azimuth_degrees: null,
      module_technology: null,
      commissioned_on: null,
      devices: [],
    },
    latitude: null,
    longitude: null,
    financial: { plant_id: singlePlant.id, investment_amount_brl: null, investment_recorded_on: null },
    confirmed_bills: 0,
    pending_bills: 0,
    items: ITEM_KEYS.map((key) => ({ key, done: done.includes(key) })),
    completed: done.length,
    total: ITEM_KEYS.length,
    ...overrides,
  }
}

interface Mocks {
  fetchPlantSetup?: ReturnType<typeof vi.fn>
  updateTechnicalConfiguration?: ReturnType<typeof vi.fn>
  updatePlantLocation?: ReturnType<typeof vi.fn>
  updateFinancialConfiguration?: ReturnType<typeof vi.fn>
  fetchProviderAccount?: ReturnType<typeof vi.fn>
  saveProviderAccount?: ReturnType<typeof vi.fn>
  deleteProviderAccount?: ReturnType<typeof vi.fn>
  refreshPlantProfile?: ReturnType<typeof vi.fn>
}

const NO_CONNECTION = {
  status: 'SEM_CONEXAO',
  provider: null,
  login_hint: null,
  connected_at: null,
  last_success_at: null,
  last_failure_at: null,
  devices_found: null,
}

const CONNECTED = {
  status: 'CONECTADA',
  provider: 'NEPVIEWER',
  login_hint: 'cl***@example.com',
  connected_at: '2026-10-29T18:44:00Z',
  last_success_at: '2026-10-30T09:07:00Z',
  last_failure_at: null,
  devices_found: null,
}

function installApiMock(mocks: Mocks = {}) {
  const resolved = {
    fetchPlantSetup: mocks.fetchPlantSetup ?? vi.fn(async () => jsonResponse(setupPayload())),
    updateTechnicalConfiguration: mocks.updateTechnicalConfiguration ?? vi.fn(async () => jsonResponse({})),
    updatePlantLocation: mocks.updatePlantLocation ?? vi.fn(async () => jsonResponse({})),
    updateFinancialConfiguration: mocks.updateFinancialConfiguration ?? vi.fn(async () => jsonResponse({})),
    fetchProviderAccount: mocks.fetchProviderAccount ?? vi.fn(async () => jsonResponse(NO_CONNECTION)),
    saveProviderAccount: mocks.saveProviderAccount ?? vi.fn(async () => jsonResponse(CONNECTED)),
    deleteProviderAccount: mocks.deleteProviderAccount ?? vi.fn(async () => new Response(null, { status: 204 })),
    refreshPlantProfile:
      mocks.refreshPlantProfile ?? vi.fn(async () => jsonResponse({ auto_filled: {}, plant_name: 'Casa do Lago' })),
  }
  vi.doMock('../../lib/api', () => ({
    ...resolved,
    fetchPlants: vi.fn(async () => [singlePlant]),
    configureApi: vi.fn(),
  }))
  return resolved
}

type Section = 'summary' | 'installation' | 'connection' | 'investment'

// Minha usina tem abas por rota (padrão de painel 2026-12): Resumo, Instalação,
// Conexão e local e Investimento. Cada teste abre a aba do formulário que usa.
async function renderPage(section: Section = 'summary', hash = '') {
  const { PlantSetupPage } = await import('./PlantSetupPage')
  const { renderModule } = await import('../../test/renderModule')
  const routes = await import('../../routes')
  const path = {
    summary: routes.DASHBOARD_SETUP_PATH,
    installation: routes.DASHBOARD_SETUP_INSTALLATION_PATH,
    connection: routes.DASHBOARD_SETUP_CONNECTION_PATH,
    investment: routes.DASHBOARD_SETUP_INVESTMENT_PATH,
  }[section]
  return renderModule(<PlantSetupPage section={section} />, `${path}${hash}`)
}

// Os dados da usina chegaram (a descrição do cabeçalho passa a citar o nome).
async function waitLoaded() {
  await screen.findByText(/Informe os dados de Casa do Lago/)
}

describe('PlantSetupPage — o cliente informa os dados da usina', () => {
  it('mostra o progresso e o que cada item pendente libera, com atalho para informar', async () => {
    vi.resetModules()
    installApiMock({
      fetchPlantSetup: vi.fn(async () => jsonResponse(setupPayload({}, ['LOCATION', 'INVESTMENT']))),
    })

    await renderPage()

    const strip = await screen.findByRole('region', { name: 'Resumo do cadastro' })
    expect(within(strip).getByText('2 de 7')).toBeInTheDocument()
    expect(within(strip).getByText('Em andamento')).toBeInTheDocument()
    // O número do progresso aparece uma vez só, no cartão (ADR-083).
    expect(screen.queryByText(/de 7 itens informados/)).not.toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Progresso do cadastro' })).toHaveAttribute('aria-valuenow', '2')
    const list = screen.getByRole('list', { name: 'Itens do cadastro' })
    expect(within(list).getByText('Localização da usina')).toBeInTheDocument()
    expect(within(list).getByText(/Retorno do investimento e quantos meses/)).toBeInTheDocument()
    // 5 pendentes = 5 atalhos "Informar"; os 2 feitos não têm. Cada atalho
    // leva à aba onde o item é informado.
    const shortcuts = within(list).getAllByRole('link', { name: 'Informar' })
    expect(shortcuts).toHaveLength(5)
    expect(shortcuts.map((link) => link.getAttribute('href'))).toEqual([
      '/dashboard/minha-usina/instalacao#instalacao',
      '/dashboard/minha-usina/instalacao#instalacao',
      '/dashboard/minha-usina/instalacao#instalacao',
      '/dashboard/minha-usina/instalacao#instalacao',
      '/dashboard/dinheiro',
    ])
    expect(screen.getByText(/Informe os dados de Casa do Lago/)).toBeInTheDocument()
    // Formulários ficam nas outras abas, não no Resumo.
    expect(screen.queryByRole('form', { name: 'Localização da usina' })).not.toBeInTheDocument()
  })

  it('tem abas para o resumo e os três grupos de formulário', async () => {
    vi.resetModules()
    installApiMock()

    await renderPage()
    await waitLoaded()

    const tabs = screen.getByRole('navigation', { name: 'Seções de Minha usina' })
    const links = within(tabs).getAllByRole('link')
    expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
      ['Resumo', '/dashboard/minha-usina'],
      ['Instalação', '/dashboard/minha-usina/instalacao'],
      ['Conexão e local', '/dashboard/minha-usina/conexao'],
      ['Investimento', '/dashboard/minha-usina/investimento'],
    ])
    expect(within(tabs).getByRole('link', { name: 'Resumo' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('heading', { level: 1, name: 'Minha usina' })).toBeInTheDocument()
  })

  it('atalho com âncora leva o foco ao grupo pedido, não ao primeiro formulário da aba', async () => {
    vi.resetModules()
    installApiMock()

    await renderPage('connection', '#localizacao')

    const location = await screen.findByRole('form', { name: 'Localização da usina' })
    const section = location.closest('section')
    await waitFor(() => expect(section).toHaveFocus())
    expect(section).toHaveAttribute('id', 'localizacao')
  })

  it('o resumo mostra os números do cadastro com a origem de cada um', async () => {
    vi.resetModules()
    const items = ITEM_KEYS.map((key) => ({ key, done: true, needs_review: key === 'DC_CAPACITY' }))
    installApiMock({
      fetchPlantSetup: vi.fn(async () =>
        jsonResponse(
          setupPayload(
            {
              technical: {
                ...setupPayload().technical,
                dc_capacity_kwp: '4.400',
                commissioned_on: '2024-08-01',
              },
              financial: { plant_id: singlePlant.id, investment_amount_brl: '11200.00', investment_recorded_on: null },
              confirmed_bills: 3,
              pending_bills: 1,
              items,
              completed: ITEM_KEYS.length,
            },
            ITEM_KEYS,
          ),
        ),
      ),
    })

    await renderPage()

    const strip = await screen.findByRole('region', { name: 'Resumo do cadastro' })
    expect(within(strip).getByText('7 de 7')).toBeInTheDocument()
    expect(within(strip).getByText('Confira')).toBeInTheDocument()
    expect(within(strip).getByText('4,4')).toBeInTheDocument()
    expect(within(strip).getByText('Estimado')).toBeInTheDocument()
    expect(within(strip).getByText('ago/24')).toBeInTheDocument()
    expect(within(strip).getByText(/11\.200,00/)).toBeInTheDocument()
    expect(screen.getByText('3 faturas confirmadas')).toBeInTheDocument()
    expect(screen.getByText('1 aguardando conferência')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Importar ou conferir faturas' })).toHaveAttribute('href', '/dashboard/dinheiro')
  })

  it('sem dados, o resumo diz o que falta e em qual aba, sem mostrar zero', async () => {
    vi.resetModules()
    installApiMock()

    await renderPage()

    const strip = await screen.findByRole('region', { name: 'Resumo do cadastro' })
    expect(within(strip).getAllByText('Falta informar, na aba Instalação')).toHaveLength(2)
    expect(within(strip).getByText('Falta informar, na aba Investimento')).toBeInTheDocument()
    expect(within(strip).queryByText(/R\$\s*0/)).not.toBeInTheDocument()
  })

  it('salva a instalação enviando só o que mudou, com vírgula decimal convertida e mês virando data', async () => {
    vi.resetModules()
    const fetchPlantSetup = vi.fn(async () => jsonResponse(setupPayload()))
    const updateTechnicalConfiguration = vi.fn(async () => jsonResponse({}))
    installApiMock({ fetchPlantSetup, updateTechnicalConfiguration })

    await renderPage('installation')
    await waitLoaded()

    fireEvent.change(screen.getByLabelText('Mês em que a usina foi ligada'), { target: { value: '2025-09' } })
    fireEvent.change(screen.getByLabelText('Potência das placas (kWp)'), { target: { value: '4,4' } })
    fireEvent.change(screen.getByLabelText('Tecnologia das placas'), {
      target: { value: 'MONOCRYSTALLINE_SILICON' },
    })
    fireEvent.change(screen.getByLabelText('Para onde as placas estão viradas'), { target: { value: '0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar instalação' }))

    await waitFor(() =>
      expect(updateTechnicalConfiguration).toHaveBeenCalledWith(singlePlant.id, {
        commissioned_on: '2025-09-01',
        dc_capacity_kwp: '4.4',
        array_azimuth_degrees: '0',
        module_technology: 'MONOCRYSTALLINE_SILICON',
      }),
    )
    expect(await screen.findByText('Dados da instalação salvos.')).toBeInTheDocument()
    await waitFor(() => expect(fetchPlantSetup).toHaveBeenCalledTimes(2))
  })

  it('Norte (0°) e placa deitada (0°) contam como valor informado, não como "nada mudou"', async () => {
    vi.resetModules()
    const updateTechnicalConfiguration = vi.fn(async () => jsonResponse({}))
    installApiMock({ updateTechnicalConfiguration })

    await renderPage('installation')
    await waitLoaded()
    fireEvent.change(screen.getByLabelText('Inclinação das placas (graus)'), { target: { value: '0' } })
    fireEvent.change(screen.getByLabelText('Para onde as placas estão viradas'), { target: { value: '0' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar instalação' }))

    await waitFor(() =>
      expect(updateTechnicalConfiguration).toHaveBeenCalledWith(singlePlant.id, {
        array_tilt_degrees: '0',
        array_azimuth_degrees: '0',
      }),
    )
  })

  it('recusa mês de ligação no futuro sem chamar a API', async () => {
    vi.resetModules()
    const updateTechnicalConfiguration = vi.fn(async () => jsonResponse({}))
    installApiMock({ updateTechnicalConfiguration })

    await renderPage('installation')
    await waitLoaded()
    fireEvent.change(screen.getByLabelText('Mês em que a usina foi ligada'), { target: { value: '2999-01' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar instalação' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('não pode estar no futuro')
    expect(updateTechnicalConfiguration).not.toHaveBeenCalled()
  })

  it('direção fora da lista: aceita o ângulo em graus', async () => {
    vi.resetModules()
    const updateTechnicalConfiguration = vi.fn(async () => jsonResponse({}))
    installApiMock({ updateTechnicalConfiguration })

    await renderPage('installation')
    await waitLoaded()
    fireEvent.change(screen.getByLabelText('Para onde as placas estão viradas'), { target: { value: 'custom' } })
    fireEvent.change(screen.getByLabelText('Ângulo da direção (graus)'), { target: { value: '20' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar instalação' }))

    await waitFor(() =>
      expect(updateTechnicalConfiguration).toHaveBeenCalledWith(singlePlant.id, { array_azimuth_degrees: '20' }),
    )
  })

  it('salva a localização convertendo a vírgula', async () => {
    vi.resetModules()
    const updatePlantLocation = vi.fn(async () => jsonResponse({}))
    installApiMock({ updatePlantLocation })

    await renderPage('connection')
    await waitLoaded()
    fireEvent.change(screen.getByLabelText('Latitude'), { target: { value: '-17,74' } })
    fireEvent.change(screen.getByLabelText('Longitude'), { target: { value: '-48,62' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar localização' }))

    await waitFor(() =>
      expect(updatePlantLocation).toHaveBeenCalledWith(singlePlant.id, { latitude: '-17.74', longitude: '-48.62' }),
    )
  })

  it('salva o investimento no formato brasileiro (11.200,00)', async () => {
    vi.resetModules()
    const updateFinancialConfiguration = vi.fn(async () => jsonResponse({}))
    installApiMock({ updateFinancialConfiguration })

    await renderPage('investment')
    await waitLoaded()
    fireEvent.change(screen.getByLabelText('Valor total investido (R$)'), { target: { value: '11.200,00' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar investimento' }))

    await waitFor(() =>
      expect(updateFinancialConfiguration).toHaveBeenCalledWith(singlePlant.id, { investment_amount_brl: '11200.00' }),
    )
  })

  it('salva "15.000" no investimento como quinze mil (15000.00), não como 15,00', async () => {
    vi.resetModules()
    const updateFinancialConfiguration = vi.fn(async () => jsonResponse({}))
    installApiMock({ updateFinancialConfiguration })

    await renderPage('investment')
    await waitLoaded()
    fireEvent.change(screen.getByLabelText('Valor total investido (R$)'), { target: { value: '15.000' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar investimento' }))

    await waitFor(() =>
      expect(updateFinancialConfiguration).toHaveBeenCalledWith(singlePlant.id, { investment_amount_brl: '15000.00' }),
    )
  })

  it('preenche os formulários com o que já foi informado', async () => {
    vi.resetModules()
    installApiMock({
      fetchPlantSetup: vi.fn(async () =>
        jsonResponse(
          setupPayload({
            technical: {
              plant_id: singlePlant.id,
              dc_capacity_kwp: '4.400',
              ac_capacity_kw: null,
              array_tilt_degrees: '15.00',
              array_azimuth_degrees: '0.00',
              module_technology: 'MONOCRYSTALLINE_SILICON',
              commissioned_on: '2025-09-01',
              devices: [],
            },
            financial: { plant_id: singlePlant.id, investment_amount_brl: '11200.00', investment_recorded_on: null },
          }),
        ),
      ),
    })

    const view = await renderPage('installation')

    expect(await screen.findByLabelText('Potência das placas (kWp)')).toHaveValue('4,4')
    expect(screen.getByLabelText('Mês em que a usina foi ligada')).toHaveValue('2025-09')
    expect(screen.getByLabelText('Para onde as placas estão viradas')).toHaveValue('0')
    view.unmount()

    await renderPage('investment')
    expect(await screen.findByLabelText('Valor total investido (R$)')).toHaveValue('11.200,00')
  })

  it('perfil sem permissão recebe mensagem clara', async () => {
    vi.resetModules()
    installApiMock({ updatePlantLocation: vi.fn(async () => jsonResponse({ detail: 'forbidden' }, 403)) })

    await renderPage('connection')
    await waitLoaded()
    fireEvent.change(screen.getByLabelText('Latitude'), { target: { value: '-17,74' } })
    fireEvent.change(screen.getByLabelText('Longitude'), { target: { value: '-48,62' } })
    fireEvent.click(screen.getByRole('button', { name: 'Salvar localização' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('não tem permissão')
  })

  it('"Usar a localização deste aparelho" preenche latitude e longitude com vírgula decimal', async () => {
    vi.resetModules()
    installApiMock()
    const getCurrentPosition = vi.fn((success: PositionCallback) =>
      success({ coords: { latitude: -17.74321, longitude: -48.62987 } } as GeolocationPosition),
    )
    Object.defineProperty(navigator, 'geolocation', { value: { getCurrentPosition }, configurable: true })

    try {
      await renderPage('connection')
      await waitLoaded()
      fireEvent.click(screen.getByRole('button', { name: 'Usar a localização deste aparelho' }))

      expect(await screen.findByText('Localização preenchida. Confira e salve.')).toBeInTheDocument()
      expect(screen.getByLabelText('Latitude')).toHaveValue('-17,74321')
      expect(screen.getByLabelText('Longitude')).toHaveValue('-48,62987')
    } finally {
      Reflect.deleteProperty(navigator, 'geolocation')
    }
  })

  it('"Usar a localização deste aparelho" negada mostra a mensagem de erro e não preenche os campos', async () => {
    vi.resetModules()
    installApiMock()
    const getCurrentPosition = vi.fn((_success: PositionCallback, failure?: PositionErrorCallback | null) =>
      failure?.({ code: 1, message: 'denied' } as GeolocationPositionError),
    )
    Object.defineProperty(navigator, 'geolocation', { value: { getCurrentPosition }, configurable: true })

    try {
      await renderPage('connection')
      await waitLoaded()
      fireEvent.click(screen.getByRole('button', { name: 'Usar a localização deste aparelho' }))

      expect(await screen.findByText(/Não foi possível obter a localização/)).toBeInTheDocument()
      expect(screen.getByLabelText('Latitude')).toHaveValue('')
      expect(screen.getByLabelText('Longitude')).toHaveValue('')
    } finally {
      Reflect.deleteProperty(navigator, 'geolocation')
    }
  })
  describe('conferência do valor investido', () => {
    const LABEL = 'Valor total investido (R$)'
    const AVISO = /Valor baixo para uma usina solar/

    async function abrir() {
      vi.resetModules()
      const updateFinancialConfiguration = vi.fn(async () => jsonResponse({}))
      installApiMock({ updateFinancialConfiguration })
      await renderPage('investment')
      await waitLoaded()
      return updateFinancialConfiguration
    }

    it('digitar "15.000" mostra "Entendemos: R$ 15.000,00" sem aviso', async () => {
      await abrir()
      fireEvent.change(screen.getByLabelText(LABEL), { target: { value: '15.000' } })

      expect(screen.getByText(/Entendemos:\s*R\$\s*15\.000,00/)).toBeInTheDocument()
      expect(screen.queryByText(AVISO)).not.toBeInTheDocument()
    })

    it('digitar "1.5" mostra R$ 1,50 e o aviso de valor baixo', async () => {
      await abrir()
      fireEvent.change(screen.getByLabelText(LABEL), { target: { value: '1.5' } })

      expect(screen.getByText(/Entendemos:\s*R\$\s*1,50/)).toBeInTheDocument()
      expect(
        screen.getByText('Valor baixo para uma usina solar. Confira se não faltou um zero ou o ponto dos milhares.'),
      ).toBeInTheDocument()
    })

    it('digitar "11.200,00" mostra a conferência e nenhum aviso', async () => {
      await abrir()
      fireEvent.change(screen.getByLabelText(LABEL), { target: { value: '11.200,00' } })

      expect(screen.getByText(/Entendemos:\s*R\$\s*11\.200,00/)).toBeInTheDocument()
      expect(screen.queryByText(AVISO)).not.toBeInTheDocument()
    })

    it('apagar o campo remove a conferência e o aviso; valor inválido não mostra nada', async () => {
      await abrir()
      const input = screen.getByLabelText(LABEL)
      fireEvent.change(input, { target: { value: '1.5' } })
      expect(screen.getByText(/Entendemos:/)).toBeInTheDocument()

      fireEvent.change(input, { target: { value: '' } })
      expect(screen.queryByText(/Entendemos:/)).not.toBeInTheDocument()
      expect(screen.queryByText(AVISO)).not.toBeInTheDocument()

      fireEvent.change(input, { target: { value: 'abc' } })
      expect(screen.queryByText(/Entendemos:/)).not.toBeInTheDocument()
      expect(screen.queryByText(AVISO)).not.toBeInTheDocument()
    })

    it('o texto de conferência é referenciado pelo aria-describedby do campo', async () => {
      await abrir()
      const input = screen.getByLabelText(LABEL)
      fireEvent.change(input, { target: { value: '15.000' } })

      const ids = (input.getAttribute('aria-describedby') ?? '').split(' ')
      const texto = ids.map((id) => document.getElementById(id)?.textContent ?? '').join(' ')
      expect(texto).toMatch(/Entendemos:/)
      expect(texto).toMatch(/Tudo o que foi pago/)
    })

    it('com valor baixo ainda salva, enviando o mesmo payload de antes', async () => {
      const updateFinancialConfiguration = await abrir()
      fireEvent.change(screen.getByLabelText(LABEL), { target: { value: '1.5' } })
      expect(screen.getByText(AVISO)).toBeInTheDocument()
      fireEvent.click(screen.getByRole('button', { name: 'Salvar investimento' }))

      await waitFor(() =>
        expect(updateFinancialConfiguration).toHaveBeenCalledWith(singlePlant.id, { investment_amount_brl: '1.50' }),
      )
    })
  })
})

describe('PlantSetupPage — dados estimados na conexão (ADR-093 § 7)', () => {
  it('item estimado pede conferência e nunca vira "Tudo pronto"', async () => {
    vi.resetModules()
    const items = ITEM_KEYS.map((key) => ({ key, done: true, needs_review: key === 'ORIENTATION' }))
    installApiMock({
      fetchPlantSetup: vi.fn(async () =>
        jsonResponse(setupPayload({ items, completed: ITEM_KEYS.length }, ITEM_KEYS)),
      ),
    })

    await renderPage()
    const list = await screen.findByRole('list', { name: 'Itens do cadastro' })
    expect(within(list).getByText(': estimado, confira')).toBeInTheDocument()
    expect(within(list).getByRole('link', { name: 'Conferir' })).toBeInTheDocument()
    expect(screen.getByText('1 item foi estimado pelo sistema: confira.')).toBeInTheDocument()
    expect(screen.queryByText('Tudo pronto: o sistema tem o que precisa.')).not.toBeInTheDocument()
  })
})

describe('PlantSetupPage — conexão com o inversor (ADR-091)', () => {
  const SECRET = 's3nh4-do-inversor'

  it('sem conexão, confere a conta, mostra quantos inversores achou e esquece a senha', async () => {
    vi.resetModules()
    const fetchProviderAccount = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(NO_CONNECTION))
      .mockResolvedValue(jsonResponse(CONNECTED))
    const saveProviderAccount = vi.fn(async () => jsonResponse({ ...CONNECTED, devices_found: 2 }))
    const setItem = vi.spyOn(Storage.prototype, 'setItem')
    installApiMock({ fetchProviderAccount, saveProviderAccount })

    await renderPage('connection')

    expect(await screen.findByText('Nenhuma conta conectada')).toBeInTheDocument()
    const password = screen.getByLabelText('Senha do app NEPViewer')
    expect(password).toHaveAttribute('type', 'password')
    expect(password).toHaveAttribute('autocomplete', 'new-password')
    expect(password).toHaveValue('')
    fireEvent.change(screen.getByLabelText('Usuário do app NEPViewer'), { target: { value: ' cliente@example.com ' } })
    fireEvent.change(password, { target: { value: SECRET } })
    fireEvent.click(screen.getByRole('button', { name: 'Conferir e conectar' }))

    await waitFor(() =>
      expect(saveProviderAccount).toHaveBeenCalledWith(singlePlant.id, {
        provider: 'NEPVIEWER',
        login: 'cliente@example.com',
        password: SECRET,
      }),
    )
    expect(await screen.findByText('Conta conectada. 2 inversores encontrados.')).toBeInTheDocument()
    expect(await screen.findByText(/NEPViewer, conta cl\*\*\*@example.com/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Senha do app NEPViewer')).not.toBeInTheDocument()
    expect(document.body.innerHTML).not.toContain(SECRET)
    for (const call of setItem.mock.calls) expect(String(call[1])).not.toContain(SECRET)
    setItem.mockRestore()
  })

  it('mostra o motivo da recusa sem repetir o que foi digitado', async () => {
    vi.resetModules()
    const saveProviderAccount = vi.fn(async () => jsonResponse({ detail: 'provider_login_failed' }, 422))
    installApiMock({ saveProviderAccount })

    await renderPage('connection')
    await screen.findByText('Nenhuma conta conectada')
    fireEvent.change(screen.getByLabelText('Usuário do app NEPViewer'), { target: { value: 'cliente@example.com' } })
    fireEvent.change(screen.getByLabelText('Senha do app NEPViewer'), { target: { value: SECRET } })
    fireEvent.click(screen.getByRole('button', { name: 'Conferir e conectar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('A NEPViewer recusou o usuário ou a senha')
    expect(screen.getByRole('alert')).not.toHaveTextContent(SECRET)
  })

  it('não envia sem login ou senha', async () => {
    vi.resetModules()
    const saveProviderAccount = vi.fn()
    installApiMock({ saveProviderAccount })

    await renderPage('connection')
    await screen.findByText('Nenhuma conta conectada')
    fireEvent.click(screen.getByRole('button', { name: 'Conferir e conectar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Informe o usuário do app NEPViewer.')
    expect(saveProviderAccount).not.toHaveBeenCalled()
  })

  it.each([
    [409, 'provider_account_in_use', 'Esta conta da NEPViewer já está conectada a outra usina.'],
    [429, 'provider_verify_rate_limited', 'Muitas tentativas seguidas.'],
    [503, 'provider_unavailable', 'A NEPViewer não respondeu agora.'],
    [403, 'Forbidden', 'Só o administrador da conta pode alterar a conexão.'],
  ])('traduz o erro %s (%s)', async (status, detail, message) => {
    vi.resetModules()
    installApiMock({ saveProviderAccount: vi.fn(async () => jsonResponse({ detail }, status)) })

    await renderPage('connection')
    await screen.findByText('Nenhuma conta conectada')
    fireEvent.change(screen.getByLabelText('Usuário do app NEPViewer'), { target: { value: 'a@b.c' } })
    fireEvent.change(screen.getByLabelText('Senha do app NEPViewer'), { target: { value: 'x' } })
    fireEvent.click(screen.getByRole('button', { name: 'Conferir e conectar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(message)
  })

  it('conectada, mostra a última leitura e desconecta só depois de confirmar', async () => {
    vi.resetModules()
    const fetchProviderAccount = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(CONNECTED))
      .mockResolvedValue(jsonResponse(NO_CONNECTION))
    const deleteProviderAccount = vi.fn(async () => new Response(null, { status: 204 }))
    installApiMock({ fetchProviderAccount, deleteProviderAccount })

    await renderPage('connection')

    expect(await screen.findByText(/Última leitura em/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Senha do app NEPViewer')).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Desconectar' }))
    expect(deleteProviderAccount).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Sim, desconectar' }))

    await waitFor(() => expect(deleteProviderAccount).toHaveBeenCalledWith(singlePlant.id))
    expect(await screen.findByText('Conta desconectada. A produção deixa de ser buscada.')).toBeInTheDocument()
    expect(await screen.findByText('Nenhuma conta conectada')).toBeInTheDocument()
  })

  it('com falha na última leitura, pede a senha nova', async () => {
    vi.resetModules()
    installApiMock({
      fetchProviderAccount: vi.fn(async () =>
        jsonResponse({ ...CONNECTED, status: 'FALHA', last_failure_at: '2026-10-31T09:07:00Z' }),
      ),
    })

    await renderPage('connection')

    expect(await screen.findByText('Conectada, mas a última leitura falhou')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Trocar senha ou conta' }))
    expect(screen.getByLabelText('Senha do app NEPViewer')).toHaveValue('')
    expect(screen.getByRole('button', { name: 'Conferir e trocar' })).toBeInTheDocument()
  })

  it('mostrar senha alterna o tipo do campo com nome claro', async () => {
    vi.resetModules()
    installApiMock()

    await renderPage('connection')
    await screen.findByText('Nenhuma conta conectada')
    const password = screen.getByLabelText('Senha do app NEPViewer')
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar senha' }))
    expect(password).toHaveAttribute('type', 'text')
    fireEvent.click(screen.getByRole('button', { name: 'Ocultar senha' }))
    expect(password).toHaveAttribute('type', 'password')
  })

  it('ao trocar, o foco vai para o login; cancelar descarta a senha e devolve o foco', async () => {
    vi.resetModules()
    installApiMock({ fetchProviderAccount: vi.fn(async () => jsonResponse(CONNECTED)) })

    await renderPage('connection')
    fireEvent.click(await screen.findByRole('button', { name: 'Trocar senha ou conta' }))
    expect(screen.getByLabelText('Usuário do app NEPViewer')).toHaveFocus()
    fireEvent.change(screen.getByLabelText('Senha do app NEPViewer'), { target: { value: SECRET } })
    fireEvent.click(screen.getByRole('button', { name: 'Cancelar troca' }))

    expect(screen.queryByLabelText('Senha do app NEPViewer')).not.toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Conectada').closest('[tabindex="-1"]')).toHaveFocus())
    fireEvent.click(screen.getByRole('button', { name: 'Trocar senha ou conta' }))
    expect(screen.getByLabelText('Senha do app NEPViewer')).toHaveValue('')
  })

  it('desconectar leva o foco à confirmação; falha mantém a confirmação aberta', async () => {
    vi.resetModules()
    const deleteProviderAccount = vi.fn(async () => new Response('erro', { status: 500 }))
    installApiMock({ fetchProviderAccount: vi.fn(async () => jsonResponse(CONNECTED)), deleteProviderAccount })

    await renderPage('connection')
    fireEvent.click(await screen.findByRole('button', { name: 'Desconectar' }))
    const confirm = screen.getByRole('button', { name: 'Sim, desconectar' })
    expect(confirm).toHaveFocus()
    fireEvent.click(confirm)

    expect(await screen.findByRole('alert')).toHaveTextContent('Não foi possível concluir agora.')
    expect(screen.getByRole('button', { name: 'Sim, desconectar' })).toBeInTheDocument()
  })

  it('conta já removida em outra aba: avisa sem dizer que a usina sumiu e relê', async () => {
    vi.resetModules()
    const fetchProviderAccount = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(CONNECTED))
      .mockResolvedValue(jsonResponse(NO_CONNECTION))
    const deleteProviderAccount = vi.fn(async () =>
      jsonResponse({ detail: 'provider_account_not_found' }, 404),
    )
    installApiMock({ fetchProviderAccount, deleteProviderAccount })

    await renderPage('connection')
    fireEvent.click(await screen.findByRole('button', { name: 'Desconectar' }))
    fireEvent.click(screen.getByRole('button', { name: 'Sim, desconectar' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Esta usina já estava sem conta conectada.')
    expect(await screen.findByText('Nenhuma conta conectada')).toBeInTheDocument()
    expect(fetchProviderAccount).toHaveBeenCalledTimes(2)
  })

  it('erro ao buscar a conexão oferece nova tentativa', async () => {
    vi.resetModules()
    const fetchProviderAccount = vi
      .fn()
      .mockResolvedValueOnce(new Response('falha', { status: 500 }))
      .mockResolvedValue(jsonResponse(NO_CONNECTION))
    installApiMock({ fetchProviderAccount })

    await renderPage('connection')

    expect(await screen.findByText('Erro ao buscar a conexão com o inversor.')).toBeInTheDocument()
    fireEvent.click(screen.getAllByRole('button', { name: /Tentar novamente/ })[0])
    expect(await screen.findByText('Nenhuma conta conectada')).toBeInTheDocument()
  })

  it('o aviso de conta salva continua visível se a releitura falhar', async () => {
    vi.resetModules()
    const fetchProviderAccount = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(NO_CONNECTION))
      .mockResolvedValue(new Response('falha', { status: 500 }))
    installApiMock({
      fetchProviderAccount,
      saveProviderAccount: vi.fn(async () => jsonResponse({ ...CONNECTED, devices_found: 1 })),
    })

    await renderPage('connection')
    await screen.findByText('Nenhuma conta conectada')
    fireEvent.change(screen.getByLabelText('Usuário do app NEPViewer'), { target: { value: 'a@b.c' } })
    fireEvent.change(screen.getByLabelText('Senha do app NEPViewer'), { target: { value: SECRET } })
    fireEvent.click(screen.getByRole('button', { name: 'Conferir e conectar' }))

    expect(await screen.findByText('Erro ao buscar a conexão com o inversor.')).toBeInTheDocument()
    expect(screen.getByText('Conta conectada. 1 inversor encontrado.')).toBeInTheDocument()
  })

  it('o formulário mostra só a NEPViewer, como texto, sem escolha de marca nem campo de token', async () => {
    vi.resetModules()
    const saveProviderAccount = vi.fn(async () => jsonResponse({ ...CONNECTED, devices_found: 1 }))
    installApiMock({ saveProviderAccount })

    await renderPage('connection')
    await screen.findByText('Nenhuma conta conectada')
    const form = screen.getByRole('form', { name: 'Conectar a conta do inversor' })
    expect(within(form).queryByRole('radio')).not.toBeInTheDocument()
    expect(within(form).queryByRole('combobox')).not.toBeInTheDocument()
    expect(within(form).queryByRole('group', { name: 'Marca do inversor' })).not.toBeInTheDocument()
    expect(within(form).getByText('Marca do inversor')).toBeInTheDocument()
    expect(within(form).getByText('Hoje a MPlacas conecta apenas inversores NEPViewer.')).toBeInTheDocument()
    expect(within(form).queryByText(/Growatt|ShinePhone|token/i)).not.toBeInTheDocument()
    expect(screen.getByLabelText('Usuário do app NEPViewer')).toHaveAttribute('placeholder', 'O mesmo do app NEPViewer')

    fireEvent.change(screen.getByLabelText('Usuário do app NEPViewer'), { target: { value: 'a@b.c' } })
    fireEvent.change(screen.getByLabelText('Senha do app NEPViewer'), { target: { value: SECRET } })
    fireEvent.click(screen.getByRole('button', { name: 'Conferir e conectar' }))
    await waitFor(() =>
      expect(saveProviderAccount).toHaveBeenCalledWith(singlePlant.id, {
        provider: 'NEPVIEWER',
        login: 'a@b.c',
        password: SECRET,
      }),
    )
  })

  it('conexão conectada oferece reler dados na marca e desconectar sem aviso extra', async () => {
    vi.resetModules()
    installApiMock({ fetchProviderAccount: vi.fn(async () => jsonResponse(CONNECTED)) })
    await renderPage('connection')
    expect(await screen.findByRole('button', { name: 'Buscar dados da usina na marca' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Desconectar' }))
    expect(screen.getByText(/deixa de ser buscada\. Confirma\?/)).toBeInTheDocument()
    expect(screen.queryByText(/não será possível reconectar/)).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Sim, desconectar' })).toHaveFocus()
  })

  it.each([
    ['provider_unsupported', 'Essa marca não é mais suportada. Hoje a MPlacas conecta apenas inversores NEPViewer.'],
    ['provider_discontinued', 'A integração com essa marca foi desativada. Seu histórico continua disponível.'],
  ])('erro %s do backend aparece em português', async (code, text) => {
    vi.resetModules()
    installApiMock({ saveProviderAccount: vi.fn(async () => jsonResponse({ detail: code }, 422)) })

    await renderPage('connection')
    await screen.findByText('Nenhuma conta conectada')
    fireEvent.change(screen.getByLabelText('Usuário do app NEPViewer'), { target: { value: 'a@b.c' } })
    fireEvent.change(screen.getByLabelText('Senha do app NEPViewer'), { target: { value: SECRET } })
    fireEvent.click(screen.getByRole('button', { name: 'Conferir e conectar' }))

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent(text)
    expect(alert).not.toHaveTextContent(SECRET)
  })
})



describe('PlantSetupPage — buscar dados da usina na marca (ADR-094)', () => {
  it('relê o cadastro, diz o que foi preenchido e recarrega os dados', async () => {
    vi.resetModules()
    const fetchPlantSetup = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse(setupPayload()))
      .mockResolvedValue(
        jsonResponse(
          setupPayload({
            technical: { ...setupPayload().technical, dc_capacity_kwp: '6.600' },
          }),
        ),
      )
    const refreshPlantProfile = vi.fn(async () =>
      jsonResponse({ auto_filled: { dc_capacity_kwp: 'BRAND', location: 'BRAND' }, plant_name: 'Casa do Lago' }),
    )
    installApiMock({
      fetchPlantSetup,
      fetchProviderAccount: vi.fn(async () => jsonResponse(CONNECTED)),
      refreshPlantProfile,
    })

    await renderPage('connection')
    fireEvent.click(await screen.findByRole('button', { name: 'Buscar dados da usina na marca' }))

    expect(await screen.findByText(/Dados lidos na NEPViewer: Potência dos painéis, Localização/)).toBeInTheDocument()
    expect(refreshPlantProfile).toHaveBeenCalledWith(singlePlant.id)
    await waitFor(() => expect(fetchPlantSetup).toHaveBeenCalledTimes(2))
  })
})

describe('PlantSetupPage — falha ao carregar as usinas', () => {
  it('"Tentar novamente" busca a lista de usinas de novo, sem recarregar a página (a sessão vive só em memória)', async () => {
    vi.resetModules()
    const resolved = installApiMock()
    const fetchPlants = vi
      .fn()
      .mockRejectedValueOnce(new Error('Falha ao buscar usinas.'))
      .mockResolvedValue([singlePlant])
    vi.doMock('../../lib/api', () => ({ ...resolved, fetchPlants, configureApi: vi.fn() }))
    const reload = vi.fn()
    const originalLocation = window.location
    Object.defineProperty(window, 'location', { configurable: true, value: { ...originalLocation, reload } })

    try {
      await renderPage()
      fireEvent.click(await screen.findByRole('button', { name: 'Tentar novamente' }))

      await waitFor(() => expect(fetchPlants).toHaveBeenCalledTimes(2))
      expect(await screen.findByText('0 de 7')).toBeInTheDocument()
      expect(reload).not.toHaveBeenCalled()
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: originalLocation })
    }
  })
})

describe('PlantSetupPage — Resumo mostra a conexão com o inversor', () => {
  it('sem conta conectada, avisa e leva para a aba Conexão e local', async () => {
    vi.resetModules()
    installApiMock()
    await renderPage()
    const section = await screen.findByRole('region', { name: 'Conexão com o inversor' })
    expect(await within(section).findByText('Nenhuma conta conectada')).toBeInTheDocument()
    const link = within(section).getByRole('link', { name: 'Conectar o inversor' })
    expect(link.getAttribute('href')).toMatch(/minha-usina\/conexao$/)
    expect(within(section).getByTestId('connection-signal')).not.toHaveAttribute('data-live')
  })

  it('conectada, diz que está lendo e quando foi a última leitura', async () => {
    vi.resetModules()
    installApiMock({ fetchProviderAccount: vi.fn(async () => jsonResponse(CONNECTED)) })
    await renderPage()
    const section = await screen.findByRole('region', { name: 'Conexão com o inversor' })
    expect(await within(section).findByText('Conectada, lendo todo dia')).toBeInTheDocument()
    expect(within(section).getByText(/última leitura em/)).toBeInTheDocument()
    expect(within(section).getByRole('link', { name: 'Ver a conexão' })).toBeInTheDocument()
    expect(within(section).getByTestId('connection-signal')).toHaveAttribute('data-live', 'true')
  })
})
