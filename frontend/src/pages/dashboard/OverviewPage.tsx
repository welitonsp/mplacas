import { useMemo, useRef } from 'react'
import {
  fetchAnomalyHistory,
  fetchExecutiveDashboard,
  fetchFinancialReturn,
  fetchMonthlyProductionHistory,
  fetchPlantSetup,
} from '../../lib/api'
import { usePlant } from '../../contexts/PlantContext'
import { usePlantResource } from '../../hooks/usePlantResource'
import type { AnomalyDashboardResponse, AnomalyFetchError } from '../../lib/dashboard/contracts'
import { NO_CYCLE, classifyExecutiveFailure } from '../../lib/dashboard/contracts'
import {
  classifyAnomalyErrorStatus,
  combineDiagnostics,
  latestNonNullProductionDate,
  parseAnomalyDashboard,
  parseExecutiveDashboard,
} from '../../lib/dashboard/contracts'
import { parseFinancialReturn } from '../../lib/dashboard/financial-return-contracts'
import { parseHomeCycles } from '../../lib/dashboard/home-cycles-contract'
import { parsePlantSetup } from '../../lib/dashboard/plant-setup-contracts'
import {
  buildCalmNote,
  buildHomeStatus,
  buildHomeTodos,
  buildGenerationWindow,
  buildUnavailableHomeStatus,
  summarizeGeneration,
} from '../../lib/dashboard/home'
import { formatCycleLabel } from '../../lib/format'
import { useModuleTitle } from '../../hooks/useModuleTitle'
import { TrendCard } from '../../components/TrendCard'
import { hasIncompleteDailyProduction } from '../../components/EnergyProductionSection'
import { DiagnosticsCard } from '../../components/DiagnosticsCard'
import { EmptyState } from '../../components/EmptyState'
import { MetricCardSkeletonGrid } from '../../components/MetricCardSkeletonGrid'
import { RefreshBar } from '../../components/RefreshBar'
import { RetryableError } from '../../components/RetryableError'
import { PageHeader } from '../../components/PageHeader'
import { HomeStatusCard } from '../../components/home/HomeStatusCard'
import { HomeBillCard } from '../../components/home/HomeBillCard'
import { HomeGenerationCard } from '../../components/home/HomeGenerationCard'
import { HomeKpiStrip, type KpiSource } from '../../components/home/HomeKpiStrip'
import { HomeTodoList } from '../../components/home/HomeTodoList'
import { HomeHistoryImport } from '../../components/home/HomeHistoryImport'
import { useMe } from '../../contexts/MeContext'
import { Link } from 'react-router'
import { DASHBOARD_FINANCIAL_PATH } from '../../routes'

// Aba Início (ADR-083; layout no padrão de painel 2026-12) — responde "está
// tudo bem?" de relance:
// 1. uma frase de situação (telemetria recente + gatilho de produção);
// 2. a faixa de indicadores: economia do ciclo, geração de 30 dias, geração
//    comparada ao esperado e quanto do investimento já voltou;
// 3. o gráfico de geração dos últimos 30 dias, ao lado de "Precisa de você"
//    (só tarefas com ação concreta);
// 4. a conta de luz do ciclo e os diagnósticos do ciclo, VISÍVEIS — nada de
//    seção recolhida para abrir (a lista crítica nunca fica escondida, skill
//    `information-architecture`).
// O fluxo de energia, o desempenho e a decisão financeira moram nas abas
// Energia e Dinheiro.
//
// Cinco recursos, todos de leitura: executivo, produção diária, retorno do
// investimento, cadastro da usina (para tarefas pendentes) e os 2 últimos
// ciclos do histórico mensal (créditos e lembrete de fatura). Falha dos três
// últimos não derruba a tela: o cartão correspondente só omite a parte.

