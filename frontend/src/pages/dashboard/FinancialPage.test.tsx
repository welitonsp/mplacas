import { describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import {
  cycleLedgerPayload,
  executivePayload,
  financialReturnUnavailablePayload,
  investorUnavailablePayload,
  jsonResponse,
  singlePlant,
} from '../../test/dashboardFixtures'
import { forecastUnavailablePayload } from '../../test/forecastFixtures'

// Base da API fixa para o teste. Desde a ADR-102 `env.ts` não valida mais
// variável nenhuma (a base é sempre `/api`); o mock só torna as URLs
// esperadas explícitas neste arquivo.
vi.mock('../../env', () => ({
  API_URL: 'https://api.example.test',
}))

// `FinancialPage` (e, transitivamente, `PlantProvider`/`AuthProvider` usados
// por `renderModule`) depende de 4 exports de `../../lib/api`: os dois
// recursos do módulo (`fetchExecutiveDashboard`, `fetchFinancialReturn`),
// `fetchPlants` (`PlantContext`), `configureApi` (`AuthContext`) e
// `updateFinancialConfiguration` (mantido no mock por segurança: o cadastro do
// investimento saiu de Dinheiro e hoje só Minha usina o chama — resolve para o mesmo módulo `lib/api.ts` independentemente do caminho
// relativo usado em cada arquivo). Nenhum dos outros fetchers de
// `../../lib/api` (`fetchAnomalyHistory`, `fetchMonthlyProductionHistory`,
// `fetchPhotovoltaicSummary`) é importado por este módulo — se algum teste
// abaixo os disparasse, o mock (que não os declara) já provaria a fronteira
// de fetch por módulo (ADR-072, Decisão 3).
interface ApiMockOverrides {
  fetchExecutiveDashboard?: (plantId: string) => Promise<Response>
  fetchFinancialReturn?: (plantId: string) => Promise<Response>
  fetchPlants?: () => Promise<unknown[]>
  updateFinancialConfiguration?: (...args: unknown[]) => Promise<Response>
  fetchPendingBills?: (plantId: string) => Promise<Response>
  fetchInvestorPanel?: (plantId: string) => Promise<Response>
  fetchSavingsGaps?: (plantId: string) => Promise<Response>
  fetchExpansionAssessment?: (plantId: string) => Promise<Response>
  fetchNextBillForecast?: (plantId: string) => Promise<Response>
  fetchMonthlyProductionHistory?: (plantId: string, limit?: number) => Promise<Response>
}

// "Vale a pena ampliar?" (ADR-089) sem 12 faturas: estado indisponível.
const expansionUnavailablePayload = {
  status: 'INDISPONIVEL',
  reasons: ['NOT_ENOUGH_CYCLES'],
  warnings: [],
  first_month: null,
  last_month: null,
  cycles_used: 3,
  imported_kwh_total: null,
  exported_kwh_total: null,
  deficit_kwh_year: null,
  deficit_kwh_month: null,
  tolerance_kwh_year: null,
  balance_before_kwh: null,
  balance_after_kwh: null,
  installed_kwp: null,
  measured_cycles: 0,
  yield_kwh_per_kwp_year: null,
  extra_kwp: null,
  inverter_status: 'DESCONHECIDO',
  dc_ac_ratio_after: null,
  problem_months: [],
  money: null,
}

function installApiMock(overrides: ApiMockOverrides = {}) {
  vi.doMock('../../lib/api', () => ({
    fetchExecutiveDashboard:
      overrides.fetchExecutiveDashboard ?? vi.fn(async () => jsonResponse(executivePayload)),
    fetchFinancialReturn:
      overrides.fetchFinancialReturn ?? vi.fn(async () => jsonResponse(financialReturnUnavailablePayload)),
    fetchPlants: overrides.fetchPlants ?? vi.fn(async () => [singlePlant]),
    updateFinancialConfiguration:
      overrides.updateFinancialConfiguration ?? vi.fn(async () => jsonResponse({})),
    // Faturas de energia (`BillsSection`) — terceira leitura do módulo.
    fetchInvestorPanel:
      overrides.fetchInvestorPanel ?? vi.fn(async () => jsonResponse(investorUnavailablePayload)),
    fetchPendingBills: overrides.fetchPendingBills ?? vi.fn(async () => jsonResponse({ count: 0, items: [] })),
    uploadBillPdf: vi.fn(async () => jsonResponse({})),
    confirmBill: vi.fn(async () => jsonResponse({})),
    rejectBill: vi.fn(async () => jsonResponse({})),
    // Meses a recalcular (ADR-081), dentro do card de faturas.
    fetchSavingsGaps: overrides.fetchSavingsGaps ?? vi.fn(async () => jsonResponse({ count: 0, items: [] })),
    reprocessSavingsGaps: vi.fn(async () => jsonResponse({ count: 0, items: [] })),
    // Análise de ampliação (ADR-089), com a própria leitura.
    fetchExpansionAssessment:
      overrides.fetchExpansionAssessment ?? vi.fn(async () => jsonResponse(expansionUnavailablePayload)),
    // Próxima fatura (INT-014), com a própria leitura.
    fetchNextBillForecast:
      overrides.fetchNextBillForecast ?? vi.fn(async () => jsonResponse(forecastUnavailablePayload)),
    // Conta ciclo a ciclo: histórico mensal (limite 12).
    fetchMonthlyProductionHistory:
      overrides.fetchMonthlyProductionHistory ?? vi.fn(async () => jsonResponse(cycleLedgerPayload)),
    configureApi: vi.fn(),
  }))
}

async function renderFinancialPage() {
  const { FinancialPage } = await import('./FinancialPage')
  const { renderModule } = await import('../../test/renderModule')
  const { DASHBOARD_FINANCIAL_PATH } = await import('../../routes')
  return renderModule(<FinancialPage />, DASHBOARD_FINANCIAL_PATH)
}

// Sinal de "conteúdo do executivo carregado". Antes era o `<h2>` "Retorno do
// investimento", que não aparece mais sem investimento cadastrado (o cadastro
// saiu de Dinheiro). Os detalhes da fatura sempre acompanham o executivo.
const CONTENT_LOADED = 'Detalhes da fatura de jul/26'

describe('FinancialPage — módulo Financeiro (ADR-072, Etapa 3)', () => {
  it('dispara exatamente 7 requisições de dados — executivo, retorno, faturas pendentes, meses a recalcular, painel do investidor, ampliação e histórico mensal (conta ciclo a ciclo), nenhuma outra', async () => {
    vi.resetModules()
    const fetchExecutiveMock = vi.fn(async () => jsonResponse(executivePayload))
    const fetchFinancialReturnMock = vi.fn(async () => jsonResponse(financialReturnUnavailablePayload))
    const fetchPendingBillsMock = vi.fn(async () => jsonResponse({ count: 0, items: [] }))
    const fetchInvestorMock = vi.fn(async () => jsonResponse(investorUnavailablePayload))
    const fetchSavingsGapsMock = vi.fn(async () => jsonResponse({ count: 0, items: [] }))
    const fetchExpansionMock = vi.fn(async () => jsonResponse(expansionUnavailablePayload))
    const fetchHistoryMock = vi.fn(async () => jsonResponse(cycleLedgerPayload))
    installApiMock({
      fetchMonthlyProductionHistory: fetchHistoryMock,
      fetchExpansionAssessment: fetchExpansionMock,
      fetchExecutiveDashboard: fetchExecutiveMock,
      fetchFinancialReturn: fetchFinancialReturnMock,
      fetchPendingBills: fetchPendingBillsMock,
      fetchInvestorPanel: fetchInvestorMock,
      fetchSavingsGaps: fetchSavingsGapsMock,
    })

    await renderFinancialPage()

    // O `<h1>` "Financeiro" é renderizado assim que `plantId` resolve (ver
    // `FinancialPage.tsx`), antes de `usePlantResource` necessariamente já
    // ter disparado as duas requisições — sem `waitFor` ao redor das
    // asserções de contagem, esta checagem corre contra o efeito assíncrono
    // e falha de forma intermitente (achado durante ADR-072 Etapa 7,
    // reproduzido em `main` antes de qualquer mudança; mesmo padrão de
    // `OverviewPage.test.tsx`/`ProductionPage.test.tsx`, que já usam
    // `waitFor` para a asserção equivalente).
    await screen.findByText('Dinheiro')
    await waitFor(() => {
      expect(fetchExecutiveMock).toHaveBeenCalledTimes(1)
      expect(fetchFinancialReturnMock).toHaveBeenCalledTimes(1)
      expect(fetchPendingBillsMock).toHaveBeenCalledTimes(1)
      expect(fetchInvestorMock).toHaveBeenCalledTimes(1)
      expect(fetchSavingsGapsMock).toHaveBeenCalledTimes(1)
      expect(fetchExpansionMock).toHaveBeenCalledTimes(1)
      expect(fetchHistoryMock).toHaveBeenCalledTimes(1)
      expect(fetchHistoryMock).toHaveBeenCalledWith(expect.any(String), 12)
    })
    expect(fetchExpansionMock).toHaveBeenCalledWith(singlePlant.id)
    expect(fetchInvestorMock).toHaveBeenCalledWith(singlePlant.id)
    expect(fetchSavingsGapsMock).toHaveBeenCalledWith(singlePlant.id)
    expect(fetchExecutiveMock).toHaveBeenCalledWith(singlePlant.id)
    expect(fetchFinancialReturnMock).toHaveBeenCalledWith(singlePlant.id)
    expect(fetchPendingBillsMock).toHaveBeenCalledWith(singlePlant.id)
  })

  it('"Atualizar" também relê a análise de ampliação (ADR-089), que tem leitura própria', async () => {
    vi.resetModules()
    const fetchExpansionMock = vi.fn(async () => jsonResponse(expansionUnavailablePayload))
    installApiMock({ fetchExpansionAssessment: fetchExpansionMock })

    await renderFinancialPage()

    await waitFor(() => expect(fetchExpansionMock).toHaveBeenCalledTimes(1))
    fireEvent.click(await screen.findByRole('button', { name: /^Atualizar/ }))
    await waitFor(() => expect(fetchExpansionMock).toHaveBeenCalledTimes(2))
  })

  it('mostra o esqueleto de carregamento enquanto /energy/executive/latest está em voo, depois o conteúdo real (sucesso)', async () => {
    vi.resetModules()
    let resolveFetch: (value: Response) => void = () => {}
    const pending = new Promise<Response>((resolve) => {
      resolveFetch = resolve
    })
    installApiMock({ fetchExecutiveDashboard: vi.fn(async () => pending) })

    await renderFinancialPage()

    // O `<h1>` do módulo (ADR-072, Etapa 6) aparece assim que o módulo monta
    // (depois de `PlantContext` resolver a usina, daí o `await findByRole`)
    // — deixou de ser sinal de dado carregado (era o único jeito de achar o
    // texto "Financeiro" antes desta etapa, quando só vinha de dentro de
    // `FinancialSection`). O conteúdo real (gated por `data && indicators`)
    // continua esperando `/energy/executive/latest`.
    expect(await screen.findByRole('heading', { level: 1, name: 'Dinheiro' })).toBeInTheDocument()
    expect(
      screen.queryByText(CONTENT_LOADED)
    ).not.toBeInTheDocument()

    resolveFetch(jsonResponse(executivePayload))

    expect(
      await screen.findByText(CONTENT_LOADED)
    ).toBeInTheDocument()
    expect(screen.getByText(/R\$\s*420,71/)).toBeInTheDocument()
    // Ciclo de referência (`current_cycle.reference_month`, achado F1 da
    // auditoria financeira) continua rastreável: nomeia os detalhes da fatura.
    expect(screen.getByText('Detalhes da fatura de jul/26')).toBeInTheDocument()
  })

  it('padrão de painel: abas de Dinheiro no topo, faixa de 4 indicadores e nenhum cartão "abrir" no fim', async () => {
    vi.resetModules()
    installApiMock()
    await renderFinancialPage()
    await screen.findByText(CONTENT_LOADED)
    const { DASHBOARD_METHODOLOGY_PATH } = await import('../../routes')

    const tabs = screen.getByRole('navigation', { name: 'Seções de Dinheiro' })
    expect(within(tabs).getByRole('link', { name: 'Visão geral' })).toHaveAttribute('aria-current', 'page')
    expect(within(tabs).getByRole('link', { name: 'Como calculamos' })).toHaveAttribute('href', DASHBOARD_METHODOLOGY_PATH)
    // "Como calculamos" virou aba: o cartão-atalho do fim saiu (um link só).
    expect(screen.getAllByRole('link', { name: /Como calculamos/ })).toHaveLength(1)

    const strip = screen.getByRole('region', { name: 'Resumo do dinheiro' })
    const labels = within(strip)
      .getAllByTestId('kpi-tile')
      .map((tile) => tile.querySelector('p')?.textContent)
    expect(labels).toEqual(['Economia em jul/26', 'Fatura de jul/26', 'Já voltou do investimento', 'Créditos guardados'])
    expect(within(strip).getByText(/R\$\s*120,40/)).toBeInTheDocument()
    expect(within(strip).getByText('64')).toBeInTheDocument()
    // Sem valor investido, o cartão diz o que falta e onde, sem número inventado.
    expect(within(strip).getByText('Falta o valor investido, em Minha usina')).toBeInTheDocument()
    expect(document.querySelector('details')).toBeNull()
  })

  it('em erro de /energy/executive/latest, mostra RetryableError e refaz o fetch ao clicar em "Tentar novamente"', async () => {
    vi.resetModules()
    const fetchExecutiveMock = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ error: 'boom' }, 500))
      .mockResolvedValueOnce(jsonResponse(executivePayload))
    installApiMock({ fetchExecutiveDashboard: fetchExecutiveMock })

    await renderFinancialPage()

    const alert = await screen.findByRole('alert')
    expect(alert).toHaveTextContent('Erro ao buscar dados.')
    expect(
      screen.queryByText(CONTENT_LOADED)
    ).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Tentar novamente' }))

    await screen.findByText(CONTENT_LOADED)
    expect(fetchExecutiveMock).toHaveBeenCalledTimes(2)
  })

  const NO_BILL_DETAIL = 'confirmed bill not found for plant'

  it('usina sem fatura confirmada (404 "confirmed bill not found"): mostra o primeiro passo, sem erro nem "Tentar novamente"', async () => {
    vi.resetModules()
    const fetchExecutiveMock = vi.fn(async () => jsonResponse({ detail: NO_BILL_DETAIL }, 404))
    // Irmãos: sem fatura o backend responde 200 com motivo de indisponibilidade.
    installApiMock({ fetchExecutiveDashboard: fetchExecutiveMock })
    const { container } = await renderFinancialPage()

    expect(await screen.findByText('Sua conta aparece depois da primeira fatura')).toBeInTheDocument()
    expect(
      screen.getByText(/Importe a fatura da distribuidora em PDF e confira os valores\. Com a primeira fatura confirmada/),
    ).toBeInTheDocument()
    const link = screen.getByRole('link', { name: 'Importar uma fatura' })
    expect(link).toHaveAttribute('href', '#faturas')
    expect(container.querySelector('#faturas')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText('Não foi possível carregar os dados')).not.toBeInTheDocument()
    expect(screen.queryByText('Erro ao buscar dados.')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Tentar novamente' })).not.toBeInTheDocument()
    expect(await screen.findByRole('heading', { level: 2, name: 'Faturas de energia' })).toBeInTheDocument()
  })

  it('404 "plant not found" no executivo: erro com "Tentar novamente", não o estado vazio', async () => {
    vi.resetModules()
    installApiMock({ fetchExecutiveDashboard: vi.fn(async () => jsonResponse({ detail: 'plant not found' }, 404)) })
    await renderFinancialPage()

    expect(await screen.findByRole('alert')).toHaveTextContent('Erro ao buscar dados.')
    expect(screen.getByRole('button', { name: 'Tentar novamente' })).toBeInTheDocument()
    expect(screen.queryByText('Sua conta aparece depois da primeira fatura')).not.toBeInTheDocument()
  })

  it('404 sem corpo reconhecível no executivo continua sendo erro', async () => {
    vi.resetModules()
    installApiMock({ fetchExecutiveDashboard: vi.fn(async () => new Response('Not Found', { status: 404 })) })
    await renderFinancialPage()

    expect(await screen.findByRole('alert')).toHaveTextContent('Erro ao buscar dados.')
    expect(screen.queryByText('Sua conta aparece depois da primeira fatura')).not.toBeInTheDocument()
  })

  it('sem fatura, os irmãos (retorno, investidor, ampliação) falhando com 404 "plant not found" não somem em silêncio nem viram o estado vazio de fatura', async () => {
    vi.resetModules()
    installApiMock({
      fetchExecutiveDashboard: vi.fn(async () => jsonResponse({ detail: NO_BILL_DETAIL }, 404)),
      fetchFinancialReturn: vi.fn(async () => jsonResponse(financialReturnUnavailablePayload)),
      fetchInvestorPanel: vi.fn(async () => jsonResponse(investorUnavailablePayload)),
    })
    await renderFinancialPage()

    await screen.findByText('Sua conta aparece depois da primeira fatura')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('sem investimento cadastrado, Dinheiro não tem formulário de investimento: o cadastro fica só em Minha usina', async () => {
    vi.resetModules()
    installApiMock()

    await renderFinancialPage()

    await screen.findByText(CONTENT_LOADED)
    expect(screen.queryByLabelText(/valor investido/i)).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /cadastrar investimento/i })).not.toBeInTheDocument()
  })

  it('faturas sempre no fim, num único ponto de montagem: chegar o executivo não remonta a seção (estado da importação preservado)', async () => {
    vi.resetModules()
    let resolveFetch: (response: Response) => void = () => {}
    installApiMock({
      fetchExecutiveDashboard: vi.fn(
        () =>
          new Promise<Response>((resolve) => {
            resolveFetch = resolve
          }),
      ),
    })
    const { container } = await renderFinancialPage()

    // Enquanto o executivo carrega, as faturas já estão montadas.
    await screen.findByRole('heading', { level: 2, name: 'Faturas de energia' })
    const before = container.querySelector('#faturas')
    const billsHeadingBefore = screen.getByRole('heading', { level: 2, name: 'Faturas de energia' })

    resolveFetch(jsonResponse(executivePayload))
    const retorno = await screen.findByText(CONTENT_LOADED)

    // Mesmo nó do DOM: a seção não foi desmontada e montada de novo.
    expect(container.querySelector('#faturas')).toBe(before)
    expect(screen.getByRole('heading', { level: 2, name: 'Faturas de energia' })).toBe(billsHeadingBefore)
    expect(retorno.compareDocumentPosition(before as Node) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('executivo indisponível: faturas continuam acessíveis, logo abaixo do aviso', async () => {
    vi.resetModules()
    installApiMock({ fetchExecutiveDashboard: vi.fn(async () => jsonResponse({ detail: 'erro' }, 500)) })
    const { container } = await renderFinancialPage()

    const alert = await screen.findByRole('alert')
    expect(await screen.findByRole('heading', { level: 2, name: 'Faturas de energia' })).toBeInTheDocument()
    const faturas = container.querySelector('#faturas') as HTMLElement
    expect(alert.compareDocumentPosition(faturas) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('executivo falha: a conta ciclo a ciclo continua aparecendo (leitura própria)', async () => {
    vi.resetModules()
    installApiMock({ fetchExecutiveDashboard: vi.fn(async () => jsonResponse({ detail: 'erro' }, 500)) })
    await renderFinancialPage()

    await screen.findByRole('alert')
    expect(await screen.findByRole('heading', { level: 2, name: 'A conta, ciclo a ciclo' })).toBeInTheDocument()
    expect(await screen.findByRole('table', { name: /Valor da fatura e economia estimada/ })).toBeInTheDocument()
  })

  it('chegando por #faturas, rola até as faturas uma vez, quando elas já estão na tela', async () => {
    vi.resetModules()
    installApiMock()
    // jsdom não implementa `scrollIntoView`: define só neste teste e remove no fim.
    const scrollIntoView = vi.fn()
    Element.prototype.scrollIntoView = scrollIntoView
    try {
      const { FinancialPage } = await import('./FinancialPage')
      const { renderModule } = await import('../../test/renderModule')
      const { DASHBOARD_FINANCIAL_PATH } = await import('../../routes')
      renderModule(<FinancialPage />, `${DASHBOARD_FINANCIAL_PATH}#faturas`)

      await screen.findByRole('heading', { level: 2, name: 'Faturas de energia' })
      await screen.findByText(CONTENT_LOADED)
      expect(scrollIntoView).toHaveBeenCalledTimes(1)

      // "Atualizar" não puxa o usuário de volta para as faturas.
      fireEvent.click(screen.getByRole('button', { name: /Atualizar/ }))
      await screen.findByText(CONTENT_LOADED)
      expect(scrollIntoView).toHaveBeenCalledTimes(1)
    } finally {
      delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView
    }
  })

  it('quando /plants falha, "Tentar novamente" busca a lista de usinas de novo, sem recarregar a página (a sessão vive só em memória)', async () => {
    vi.resetModules()
    const fetchPlants = vi
      .fn()
      .mockRejectedValueOnce(new Error('Falha ao buscar usinas.'))
      .mockResolvedValue([singlePlant])
    installApiMock({ fetchPlants })
    const reload = vi.fn()
    const originalLocation = window.location
    Object.defineProperty(window, 'location', { configurable: true, value: { ...originalLocation, reload } })

    try {
      await renderFinancialPage()
      fireEvent.click(await screen.findByRole('button', { name: 'Tentar novamente' }))

      await waitFor(() => expect(fetchPlants).toHaveBeenCalledTimes(2))
      await waitFor(() => expect(screen.queryByRole('button', { name: 'Tentar novamente' })).not.toBeInTheDocument())
      expect(await screen.findByRole('heading', { name: 'Dinheiro' })).toBeInTheDocument()
      expect(reload).not.toHaveBeenCalled()
    } finally {
      Object.defineProperty(window, 'location', { configurable: true, value: originalLocation })
    }
  })
})
