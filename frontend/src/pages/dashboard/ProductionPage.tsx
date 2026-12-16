import { lazy, Suspense, useMemo, useState } from 'react'
import {
  fetchAnomalyHistory,
  fetchExecutiveDashboard,
  fetchMaintenanceEvents,
  fetchDayCurve,
  fetchMonthlyProductionHistory,
  fetchPhotovoltaicSummary,
} from '../../lib/api'
import { parseMaintenanceEvents } from '../../lib/dashboard/maintenance-contracts'
import { parseDayCurve } from '../../lib/dashboard/day-curve-contracts'
import { usePlant } from '../../contexts/PlantContext'
import { usePlantResource } from '../../hooks/usePlantResource'
import { useModuleTitle } from '../../hooks/useModuleTitle'
import type { AnomalyDashboardResponse, AnomalyFetchError, AnomalyFetchState } from '../../lib/dashboard/contracts'
import {
  NO_CYCLE,
  classifyAnomalyErrorStatus,
  classifyExecutiveFailure,
  parseAnomalyDashboard,
  parseExecutiveDashboard,
} from '../../lib/dashboard/contracts'
import { generationDaysFromPoints, summarizeGeneration } from '../../lib/dashboard/home'
import { latestProductionDays } from '../../lib/dashboard/production-alerts'
import { formatCycleLabel } from '../../lib/format'
import { parseMonthlyProductionHistory } from '../../lib/dashboard/monthly-history-contracts'
import type { PhotovoltaicSummaryResponse } from '../../lib/dashboard/photovoltaic-contracts'
import { baselineUnavailableMessage, parsePhotovoltaicSummary } from '../../lib/dashboard/photovoltaic-contracts'
import { SectionTitle } from '../../components/SectionTitle'
import { EmptyState } from '../../components/EmptyState'
import { MetricCardSkeletonGrid } from '../../components/MetricCardSkeletonGrid'
import { MonthlyProductionSection } from '../../components/MonthlyProductionSection'
import { ProductionHistorySection, useProductionPeriodPreference } from '../../components/ProductionHistorySection'
import { RefreshBar } from '../../components/RefreshBar'
import { RetryableError } from '../../components/RetryableError'
import { PageHeader } from '../../components/PageHeader'
import { EnergyDestinationSection } from '../../components/EnergyDestinationSection'
import { ENERGY_SECTION_TABS } from '../../routes'
import { EnergyKpiStrip, type EnergyCycle } from '../../components/energy/EnergyKpiStrip'
import type { KpiSource } from '../../components/kpi/generationTiles'
import { MethodologyLink } from '../../components/MethodologyLink'

// Comparação com o esperado em chunk próprio: no primeiro ano da usina (sem
// referência) não aparece, então não precisa ser baixada (ADR-083, etapa 3).
const ExpectedComparisonSection = lazy(() =>
  import('../../components/ExpectedComparisonSection').then((module) => ({
    default: module.ExpectedComparisonSection,
  })),
)

// Curva do dia em chunk próprio (item 3 das melhorias): o gráfico levaria o
// módulo Energia acima do teto de 15 kB do orçamento de bundle.
// Diário de manutenção (ADR-112): formulário e lista, carregados à parte para
// não pesar no primeiro desenho da página.
const MaintenanceLogSection = lazy(() =>
  import('./MaintenanceLogSection').then((module) => ({ default: module.MaintenanceLogSection })),
)
const DayCurveSection = lazy(() =>
  import('../../components/DayCurveSection').then((module) => ({ default: module.DayCurveSection })),
)

