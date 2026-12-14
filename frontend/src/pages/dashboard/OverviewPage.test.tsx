import { afterEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import {
  anomalyPayload,
  executivePayload,
  financialReturnUnavailablePayload,
  jsonResponse,
  plantSetupCompletePayload,
  singlePlant,
} from '../../test/dashboardFixtures'

// Base da API fixa para o teste. Desde a ADR-102 `env.ts` não valida mais
// variável nenhuma (a base é sempre `/api`); o mock só torna as URLs
// esperadas explícitas neste arquivo.
vi.mock('../../env', () => ({
  API_URL: 'https://api.example.test',
}))

// Aba Início (ADR-083): quatro recursos de leitura — executivo, produção
// diária, retorno do investimento e cadastro da usina — mais `fetchPlants`
// (`PlantContext`) e `configureApi` (`AuthContext`). Nenhum outro fetcher é
// declarado: se a aba disparasse outro, o teste quebraria (fronteira de fetch
// por módulo, ADR-072, Decisão 3).
// `/reports/monthly/history` (2 ciclos mais recentes): créditos e lembrete.
function historyPayload(cycles: unknown[]) {
  return { plant_id: singlePlant.id, limit: 2, cycles_returned: cycles.length, cycles }
}

function historyCycle(overrides: Record<string, unknown> = {}) {
  return {
    reference_month: '2026-07',
    bill_id: '77777777-7777-7777-7777-777777777777',
    status: 'STABLE',
    cycle_start: '2026-06-15',
    cycle_end: '2026-07-14',
    utility_check: { verdict: 'OK', missing_credits_kwh: '0.00', loss_confirmed: false, reasons: [] },
    ...overrides,
  }
}

interface ApiMockOverrides {
  executivePayload?: unknown
  setupPayload?: unknown
  financialReturnPayload?: unknown
  fetchExecutiveDashboard?: (plantId: string) => Promise<Response>
  fetchAnomalyHistory?: (plantId: string, days?: number) => Promise<Response>
  fetchFinancialReturn?: (plantId: string) => Promise<Response>
  fetchPlantSetup?: (plantId: string) => Promise<Response>
  importProductionHistory?: (plantId: string) => Promise<Response>
  fetchMonthlyProductionHistory?: (plantId: string, limit?: number) => Promise<Response>
}

function installApiMock(overrides: ApiMockOverrides = {}) {
  vi.doMock('../../lib/api', () => ({
    fetchExecutiveDashboard:
      overrides.fetchExecutiveDashboard ??
      vi.fn(async () => jsonResponse(overrides.executivePayload ?? executivePayload)),
    fetchAnomalyHistory: overrides.fetchAnomalyHistory ?? vi.fn(async () => jsonResponse(anomalyPayload)),
    fetchFinancialReturn:
      overrides.fetchFinancialReturn ??
      vi.fn(async () => jsonResponse(overrides.financialReturnPayload ?? financialReturnUnavailablePayload)),
    fetchPlantSetup:
      overrides.fetchPlantSetup ?? vi.fn(async () => jsonResponse(overrides.setupPayload ?? plantSetupCompletePayload)),
    fetchMonthlyProductionHistory:
      overrides.fetchMonthlyProductionHistory ?? vi.fn(async () => jsonResponse(historyPayload([]))),
    fetchPlants: vi.fn(async () => [singlePlant]),
    importProductionHistory: overrides.importProductionHistory ?? vi.fn(async () => jsonResponse({ days_received: 0 })),
    configureApi: vi.fn(),
  }))
}

async function renderHome(overrides: ApiMockOverrides = {}) {
  vi.resetModules()
  installApiMock(overrides)
  const { OverviewPage } = await import('./OverviewPage')
  const { renderModule } = await import('../../test/renderModule')
  const { DASHBOARD_OVERVIEW_PATH } = await import('../../routes')
  return renderModule(<OverviewPage />, DASHBOARD_OVERVIEW_PATH)
}

// O fixture de produção termina em 30/07/2026. Fixar "hoje" no dia seguinte
// mantém a situação estável (a regra de telemetria parada depende da data).
function freezeToday(iso = '2026-07-31T10:00:00') {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(iso))
}

