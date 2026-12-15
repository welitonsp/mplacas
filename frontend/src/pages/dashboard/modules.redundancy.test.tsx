import { describe, expect, it, vi } from 'vitest'
import { cleanup, screen } from '@testing-library/react'
import {
  anomalyPayload,
  deviceDailyStatusPayload,
  executivePayload,
  financialReturnUnavailablePayload,
  investorUnavailablePayload,
  jsonResponse,
  monthlyHistoryPayload,
  photovoltaicSummaryPayload,
  plantSetupCompletePayload,
  singlePlant,
} from '../../test/dashboardFixtures'

// Base da API fixa para o teste. Desde a ADR-102 `env.ts` não valida mais
// variável nenhuma (a base é sempre `/api`); o mock só torna as URLs
// esperadas explícitas neste arquivo.
vi.mock('../../env', () => ({
  API_URL: 'https://api.example.test',
}))

// Mock único cobrindo os fetchers dos 4 módulos — este arquivo não testa
// fronteira de fetch por módulo (já coberta, um a um, por
// `OverviewPage.test.tsx`/`ProductionPage.test.tsx`/`FinancialPage.test.tsx`/
// `TechnicalPage.test.tsx`); aqui importa só que os 4 módulos consigam
// carregar dado real para comparar o texto renderizado entre eles.
function installApiMock() {
  vi.doMock('../../lib/api', () => ({
    fetchExecutiveDashboard: vi.fn(async () => jsonResponse(executivePayload)),
    fetchAnomalyHistory: vi.fn(async () => jsonResponse(anomalyPayload)),
    fetchPhotovoltaicSummary: vi.fn(async () => jsonResponse(photovoltaicSummaryPayload)),
    fetchDeviceDailyStatus: vi.fn(async () => jsonResponse(deviceDailyStatusPayload)),
    fetchMonthlyProductionHistory: vi.fn(async () => jsonResponse(monthlyHistoryPayload)),
    fetchMaintenanceEvents: vi.fn(async () => jsonResponse({ detail: 'sem diário neste teste' }, 404)),
    fetchDayCurve: vi.fn(async () => jsonResponse({ detail: 'sem curva neste teste' }, 404)),
    fetchFinancialReturn: vi.fn(async () => jsonResponse(financialReturnUnavailablePayload)),
    fetchPlants: vi.fn(async () => [singlePlant]),
    updateFinancialConfiguration: vi.fn(async () => jsonResponse({})),
    fetchInvestorPanel: vi.fn(async () => jsonResponse(investorUnavailablePayload)),
    fetchPendingBills: vi.fn(async () => jsonResponse({ count: 0, items: [] })),
    fetchPlantSetup: vi.fn(async () => jsonResponse(plantSetupCompletePayload)),
    // ADR-103: a aba Técnica carrega a seção INT-014 sob demanda; sem este mock a
    // renderização quebrava conforme o tempo do carregamento (falha intermitente).
    fetchBacktest: vi.fn(async () =>
      jsonResponse({ plant_id: 'p', model_version: 'INT_014_V1', cycles_evaluated: 0, series: [] }),
    ),
    uploadBillPdf: vi.fn(async () => jsonResponse({})),
    confirmBill: vi.fn(async () => jsonResponse({})),
    rejectBill: vi.fn(async () => jsonResponse({})),
    fetchSavingsGaps: vi.fn(async () => jsonResponse({ count: 0, items: [] })),
    reprocessSavingsGaps: vi.fn(async () => jsonResponse({ count: 0, items: [] })),
    configureApi: vi.fn(),
  }))
}

// `anomalyPayload` (`current_streak_days: 2`) é buscado tanto por
// `OverviewPage` (só para `latestDataDate`) quanto por `ProductionPage`, mas
// só `ProductionPage` repassa `current_streak_days` para
// `ProductionHistoryChart`, que é quem renderiza esta frase — ver
// `ProductionHistoryChart.tsx`. Antes da modularização (ADR-072), um teste em
// `DashboardPage.test.tsx` garantia que essa frase aparecia exatamente uma
// vez "na página inteira"; a asserção foi removida quando `DashboardPage`
// deixou de existir (ver ADR seção "Negativas") porque "a página inteira"
// deixou de fazer sentido com 4 rotas separadas. Este teste retoma a mesma
// garantia, adaptada para "no máximo um dos 4 módulos", montando cada módulo
// isoladamente em sequência (nunca simultaneamente — é assim que o usuário
// real os vê, um por vez, via `DashboardNav`).
const STREAK_PHRASE = /2 dias seguidos com produção abaixo do esperado\./

describe('Módulos do painel — sem redundância cross-módulo (ADR-072, Etapa 6)', () => {
  it('a frase de streak de dias consecutivos aparece só na aba Energia, em nenhum outro módulo', async () => {
    vi.resetModules()
    installApiMock()

    const { renderModule } = await import('../../test/renderModule')
    const {
      DASHBOARD_OVERVIEW_PATH,
      DASHBOARD_PRODUCTION_PATH,
      DASHBOARD_FINANCIAL_PATH,
      DASHBOARD_TECHNICAL_PATH,
    } = await import('../../routes')
    const { OverviewPage } = await import('./OverviewPage')
    const { ProductionPage } = await import('./ProductionPage')
    const { FinancialPage } = await import('./FinancialPage')
    const { TechnicalPage } = await import('./TechnicalPage')

    // Início: busca o mesmo `anomalyPayload` (situação e 7 dias) — a frase
    // de streak não deve aparecer aqui.
    renderModule(<OverviewPage />, DASHBOARD_OVERVIEW_PATH)
    await screen.findByRole('heading', { level: 2, name: 'Precisa de você' })
    expect(screen.queryAllByText(STREAK_PHRASE)).toHaveLength(0)
    cleanup()

    // Produção: única dona legítima da frase.
    renderModule(<ProductionPage />, DASHBOARD_PRODUCTION_PATH)
    expect(await screen.findAllByText(STREAK_PHRASE)).toHaveLength(1)
    cleanup()

    // Financeiro: não busca `anomalies` nenhuma — a frase não pode aparecer.
    renderModule(<FinancialPage />, DASHBOARD_FINANCIAL_PATH)
    await screen.findByText('Detalhes da fatura de jul/26')
    expect(screen.queryAllByText(STREAK_PHRASE)).toHaveLength(0)
    cleanup()

    // Técnico: idem, não busca `anomalies`.
    renderModule(<TechnicalPage />, DASHBOARD_TECHNICAL_PATH)
    await screen.findByText('Bruto')
    expect(screen.queryAllByText(STREAK_PHRASE)).toHaveLength(0)
    cleanup()
  })
})