// Usado quando `/photovoltaic/summary` falha (rede ou erro de servidor, não
// 401): garante um `expectedProduction.available: false` explícito para
// `ProductionHistorySection` em vez de deixar a seção carregando
// indefinidamente. Cópia local da mesma função em `DashboardPage.tsx`/
// `TechnicalPage.tsx` — cada módulo tem sua própria instância de
// `usePlantResource` (ADR-072, Decisão 3: fronteira de fetch por módulo, sem
// estado compartilhado entre módulos). Aqui, diferente do Técnico, só
// `expectedProduction` é consumido — o restante do resumo (performance/
// baseline/losses) pertence ao módulo Técnico.
function fallbackPvSummary(plantId: string): PhotovoltaicSummaryResponse {
  return {
    plant_id: plantId,
    performance: null,
    performance_unavailable_reason: 'NO_PERFORMANCE_RESULTS',
    baseline: null,
    baseline_unavailable_reason: 'NO_PERFORMANCE_HISTORY',
    reference_complete_on: null,
    losses: null,
    losses_unavailable_reason: 'NO_LOSS_ASSESSMENTS',
    expectedProduction: { available: false, reason: 'NO_PERFORMANCE_HISTORY', referenceCompleteOn: null },
  }
}


// Módulo Produção (ADR-072, Etapa 4) — três recursos (ver ADR seção 2):
// `anomalies` (`/energy/anomalies/latest`), `pvSummary`
// (`/photovoltaic/summary`, usado só para `expectedProduction`) e
// `monthlyHistory` (`/reports/monthly/history`). Renderiza
// `MonthlyProductionSection` + `ProductionHistorySection` +
// `LatestDailyProductionCard`, na mesma composição/ordem que tinham em
// `DashboardPage.tsx` antes desta etapa.
export function ProductionPage() {
  const { plantId, plants, loading: plantsLoading, error: plantsError, reload: reloadPlants } = usePlant()
  // `document.title`/foco por rota (ADR-072, Etapa 6) — ver `useModuleTitle`.
  // Chamado antes de qualquer `return` condicional abaixo (regra dos hooks).
  const headingRef = useModuleTitle('Energia')
  // Um período (7/30/90 dias) para o gráfico do topo e para a leitura do
  // período mais abaixo — os dois mostram sempre o mesmo recorte.
  const [periodDays, setPeriodDays] = useProductionPeriodPreference()

  // `null` (`.data`) = ainda carregando `/energy/anomalies/latest`. Contrato
  // 200 sempre (campos por dia `null` sem expectativa) — este recurso NÃO
  // depende de `pvSummaryResource` abaixo: é buscado assim que há `plantId`,
  // independente do baseline sazonal já existir (ver usina com produção real
  // mas sem baseline — o card de histórico não pode ficar preso esperando um
  // dado que talvez nunca chegue). `classifyError` reusa
  // `classifyAnomalyErrorStatus` (já testado isoladamente em
  // `contracts.test.ts`): 404 vira `'NOT_FOUND'`, 5xx vira `'SERVER_ERROR'`, e
  // 401 já volta `null` de dentro da própria função — falha silenciosa, mesma
  // política de antes (`apiFetch` já tentou refresh; se falhou, o usuário
  // está sendo deslogado, não há nada a comunicar aqui). Falha de rede/
  // contrato (`kind !== 'http'`) cai no mesmo `'SERVER_ERROR'`, mesma
  // categoria de "algo quebrou" que um 5xx no comportamento anterior.
  // Ciclo da última fatura: para onde foi a energia (casa × rede). Veio da
  // antiga Visão Geral (ADR-083): é pergunta de energia, não de situação.
  const executive = usePlantResource<ReturnType<typeof parseExecutiveDashboard>, string>({
    plantId,
    fetcher: fetchExecutiveDashboard,
    parse: parseExecutiveDashboard,
    classifyError: (failure) => classifyExecutiveFailure(failure, 'Erro ao buscar o ciclo da fatura.'),
  })
  const anomalies = usePlantResource<AnomalyDashboardResponse, AnomalyFetchError>({
    plantId,
    fetcher: fetchAnomalyHistory,
    parse: parseAnomalyDashboard,
    classifyError: (failure) =>
      failure.kind === 'http' ? classifyAnomalyErrorStatus(failure.status) : 'SERVER_ERROR',
  })
  // Adapta o resultado de `usePlantResource` de volta ao shape
  // `AnomalyFetchState` que `ProductionHistorySection`/
  // `LatestDailyProductionCard` já esperam — o contrato de prop desses dois
  // componentes (e seus testes) não muda nesta etapa.
  const anomalyState: AnomalyFetchState = {
    data: anomalies.data,
    loading: anomalies.status === 'loading',
    error: anomalies.error,
  }
  // `null` (`.data`) = ainda carregando `/photovoltaic/summary`. `errorMessage`
  // aqui só alimenta o `console.error` do hook: esta seção nunca expõe o erro
  // na tela — em caso de falha, a derivação de `pvSummary`/`expectedProduction`
  // logo abaixo das guardas de render cai em `fallbackPvSummary`, que já traz
  // um motivo de indisponibilidade explícito.
  const pvSummaryResource = usePlantResource({
    plantId,
    fetcher: fetchPhotovoltaicSummary,
    parse: parsePhotovoltaicSummary,
    errorMessage: 'Erro ao buscar resumo fotovoltaico.',
  })
  // `null` (`.data`) = ainda carregando `/reports/monthly/history` (histórico
  // de produção por ciclo de faturamento). `fetcher` precisa de um wrapper
  // porque `fetchMonthlyProductionHistory` recebe `limit` como segundo
  // parâmetro, que a assinatura de `usePlantResource.fetcher` não conhece.
  const monthlyHistory = usePlantResource({
    plantId,
    fetcher: (id: string) => fetchMonthlyProductionHistory(id, 12),
    parse: parseMonthlyProductionHistory,
    errorMessage: 'Erro ao buscar histórico de produção.',
  })
  // Diário de manutenção (ADR-107/112): marca as limpezas e visitas no gráfico
  // e alimenta a seção "Diário de manutenção". No gráfico, uma falha não
  // aparece (ele segue sem os marcadores); a seção mostra o erro com retry.
  const maintenance = usePlantResource({
    plantId,
    fetcher: fetchMaintenanceEvents,
    parse: parseMaintenanceEvents,
    errorMessage: 'Erro ao buscar o diário de manutenção.',
  })
  // Curva do dia: sem dia escolhido, o backend manda o mais recente. Trocar o
  // dia guarda a escolha (presa à usina) e pede de novo; ao trocar de usina a
  // escolha anterior deixa de valer e volta o dia mais recente.
  const [curveChoice, setCurveChoice] = useState<{ plant: string; day: string } | null>(null)
  const curveDay = curveChoice && curveChoice.plant === plantId ? curveChoice.day : null
  const dayCurve = usePlantResource({
    plantId,
    fetcher: (id: string) => fetchDayCurve(id, curveDay),
    parse: parseDayCurve,
    errorMessage: 'Não foi possível ler a curva do dia.',
  })

  // Refetch único para os 3 recursos deste módulo — usado pelo botão
  // "Atualizar" (`RefreshBar`). Erros de cada recurso continuam isolados por
  // seção (ver `monthlyHistory.error`/`RetryableError` de anomalias abaixo) —
  // este botão só força uma nova tentativa dos 3 ao mesmo tempo.
  const refreshAll = () => {
    executive.refetch()
    anomalies.refetch()
    pvSummaryResource.refetch()
    monthlyHistory.refetch()
    maintenance.refetch()
    dayCurve.refetch()
  }
  // Combinado dos 3 recursos — usado pelo `disabled`/texto "Atualizando..."
  // do `RefreshBar`.
  const loading =
    executive.status === 'loading' ||
    anomalies.status === 'loading' ||
    pvSummaryResource.status === 'loading' ||
    monthlyHistory.status === 'loading'

  // Faixa de indicadores (padrão de painel 2026-12): geração e comparação com
  // o esperado sobre exatamente as leituras que o gráfico mostra no período
  // escolhido (`latestProductionDays`, o mesmo recorte de
  // `ProductionHistorySection`), para os números baterem com o gráfico.
  const daily = anomalies.data?.daily ?? null
  const generationSummary = useMemo(() => {
    if (!daily) return null
    return summarizeGeneration(generationDaysFromPoints(latestProductionDays(daily, periodDays)))
  }, [daily, periodDays])

  // Enquanto a lista de usinas (`PlantContext`) ainda carrega, nenhuma
  // requisição deste módulo foi disparada — mesmo esqueleto de carregamento
  // usado por `DashboardPage`/`FinancialPage`/`TechnicalPage` para o mesmo
  // estado.
  if (plantsLoading) {
    return <MetricCardSkeletonGrid />
  }

  // Falha ao carregar `/plants`: sem usina resolvida, não há como buscar dado
  // nenhum deste módulo.
  if (plantsError) {
    return (
      <RetryableError
        message={plantsError}
        onRetry={reloadPlants}
        className="mb-6"
      />
    )
  }

  // Organização sem nenhuma usina cadastrada (`count == 0`, ADR-069, seção 7):
  // estado vazio explícito, zero chamadas de dados disparadas.
  if (!plantId || plants.length === 0) {
    return (
      <EmptyState
        eyebrow="Configuração inicial"
        title="Nenhuma usina cadastrada"
        description="Nenhuma usina cadastrada para esta conta ainda. Quando uma usina for vinculada, histórico, desvios e produção esperada aparecerão aqui."
        tone="brand"
      />
    )
  }

  // A partir daqui `plantId` está estreitado para `string` pelas guardas
  // acima. Cai no fallback só quando `pvSummaryResource.status === 'error'`:
  // enquanto `'loading'` (inclusive num refetch da MESMA usina, que preserva
  // o `data` anterior em vez de zerar — ver `usePlantResource`), `pvSummary`
  // reflete o `data` já resolvido ou `null` enquanto a primeira resposta
  // ainda não chegou, nunca o fallback prematuramente.
  const pvSummary = pvSummaryResource.status === 'error' ? fallbackPvSummary(plantId) : pvSummaryResource.data
  const expectedProduction = pvSummary?.expectedProduction ?? null

  // Comparação com o esperado (ADR-083, etapa 3). No primeiro ano da usina não
  // há referência: em vez de "—"/"Baseline indisponível" em seis lugares, um
  // aviso único diz quando ela começa, e os blocos que só existem contra o
  // esperado (régua do último dia, desvio, sequência, diagnóstico, episódios)
  // ficam de fora. Com erro no resumo FV, nada é afirmado sobre a referência.
  const hasBaseline = anomalies.data != null && anomalies.data.expected_unavailable_reason == null
  const baselineNotice =
    pvSummaryResource.status === 'success' && expectedProduction && !expectedProduction.available
      ? baselineUnavailableMessage(expectedProduction.reason, expectedProduction.referenceCompleteOn)
      : null

  const generationSource: KpiSource<NonNullable<typeof generationSummary>> = generationSummary
    ? { state: 'ready', data: generationSummary }
    : anomalies.error === 'NOT_FOUND'
      ? { state: 'unavailable', text: 'Sem leitura nos últimos 90 dias' }
      : anomalies.error
        ? { state: 'unavailable', text: 'Não foi possível ler agora' }
        : { state: 'loading' }
  const cycleSource: KpiSource<EnergyCycle> = executive.data
    ? {
        state: 'ready',
        data: {
          indicators: executive.data.current_cycle.indicators,
          quality: executive.data.current_cycle.quality,
          cycleLabel: formatCycleLabel(executive.data.current_cycle.reference_month),
        },
      }
    : executive.error === NO_CYCLE
      ? { state: 'unavailable', text: 'Aparece depois da primeira fatura' }
      : executive.error
        ? { state: 'unavailable', text: 'Não foi possível ler agora' }
        : { state: 'loading' }

  return (
    <>
      <PageHeader
        eyebrow="Sua usina"
        title="Energia"
        description="Quanto a usina gerou e para onde foi."
        headingRef={headingRef}
        actions={<RefreshBar onRefresh={refreshAll} loading={loading} className="mb-0 lg:justify-self-end" />}
        tabs={ENERGY_SECTION_TABS}
      />

      {baselineNotice && !hasBaseline && (
        <p
          role="note"
          className="mb-6 rounded-2xl border border-[var(--color-border)] bg-[var(--color-brand-primary-light)] px-4 py-3 text-sm leading-6 text-[var(--color-text-primary)]"
        >
          {baselineNotice}
        </p>
      )}

      <div className="mb-6">
        <EnergyKpiStrip generation={generationSource} periodDays={periodDays} cycle={cycleSource} />
      </div>

      {/* O mais importante primeiro: placas × distribuidora no período de cada
          fatura, com "para onde foi a energia" ao lado (desktop). Depois, o
          dia a dia. */}
      <div className={`mb-6 grid gap-6 ${executive.data ? 'lg:grid-cols-3' : ''}`}>
        <section className={`min-w-0 ${executive.data ? 'lg:col-span-2' : ''}`}>
          <SectionTitle as="h2">Placas × distribuidora, ciclo a ciclo</SectionTitle>
          {monthlyHistory.error ? (
            <RetryableError message={monthlyHistory.error} onRetry={monthlyHistory.refetch} />
          ) : (
            <MonthlyProductionSection history={monthlyHistory.data} plantId={plantId} />
          )}
        </section>

        {executive.data && (
          <EnergyDestinationSection
            indicators={executive.data.current_cycle.indicators}
            quality={executive.data.current_cycle.quality}
            referenceMonth={executive.data.current_cycle.reference_month}
            className="min-w-0"
          />
        )}
      </div>

      <section className="mb-6">
        <SectionTitle as="h2">Histórico de produção</SectionTitle>
        <ProductionHistorySection
          layout="chart"
          anomalyState={anomalyState}
          expectedProduction={expectedProduction}
          onRetry={anomalies.refetch}
          periodDays={periodDays}
          onPeriodChange={setPeriodDays}
          maintenance={maintenance.data}
        />
      </section>

      <section className="mb-6">
        <ProductionHistorySection
          layout="details"
          detailsHeading="Leitura do período"
          anomalyState={anomalyState}
          expectedProduction={expectedProduction}
          onRetry={anomalies.refetch}
          periodDays={periodDays}
          onPeriodChange={setPeriodDays}
        />
      </section>

      <section className="mb-6">
        <SectionTitle as="h2">Curva do dia</SectionTitle>
        <Suspense fallback={<div className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]" aria-hidden="true" />}>
          <DayCurveSection
            curve={dayCurve.data}
            loading={dayCurve.status === 'loading'}
            error={dayCurve.error}
            onRetry={dayCurve.refetch}
            onSelectDate={(date) => {
              setCurveChoice({ plant: plantId, day: date })
              dayCurve.refetch()
            }}
          />
        </Suspense>
      </section>

      <section id="diario-manutencao" aria-labelledby="diario-manutencao-heading" className="mb-6 scroll-mt-24">
        <SectionTitle as="h2" id="diario-manutencao-heading">
          Diário de manutenção
        </SectionTitle>
        <Suspense fallback={<div className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]" aria-hidden="true" />}>
          <MaintenanceLogSection
            key={plantId}
            plantId={plantId}
            data={maintenance.data}
            loading={maintenance.status === 'loading'}
            error={maintenance.error}
            onRetry={maintenance.refetch}
            onChanged={maintenance.refetch}
          />
        </Suspense>
      </section>

      {hasBaseline && (
        <Suspense fallback={<div className="mb-6 h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]" aria-hidden="true" />}>
          <ExpectedComparisonSection
            anomalyState={anomalyState}
            expectedProduction={expectedProduction}
            onRetry={anomalies.refetch}
          />
        </Suspense>
      )}

      <MethodologyLink subtitle="Placas × distribuidora e a conferência dos créditos" />
    </>
  )
}