afterEach(() => {
  vi.useRealTimers()
})

const cycleWithBill = {
  ...executivePayload,
  current_cycle: {
    ...executivePayload.current_cycle,
    reference_month: '2026-09',
    indicators: {
      ...executivePayload.current_cycle.indicators,
      estimated_savings_brl: '612.16',
      total_amount_brl: '70.22',
      bill_without_solar_brl: '682.38',
    },
  },
}

const returnReached = {
  ...financialReturnUnavailablePayload,
  investment_amount_brl: '11200.00',
  accumulated_savings_brl: '15435.79',
  average_monthly_savings_brl: '617.43',
  cycles_counted: 25,
  cycles_expected: 26,
  roi_percent: '137.8',
  net_gain_percent: '37.8',
  investment_recovered: true,
  payback_projection_months: 25,
  unavailable_reason: null,
  payback_unavailable_reason: null,
}

describe('OverviewPage — aba Início (ADR-083)', () => {
  it('dispara exatamente 5 requisições de dados, uma de cada recurso, com a usina ativa', async () => {
    freezeToday()
    const mocks = {
      fetchExecutiveDashboard: vi.fn(async () => jsonResponse(executivePayload)),
      fetchAnomalyHistory: vi.fn(async () => jsonResponse(anomalyPayload)),
      fetchFinancialReturn: vi.fn(async () => jsonResponse(financialReturnUnavailablePayload)),
      fetchPlantSetup: vi.fn(async () => jsonResponse(plantSetupCompletePayload)),
      fetchMonthlyProductionHistory: vi.fn(async () => jsonResponse(historyPayload([]))),
    }
    await renderHome(mocks)

    await screen.findByRole('heading', { level: 2, name: 'Precisa de você' })
    await waitFor(() => {
      for (const mock of Object.values(mocks)) expect(mock).toHaveBeenCalledTimes(1)
    })
    for (const [name, mock] of Object.entries(mocks)) {
      // O histórico mensal pede só os 2 ciclos mais recentes.
      if (name === 'fetchMonthlyProductionHistory') expect(mock).toHaveBeenCalledWith(singlePlant.id, 2)
      else expect(mock).toHaveBeenCalledWith(singlePlant.id)
    }
  })

  it('título "Início" e a ordem de leitura: situação → indicadores → 30 dias → precisa de você → conta → diagnósticos', async () => {
    freezeToday()
    await renderHome({ executivePayload: cycleWithBill })

    expect(await screen.findByRole('heading', { level: 1, name: 'Início' })).toBeInTheDocument()
    const status = await screen.findByTestId('home-status')
    const kpis = screen.getByRole('region', { name: 'Resumo da usina' })
    const generation = await screen.findByRole('region', { name: 'Geração dos últimos 30 dias' })
    const todo = screen.getByRole('region', { name: 'Precisa de você' })
    const bill = await screen.findByRole('region', { name: 'Sua conta de luz em set/26' })
    const diagnostics = screen.getByRole('region', { name: 'Diagnósticos do ciclo set/26' })

    const order = [status, kpis, generation, todo, bill, diagnostics]
    for (let index = 1; index < order.length; index += 1) {
      expect(order[index - 1].compareDocumentPosition(order[index]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    }
  })

  it('situação: leitura de ontem → frase única, sem "Atenção", "Diretriz" ou plano de ação', async () => {
    freezeToday()
    await renderHome()

    const status = await screen.findByTestId('home-status')
    expect(status).toHaveAttribute('data-tone', 'neutral')
    expect(within(status).getByRole('heading', { level: 2, name: 'Sua usina está gerando' })).toBeInTheDocument()
    expect(within(status).getByText('Último dia: 40 kWh · dado de 30/07')).toBeInTheDocument()

    for (const removed of ['Indicador chave', 'Diretriz', 'Plano de ação', 'Responsável sugerido', 'Próximo check']) {
      expect(screen.queryByText(removed)).not.toBeInTheDocument()
    }
  })

  it('situação: sem leitura há dias → avisa falta de comunicação', async () => {
    freezeToday('2026-08-05T10:00:00')
    await renderHome()

    const status = await screen.findByTestId('home-status')
    expect(status).toHaveAttribute('data-tone', 'warning')
    expect(within(status).getByText('Sem leitura da usina desde 30/07')).toBeInTheDocument()
  })

  it('dinheiro: economia e retorno na faixa do topo, conta com e sem a usina no cartão, link para a aba Dinheiro', async () => {
    freezeToday()
    await renderHome({ executivePayload: cycleWithBill, financialReturnPayload: returnReached })

    const kpis = await screen.findByRole('region', { name: 'Resumo da usina' })
    expect(await within(kpis).findByText('Economia em set/26')).toBeInTheDocument()
    expect(within(kpis).getByText('R$ 612,16')).toBeInTheDocument()
    expect(within(kpis).getByText('Sem a usina seriam R$ 682,38')).toBeInTheDocument()
    expect(await within(kpis).findByText('138%')).toBeInTheDocument()
    expect(within(kpis).getByText('Lucro de 38%')).toBeInTheDocument()
    expect(within(kpis).getByText('R$ 15.435,79 de R$ 11.200,00 investidos')).toBeInTheDocument()

    const bill = await screen.findByRole('region', { name: 'Sua conta de luz em set/26' })
    expect(within(bill).getByText('Estimado', { exact: true })).toBeInTheDocument()
    expect(within(bill).getByText('R$ 682,38')).toBeInTheDocument()
    expect(within(bill).getByText('R$ 70,22')).toBeInTheDocument()
    expect(within(bill).getByText('R$ 612,16')).toBeInTheDocument()
    expect(within(bill).getByRole('link', { name: /Ver meu dinheiro/ })).toHaveAttribute('href', '/dashboard/dinheiro')
  })

  it('dinheiro: sem investimento cadastrado, explica em vez de mostrar barra vazia', async () => {
    freezeToday()
    await renderHome()

    const kpis = await screen.findByRole('region', { name: 'Resumo da usina' })
    expect(await within(kpis).findByText(/cadastre o valor investido/)).toBeInTheDocument()
    expect(within(kpis).getByText('Ainda não calculado')).toBeInTheDocument()
    expect(within(kpis).queryByText('0%')).not.toBeInTheDocument()
  })

  it('30 dias de calendário: dias sem leitura aparecem como lacuna, com o esperado e a tabela para leitor de tela', async () => {
    freezeToday()
    await renderHome()

    // O fixture só tem 29/07 (38 de 44, ATTENTION) e 30/07 (40 de 44): o
    // backend omite os dias sem leitura.
    const generation = await screen.findByRole('region', { name: 'Geração dos últimos 30 dias' })
    expect(within(generation).getAllByTestId('home-generation-bar')).toHaveLength(2)
    expect(within(generation).getAllByTestId('home-generation-gap')).toHaveLength(28)
    expect(within(generation).getAllByTestId('home-generation-bar').map((bar) => bar.dataset.level)).toEqual([
      'ATTENTION',
      'NORMAL',
    ])
    expect(
      within(generation).getByRole('img', {
        name: 'Geração diária de 01/07 a 30/07: 78 kWh em 2 dias com leitura, 28 dias sem leitura, 1 abaixo do esperado. A tabela a seguir tem o valor de cada dia.',
      }),
    ).toBeInTheDocument()
    const table = within(generation).getByRole('table', { name: 'Geração por dia, em kWh' })
    expect(within(table).getAllByRole('row')).toHaveLength(31)
    expect(within(table).getByRole('row', { name: '29/07 38 kWh 44 kWh Atenção' })).toBeInTheDocument()
    expect(within(generation).getByRole('link', { name: /Ver minha energia/ })).toHaveAttribute('href', '/dashboard/energia')

    // A faixa do topo resume a mesma janela.
    const kpis = screen.getByRole('region', { name: 'Resumo da usina' })
    expect(within(kpis).getByText('Média de 39 kWh por dia · 28 dias sem leitura')).toBeInTheDocument()
    expect(within(kpis).getByText('89%')).toBeInTheDocument()
    expect(within(kpis).getByText('Dentro do esperado')).toBeInTheDocument()
  })

  it('precisa de você: nada pendente diz isso, e explica o dia sem leitura sem pedir ação', async () => {
    freezeToday()
    await renderHome({
      executivePayload: {
        ...cycleWithBill,
        current_cycle: {
          ...cycleWithBill.current_cycle,
          quality: { missing_days: 1, provisional_days: 0, incomplete_days: 0, unavailable_days: 0 },
          diagnostics: [
            {
              code: 'MISSING_PRODUCTION_DAYS',
              severity: 'WARNING',
              message: 'O ciclo possui 1 dia(s) sem produção consolidada.',
              recommended_action: 'Executar backfill e validar a comunicação dos microinversores.',
            },
          ],
        },
      },
    })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    expect(await within(todo).findByText('Nada pendente.')).toBeInTheDocument()
    expect(
      within(todo).getByText(
        '1 dia do ciclo set/26 ficou sem leitura do inversor, então a produção e a economia desse ciclo podem estar um pouco abaixo do real. Não é algo que você precise resolver.',
      ),
    ).toBeInTheDocument()
    expect(within(todo).queryByText(/backfill/)).not.toBeInTheDocument()
    // A economia desse ciclo é parcial, e o selo diz isso.
    const bill = screen.getByRole('region', { name: 'Sua conta de luz em set/26' })
    expect(within(bill).getByText('Estimado · ciclo parcial')).toBeInTheDocument()
  })

  it('precisa de você: lacuna CRÍTICA de telemetria (3+ dias) não vira tarefa de "backfill"', async () => {
    freezeToday()
    await renderHome({
      executivePayload: {
        ...executivePayload,
        current_cycle: {
          ...executivePayload.current_cycle,
          quality: { missing_days: 3, provisional_days: 0, incomplete_days: 0, unavailable_days: 0 },
          diagnostics: [
            {
              code: 'MISSING_DAILY_DATA',
              severity: 'CRITICAL',
              message: 'O ciclo possui 3 dia(s) sem produção consolidada.',
              recommended_action: 'Executar backfill e validar a comunicação dos microinversores.',
            },
          ],
        },
      },
    })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    expect(await within(todo).findByText('Nada pendente.')).toBeInTheDocument()
    expect(within(todo).queryByText(/backfill/)).not.toBeInTheDocument()
    expect(within(todo).getByText(/3 dias do ciclo jul\/26 ficaram sem leitura do inversor/)).toBeInTheDocument()
  })

  it('precisa de você: cadastro incompleto, faturas pendentes e diagnóstico crítico viram ações', async () => {
    freezeToday()
    await renderHome({
      setupPayload: { ...plantSetupCompletePayload, completed: 5, pending_bills: 2 },
      executivePayload: {
        ...executivePayload,
        current_cycle: {
          ...executivePayload.current_cycle,
          diagnostics: [
            {
              code: 'INVERTER_OFFLINE',
              severity: 'CRITICAL',
              message: 'Um inversor parou de produzir.',
              recommended_action: 'Verifique o disjuntor do inversor.',
            },
          ],
        },
      },
    })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    expect(await within(todo).findByRole('link', { name: /Completar o cadastro da usina/ })).toHaveAttribute(
      'href',
      '/dashboard/minha-usina',
    )
    expect(within(todo).getByRole('link', { name: /Conferir 2 faturas importadas/ })).toHaveAttribute('href', '/dashboard/dinheiro#faturas')
    expect(within(todo).queryByText('Nada pendente.')).not.toBeInTheDocument()

    // Diagnóstico crítico leva à lista completa, visível no próprio Início:
    // o foco vai para o título dela.
    const diagnostics = screen.getByRole('region', { name: 'Diagnósticos do ciclo jul/26' })
    expect(within(diagnostics).getByText('Um inversor parou de produzir.')).toBeInTheDocument()
    fireEvent.click(within(todo).getByRole('button', { name: /Um inversor parou de produzir/ }))
    expect(within(diagnostics).getByRole('heading', { level: 2, name: 'Diagnósticos do ciclo jul/26' })).toHaveFocus()
  })

  it('créditos sem explicação no último ciclo: tarefa no topo, com link para a aba Energia', async () => {
    freezeToday()
    await renderHome({
      setupPayload: { ...plantSetupCompletePayload, completed: 5 },
      fetchMonthlyProductionHistory: vi.fn(async () =>
        jsonResponse(
          historyPayload([
            historyCycle({
              utility_check: { verdict: 'LOSS', missing_credits_kwh: '87.40', loss_confirmed: false, reasons: [] },
            }),
          ]),
        ),
      ),
    })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    const link = await within(todo).findByRole('link', { name: /Créditos sem explicação no ciclo jul\/26/ })
    expect(link).toHaveAttribute('href', '/dashboard/energia')
    expect(link).toHaveTextContent('A fatura não mostra 87,4 kWh nem como abatimento nem como saldo.')
    const links = within(todo).getAllByRole('link')
    expect(links[0]).toBe(link)
    expect(links).toHaveLength(2)
  })

  it('mais de 40 dias do fim do último ciclo: lembra da fatura, com link para o envio em Dinheiro', async () => {
    freezeToday('2026-09-01T10:00:00')
    await renderHome({
      fetchMonthlyProductionHistory: vi.fn(async () => jsonResponse(historyPayload([historyCycle()]))),
    })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    const link = await within(todo).findByRole('link', { name: /A fatura de agosto já deve ter chegado/ })
    expect(link).toHaveAttribute('href', '/dashboard/dinheiro#faturas')
    expect(link).toHaveTextContent('Envie o PDF para conferir os créditos.')
    expect(within(todo).queryByText('Nada pendente.')).not.toBeInTheDocument()
  })

  it('histórico mensal falhando: a tela segue com as tarefas de sempre, sem tarefa nova nem aviso de erro', async () => {
    freezeToday()
    await renderHome({
      setupPayload: { ...plantSetupCompletePayload, completed: 5 },
      fetchMonthlyProductionHistory: vi.fn(async () => jsonResponse({ detail: 'erro' }, 500)),
    })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    expect(await within(todo).findByRole('link', { name: /Completar o cadastro da usina/ })).toBeInTheDocument()
    expect(within(todo).getAllByRole('link')).toHaveLength(1)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1, name: 'Início' })).toBeInTheDocument()
  })

  it('histórico mensal fora do contrato: sem tarefa, e nunca "Nada pendente."', async () => {
    freezeToday('2026-09-01T10:00:00')
    await renderHome({ fetchMonthlyProductionHistory: vi.fn(async () => jsonResponse({ cycles: 'x' })) })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    expect(
      await within(todo).findByText('Não foi possível conferir os créditos do último ciclo agora.'),
    ).toBeInTheDocument()
    expect(within(todo).queryByText('Nada pendente.')).not.toBeInTheDocument()
  })

  it('falha ao ler o cadastro: diz que não conseguiu conferir, nunca "Nada pendente."', async () => {
    freezeToday()
    await renderHome({ fetchPlantSetup: vi.fn(async () => jsonResponse({ detail: 'erro' }, 500)) })

    const todo = await screen.findByRole('region', { name: 'Precisa de você' })
    expect(
      await within(todo).findByText(
        'Não foi possível conferir o cadastro e as faturas pendentes agora. Use Atualizar para tentar de novo.',
      ),
    ).toBeInTheDocument()
    expect(within(todo).queryByText('Nada pendente.')).not.toBeInTheDocument()
    expect(screen.getByTestId('home-status')).toBeInTheDocument()
  })

  it('histórico diário 404 (nada em 90 dias): a situação avisa, não some', async () => {
    freezeToday()
    await renderHome({ fetchAnomalyHistory: vi.fn(async () => jsonResponse({ detail: 'not found' }, 404)) })

    const status = await screen.findByTestId('home-status')
    expect(status).toHaveAttribute('data-tone', 'warning')
    expect(within(status).getByText('Nenhuma leitura da usina nos últimos 90 dias')).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Geração dos últimos 30 dias' })).not.toBeInTheDocument()
    expect(within(screen.getByRole('region', { name: 'Resumo da usina' })).getAllByText('Sem leitura nos últimos 90 dias')).toHaveLength(2)
  })

  it('histórico diário com erro de servidor: diz que não conseguiu ler', async () => {
    freezeToday()
    await renderHome({ fetchAnomalyHistory: vi.fn(async () => jsonResponse({ detail: 'erro' }, 500)) })

    const status = await screen.findByTestId('home-status')
    expect(within(status).getByText('Não foi possível ler a produção da usina agora')).toBeInTheDocument()
  })

  it('diagnósticos do ciclo ficam visíveis, sem seção recolhida para abrir', async () => {
    freezeToday()
    const { container } = await renderHome()

    const diagnostics = await screen.findByRole('region', { name: 'Diagnósticos do ciclo jul/26' })
    expect(diagnostics).toHaveAttribute('id', 'diagnosticos')
    expect(within(diagnostics).getByRole('heading', { level: 3, name: 'Diagnósticos' })).toBeInTheDocument()
    expect(container.querySelector('details')).toBeNull()
  })

  it('erro do executivo: "Tentar novamente" refaz os 4 recursos', async () => {
    freezeToday()
    const fetchExecutiveDashboard = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: 'erro' }, 500))
      .mockResolvedValue(jsonResponse(executivePayload))
    const fetchAnomalyHistory = vi.fn(async () => jsonResponse(anomalyPayload))
    const fetchFinancialReturn = vi.fn(async () => jsonResponse(financialReturnUnavailablePayload))
    const fetchPlantSetup = vi.fn(async () => jsonResponse(plantSetupCompletePayload))
    await renderHome({ fetchExecutiveDashboard, fetchAnomalyHistory, fetchFinancialReturn, fetchPlantSetup })

    fireEvent.click(await screen.findByRole('button', { name: 'Tentar novamente' }))

    await screen.findByRole('region', { name: /Sua conta de luz em/ })
    expect(fetchExecutiveDashboard).toHaveBeenCalledTimes(2)
    expect(fetchAnomalyHistory).toHaveBeenCalledTimes(2)
    expect(fetchFinancialReturn).toHaveBeenCalledTimes(2)
    expect(fetchPlantSetup).toHaveBeenCalledTimes(2)
  })
})