export function OverviewPage() {
  const { plantId, plants, loading: plantsLoading, error: plantsError, reload: reloadPlants } = usePlant()
  // `document.title`/foco por rota (ADR-072, Etapa 6) — ver `useModuleTitle`.
  // Chamado antes de qualquer `return` condicional abaixo (regra dos hooks).
  const headingRef = useModuleTitle('Início')

  const { me } = useMe()
  // 404 do executivo = ainda não há ciclo de fatura (usina recém-conectada):
  // é um estado vazio esperado, não um erro para "tentar de novo".
  const executive = usePlantResource<ReturnType<typeof parseExecutiveDashboard>, string>({
    plantId,
    fetcher: fetchExecutiveDashboard,
    parse: parseExecutiveDashboard,
    classifyError: (failure) => classifyExecutiveFailure(failure, 'Erro ao buscar dados.'),
  })
  const anomalies = usePlantResource<AnomalyDashboardResponse, AnomalyFetchError>({
    plantId,
    fetcher: fetchAnomalyHistory,
    parse: parseAnomalyDashboard,
    classifyError: (failure) =>
      failure.kind === 'http' ? classifyAnomalyErrorStatus(failure.status) : 'SERVER_ERROR',
  })
  const financialReturn = usePlantResource({
    plantId,
    fetcher: fetchFinancialReturn,
    parse: parseFinancialReturn,
    errorMessage: 'Erro ao buscar retorno do investimento.',
  })
  const setup = usePlantResource({
    plantId,
    fetcher: fetchPlantSetup,
    parse: parsePlantSetup,
    errorMessage: 'Erro ao buscar o cadastro da usina.',
  })

  // Só os 2 ciclos mais recentes (créditos não explicados e lembrete da próxima
  // fatura). Extra e opcional: falha ou demora não afeta o resto da tela nem
  // gera tarefa nem banner de erro, e fica fora de `loading` para não segurar o
  // botão Atualizar. Toda falha vira o estado definido 'unavailable' (nunca
  // fica "carregando" para sempre): a lista não afirma "Nada pendente." sem
  // ter conferido os créditos.
  const recentCycles = usePlantResource<ReturnType<typeof parseHomeCycles>, 'unavailable'>({
    plantId,
    fetcher: (id: string) => fetchMonthlyProductionHistory(id, 2),
    parse: parseHomeCycles,
    classifyError: () => 'unavailable',
  })

  const refreshAll = () => {
    recentCycles.refetch()
    executive.refetch()
    anomalies.refetch()
    financialReturn.refetch()
    setup.refetch()
  }
  const loading = [executive, anomalies, financialReturn, setup].some((resource) => resource.status === 'loading')

  const data = executive.data
  const daily = anomalies.data?.daily ?? null
  const latestDataDate = daily ? latestNonNullProductionDate(daily) : null
  const diagnostics = useMemo(() => (data ? combineDiagnostics(data) : []), [data])
  // Histórico diário com erro (inclusive 404: nenhuma produção em 90 dias)
  // vira uma frase de situação explícita — nunca some em silêncio.
  const status = daily
    ? buildHomeStatus({ daily, latestDataDate, today: new Date() })
    : anomalies.error
      ? buildUnavailableHomeStatus(anomalies.error)
      : null
  const generationWindow = useMemo(
    () => (daily ? buildGenerationWindow(daily, latestDataDate) : []),
    [daily, latestDataDate],
  )
  const generationSummary = useMemo(() => summarizeGeneration(generationWindow), [generationWindow])
  const todos = buildHomeTodos({
    setup: setup.data,
    diagnostics,
    recentCycles: recentCycles.data,
    today: new Date(),
  })
  const setupStatus = setup.data ? 'ready' : setup.error ? 'error' : 'loading'
  const historyStatus = recentCycles.data ? 'ready' : recentCycles.error ? 'unavailable' : 'loading'

  // A tarefa de diagnóstico crítico leva à lista completa, visível mais
  // abaixo: rola até ela e move o foco para o título (teclado e leitor de
  // tela chegam junto).
  const diagnosticsRef = useRef<HTMLHeadingElement>(null)
  const openDiagnostics = () => {
    const heading = diagnosticsRef.current
    if (!heading) return
    heading.scrollIntoView?.({ block: 'start' })
    heading.focus()
  }

  const cycleLabel = data ? formatCycleLabel(data.current_cycle.reference_month) : null

  // Fonte de cada indicador da faixa do topo, com o estado explícito.
  const savingsSource: KpiSource<{ indicators: NonNullable<typeof data>['current_cycle']['indicators']; cycleLabel: string; partial: boolean }> =
    data && cycleLabel
      ? {
          state: 'ready',
          data: {
            indicators: data.current_cycle.indicators,
            cycleLabel,
            partial: hasIncompleteDailyProduction(data.current_cycle.quality),
          },
        }
      : executive.error === NO_CYCLE
        ? { state: 'unavailable', text: 'Aparece depois da primeira fatura' }
        : executive.error
          ? { state: 'unavailable', text: 'Não foi possível ler agora' }
          : { state: 'loading' }
  const generationSource: KpiSource<typeof generationSummary> = daily
    ? { state: 'ready', data: generationSummary }
    : anomalies.error === 'NOT_FOUND'
      ? { state: 'unavailable', text: 'Sem leitura nos últimos 90 dias' }
      : anomalies.error
        ? { state: 'unavailable', text: 'Não foi possível ler agora' }
        : { state: 'loading' }
  const returnSource: KpiSource<NonNullable<typeof financialReturn.data>> = financialReturn.data
    ? { state: 'ready', data: financialReturn.data }
    : financialReturn.error
      ? { state: 'unavailable', text: 'Não foi possível ler agora' }
      : { state: 'loading' }

  if (plantsLoading) {
    return <MetricCardSkeletonGrid />
  }

  if (plantsError) {
    return <RetryableError message={plantsError} onRetry={reloadPlants} className="mb-6" />
  }

  // Organização sem nenhuma usina cadastrada (`count == 0`, ADR-069, seção 7):
  // estado vazio explícito, zero chamadas de dados disparadas.
  if (!plantId || plants.length === 0) {
    return (
      <EmptyState
        eyebrow="Configuração inicial"
        title="Nenhuma usina cadastrada"
        description="Nenhuma usina cadastrada para esta conta ainda. Assim que uma usina for vinculada, o resumo dela aparecerá aqui."
        tone="brand"
      />
    )
  }

  return (
    <>
      <PageHeader
        eyebrow="Sua usina"
        title="Início"
        description="Está tudo bem? O resumo do que importa, em uma tela."
        headingRef={headingRef}
        actions={<RefreshBar onRefresh={refreshAll} loading={loading} className="mb-0" />}
      />

      {executive.error && executive.error !== NO_CYCLE && (
        <RetryableError message={executive.error} onRetry={refreshAll} className="mb-6" />
      )}

      <div className="flex flex-col gap-4 sm:gap-5">
        {status ? (
          <HomeStatusCard status={status} />
        ) : anomalies.status === 'loading' ? (
          <div className="h-[84px] animate-pulse rounded-[var(--radius-card)] bg-[var(--color-surface-sunken)]" aria-hidden="true" />
        ) : null}

        {anomalies.error === 'NOT_FOUND' && me?.role === 'ADMIN' && (
          <HomeHistoryImport
            key={plantId}
            plantId={plantId}
            onImported={() => {
              anomalies.refetch()
              executive.refetch()
            }}
          />
        )}

        {executive.error === NO_CYCLE && (
          <section
            aria-label="Economia"
            data-testid="home-no-cycle"
            className="rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-[var(--shadow-card)]"
          >
            <h2 className="font-display text-base font-semibold text-[var(--color-text-primary)]">
              A economia aparece depois da primeira fatura
            </h2>
            <p className="mt-1 text-sm text-[var(--color-text-secondary)]">
              Para calcular quanto a usina economizou, precisamos de uma conta de luz confirmada.{' '}
              <Link to={`${DASHBOARD_FINANCIAL_PATH}#faturas`} className="font-semibold text-[var(--color-brand-primary)] underline">
                Enviar a fatura em Dinheiro
              </Link>
            </p>
          </section>
        )}

        <HomeKpiStrip savings={savingsSource} generation={generationSource} financialReturn={returnSource} />

        {(daily && generationWindow.length > 0) || data || setup.data ? (
          <div className="grid items-stretch gap-4 sm:gap-5 lg:grid-cols-3">
            {daily && generationWindow.length > 0 && (
              <div className="min-w-0 lg:col-span-2">
                <HomeGenerationCard window={generationWindow} summary={generationSummary} />
              </div>
            )}
            {(data || setup.data) && (
              <div className={`min-w-0 ${daily && generationWindow.length > 0 ? '' : 'lg:col-span-3'}`}>
                <HomeTodoList
                  todos={todos}
                  setupStatus={setupStatus}
                  historyStatus={historyStatus}
                  onOpenDiagnostics={openDiagnostics}
                  calmNote={data && cycleLabel ? buildCalmNote(data.current_cycle.quality, cycleLabel) : null}
                />
              </div>
            )}
          </div>
        ) : null}

        {data && (
          <div className="grid items-start gap-4 sm:gap-5 lg:grid-cols-2">
            <HomeBillCard
              indicators={data.current_cycle.indicators}
              referenceMonth={data.current_cycle.reference_month}
              partial={hasIncompleteDailyProduction(data.current_cycle.quality)}
            />
            <section
              id="diagnosticos"
              aria-labelledby="home-diagnostics-heading"
              className="flex min-w-0 flex-col gap-5 rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-[var(--shadow-card)] sm:p-6"
            >
              <h2
                id="home-diagnostics-heading"
                ref={diagnosticsRef}
                tabIndex={-1}
                className="scroll-mt-24 rounded font-display text-lg font-semibold text-[var(--color-text-primary)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
              >
                {`Diagnósticos do ciclo ${cycleLabel}`}
              </h2>
              {(data.current_cycle.indicators.data_quality_score != null || data.current_cycle.indicators.energy_balance_consistent === false) && (
                <section aria-labelledby="home-integrity-heading" className="rounded-xl bg-[var(--color-surface-sunken)] p-4 text-sm">
                  <h3 id="home-integrity-heading" className="mb-1 font-semibold text-[var(--color-text-primary)]">
                    Integridade energética do ciclo
                  </h3>
                  <div className="flex flex-col gap-0.5 text-[var(--color-text-secondary)]">
                    <p>Qualidade dos dados: {data.current_cycle.indicators.data_quality_score ?? 'Indisponível'}/100</p>
                    {(data.current_cycle.quality.estimated_device_days ?? 0) > 0 && <p>Produção estimada por equipamento: {data.current_cycle.quality.estimated_device_kwh} kWh ({data.current_cycle.quality.estimated_device_days} dispositivo-dias).</p>}
                    {(data.current_cycle.quality.unresolved_device_days ?? 0) > 0 && <p role="status">{data.current_cycle.quality.unresolved_device_days} dispositivo-dias sem estimativa confiável.</p>}
                    <p>Indicador técnico: {data.current_cycle.indicators.technical_health_score == null ? 'Indisponível' : `${data.current_cycle.indicators.technical_health_score}/100 (heurística)`}</p>
                    {data.current_cycle.indicators.energy_balance_consistent === false && <p role="status">Balanço inconsistente — indicadores derivados não validados.</p>}
                  </div>
                </section>
              )}
              <div>
                <h3 className="mb-2 text-sm font-semibold text-[var(--color-text-primary)]">Diagnósticos</h3>
                <DiagnosticsCard diagnostics={diagnostics} plantId={plantId} />
              </div>
              {data.trend && (
                <div>
                  <h3 className="mb-2 text-sm font-semibold text-[var(--color-text-primary)]">Comparado ao ciclo anterior</h3>
                  <TrendCard trend={data.trend} />
                </div>
              )}
            </section>
          </div>
        )}
      </div>
    </>
  )
}