// ADR-097: usina recém-conectada — sem fatura e sem leitura ainda.
describe('Início de usina recém-conectada', () => {
  afterEach(() => {
    vi.doUnmock('../../contexts/MeContext')
  })

  function asRole(role: 'ADMIN' | 'READ_ONLY') {
    vi.doMock('../../contexts/MeContext', () => ({
      useMe: () => ({ me: { role }, loading: false }),
    }))
  }

  it('sem fatura (executivo 404): estado vazio com caminho, nunca "Erro ao buscar dados"', async () => {
    freezeToday()
    await renderHome({ fetchExecutiveDashboard: vi.fn(async () => jsonResponse({ detail: 'confirmed bill not found for plant' }, 404)) })

    const card = await screen.findByTestId('home-no-cycle')
    expect(within(card).getByText('A economia aparece depois da primeira fatura')).toBeInTheDocument()
    expect(within(card).getByRole('link', { name: 'Enviar a fatura em Dinheiro' })).toBeInTheDocument()
    expect(screen.queryByText('Erro ao buscar dados.')).not.toBeInTheDocument()
  })

  it('executivo 404 "plant not found": erro com "Tentar novamente", não o estado de primeira fatura', async () => {
    freezeToday()
    await renderHome({ fetchExecutiveDashboard: vi.fn(async () => jsonResponse({ detail: 'plant not found' }, 404)) })

    expect(await screen.findByText('Erro ao buscar dados.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tentar novamente' })).toBeInTheDocument()
    expect(screen.queryByTestId('home-no-cycle')).not.toBeInTheDocument()
  })

  it('executivo 500: erro com "Tentar novamente"', async () => {
    freezeToday()
    await renderHome({ fetchExecutiveDashboard: vi.fn(async () => jsonResponse({ detail: 'boom' }, 500)) })

    expect(await screen.findByText('Erro ao buscar dados.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Tentar novamente' })).toBeInTheDocument()
    expect(screen.queryByTestId('home-no-cycle')).not.toBeInTheDocument()
  })

  it('sem leitura: o ADMIN já busca a produção na marca e o Início recarrega', async () => {
    freezeToday()
    let readings = 0
    const fetchAnomalyHistory = vi.fn(async () =>
      readings > 0 ? jsonResponse(anomalyPayload) : jsonResponse({ detail: 'x' }, 404),
    )
    const importProductionHistory = vi.fn(async () => {
      readings = 1
      return jsonResponse({ days_received: 88, days_changed: 88 })
    })
    asRole('ADMIN')
    const { resetHistoryAutoImportForTests } = await import('../../components/home/HomeHistoryImport')
    resetHistoryAutoImportForTests()
    await renderHome({ fetchAnomalyHistory, importProductionHistory })

    await waitFor(() => expect(importProductionHistory).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(fetchAnomalyHistory).toHaveBeenCalledTimes(2))
    expect(screen.queryByText('Nenhuma leitura da usina nos últimos 90 dias')).not.toBeInTheDocument()
  })

  it('a marca sem produção: explica e oferece tentar de novo', async () => {
    freezeToday()
    asRole('ADMIN')
    const importProductionHistory = vi.fn(async () => jsonResponse({ days_received: 0 }))
    await renderHome({
      fetchAnomalyHistory: vi.fn(async () => jsonResponse({ detail: 'x' }, 404)),
      importProductionHistory,
    })

    const box = await screen.findByTestId('home-history-import')
    expect(
      await within(box).findByText(/A marca ainda não tem produção registrada/),
    ).toBeInTheDocument()
    fireEvent.click(within(box).getByRole('button', { name: 'Buscar produção na marca' }))
    await waitFor(() => expect(importProductionHistory).toHaveBeenCalledTimes(2))
  })

  it('integração da marca desativada (409): explica, sem botão e sem repetir a requisição', async () => {
    freezeToday()
    asRole('ADMIN')
    const importProductionHistory = vi.fn(async () => jsonResponse({ detail: 'provider_discontinued' }, 409))
    const { resetHistoryAutoImportForTests } = await import('../../components/home/HomeHistoryImport')
    resetHistoryAutoImportForTests()
    await renderHome({
      fetchAnomalyHistory: vi.fn(async () => jsonResponse({ detail: 'x' }, 404)),
      importProductionHistory,
    })
    const box = await screen.findByTestId('home-history-import')
    expect(
      await within(box).findByText(
        'A integração com essa marca foi desativada. Seu histórico continua disponível.',
      ),
    ).toBeInTheDocument()
    expect(within(box).queryByRole('button')).not.toBeInTheDocument()
    expect(within(box).queryByText(/Tente novamente|ShinePhone|Growatt/)).not.toBeInTheDocument()
    // Espera um pouco para garantir que nada re-dispara sozinho.
    await new Promise((resolve) => setTimeout(resolve, 50))
    expect(importProductionHistory).toHaveBeenCalledTimes(1)
  })

  it('quem só lê não dispara a importação', async () => {
    freezeToday()
    asRole('READ_ONLY')
    const importProductionHistory = vi.fn(async () => jsonResponse({ days_received: 5 }))
    await renderHome({
      fetchAnomalyHistory: vi.fn(async () => jsonResponse({ detail: 'x' }, 404)),
      importProductionHistory,
    })
    await screen.findByText('Nenhuma leitura da usina nos últimos 90 dias')
    expect(screen.queryByTestId('home-history-import')).not.toBeInTheDocument()
    expect(importProductionHistory).not.toHaveBeenCalled()
  })
})
