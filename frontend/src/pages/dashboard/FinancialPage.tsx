import { lazy, Suspense, useEffect, useState } from 'react'
import { useLocation } from 'react-router'
import { fetchExecutiveDashboard, fetchFinancialReturn, fetchInvestorPanel } from '../../lib/api'
import { usePlant } from '../../contexts/PlantContext'
import { usePlantResource } from '../../hooks/usePlantResource'
import { useModuleTitle } from '../../hooks/useModuleTitle'
import { NO_CYCLE, classifyExecutiveFailure, parseExecutiveDashboard } from '../../lib/dashboard/contracts'
import { parseFinancialReturn } from '../../lib/dashboard/financial-return-contracts'
import { parseInvestorPanel } from '../../lib/dashboard/investor-contracts'
import { CycleLedgerSection } from '../../components/CycleLedgerSection'
import { FinancialSection } from '../../components/FinancialSection'
import { EmptyState } from '../../components/EmptyState'
import { MetricCardSkeletonGrid } from '../../components/MetricCardSkeletonGrid'
import { RefreshBar } from '../../components/RefreshBar'
import { RetryableError } from '../../components/RetryableError'
import { PageHeader } from '../../components/PageHeader'
import { MoneyKpiStrip, type MoneyCycle } from '../../components/money/MoneyKpiStrip'
import type { KpiSource } from '../../components/kpi/generationTiles'
import type { FinancialReturnResponse } from '../../lib/dashboard/financial-return-contracts'
import { MONEY_SECTION_TABS } from '../../routes'
import { formatCycleLabel } from '../../lib/format'

// Painel do investidor sob demanda: chunk próprio (gráfico de patrimônio +
// premissas), para não estourar o teto de 15 kB do módulo Financeiro.
// Faturas (importação em lote, confirmação, meses a recalcular) também em
// chunk próprio: o módulo já estava no teto de 15 kB.
const BillsSection = lazy(() =>
  import('../../components/BillsSection').then((module) => ({ default: module.BillsSection })),
)

const InvestorPanelSection = lazy(() =>
  import('../../components/InvestorPanelSection').then((module) => ({
    default: module.InvestorPanelSection,
  })),
)

// "Vale a pena ampliar?" (ADR-089): chunk próprio, com a própria leitura de
// `/energy/expansion/latest` — o módulo Financeiro está no teto de tamanho.
const ExpansionSection = lazy(() =>
  import('../../components/ExpansionSection').then((module) => ({ default: module.ExpansionSection })),
)

// Próxima fatura (INT-014, ADR-104): chunk próprio, com a própria leitura de
// `/energy/forecast/latest`, pelo mesmo motivo da ampliação.
const NextBillForecastSection = lazy(() =>
  import('../../components/NextBillForecastSection').then((module) => ({
    default: module.NextBillForecastSection,
  })),
)

// Aba Dinheiro (ADR-072, Etapa 3; reorganizada no ADR-083, etapa 2). Recursos:
// `executive` (conta do ciclo, tarifas, créditos — `current_cycle.indicators` e
// `reference_month`, que nomeia o ciclo dos números exibidos, achado F1),
// `financialReturn` (ROI/payback), `investor` (usina × CDI) e, dentro de
// `BillsSection`, faturas pendentes e meses a recalcular.
export function FinancialPage() {
  const { plantId, plants, loading: plantsLoading, error: plantsError, reload: reloadPlants } = usePlant()
  // `document.title`/foco por rota (ADR-072, Etapa 6) — ver `useModuleTitle`.
  // Chamado antes de qualquer `return` condicional abaixo (regra dos hooks).
  const headingRef = useModuleTitle('Dinheiro')

  // 404 "confirmed bill not found for plant" = usina sem fatura confirmada:
  // estado vazio esperado (primeiro passo), não erro. Outros 404 (usina não
  // encontrada), 5xx, rede e contrato continuam sendo erro com nova tentativa.
  const executive = usePlantResource<ReturnType<typeof parseExecutiveDashboard>, string>({
    plantId,
    fetcher: fetchExecutiveDashboard,
    parse: parseExecutiveDashboard,
    classifyError: (failure) => classifyExecutiveFailure(failure, 'Erro ao buscar dados.'),
  })
  // `null` (`.data`) = ainda carregando `/energy/financial-return/latest`
  // (ADR-067). Erro de rede/servidor fica em `financialReturn.error`, tratado
  // por `FinancialSection` (RetryableError substitui o card de retorno do
  // investimento) — não duplicado aqui.
  const financialReturn = usePlantResource({
    plantId,
    fetcher: fetchFinancialReturn,
    parse: parseFinancialReturn,
    errorMessage: 'Erro ao buscar retorno do investimento.',
  })

  // Painel do investidor (ADR-079): usina × CDI líquido, realizado e projeção.
  const investor = usePlantResource({
    plantId,
    fetcher: fetchInvestorPanel,
    parse: parseInvestorPanel,
    errorMessage: 'Erro ao buscar a comparação com o CDI.',
  })

  // Refetch único para os 2 recursos deste módulo — usado pelo botão
  // "Atualizar" (`RefreshBar`). O erro do recurso executivo continua com seu
  // próprio retry no banner global (`RetryableError` abaixo); este botão só
  // força uma nova tentativa dos 2 recursos ao mesmo tempo.
  // A análise de ampliação (ADR-089) faz a própria leitura dentro do chunk
  // dela; este contador pede uma nova leitura quando o módulo atualiza (botão
  // "Atualizar" ou fatura confirmada/completada).
  const [expansionRefresh, setExpansionRefresh] = useState(0)
  const refreshAll = () => {
    executive.refetch()
    financialReturn.refetch()
    investor.refetch()
    setExpansionRefresh((value) => value + 1)
  }
  // Combinado dos 2 recursos — usado pelo `disabled`/texto "Atualizando..."
  // do `RefreshBar`.
  const loading =
    executive.status === 'loading' || financialReturn.status === 'loading' || investor.status === 'loading'

  // Enquanto a lista de usinas (`PlantContext`) ainda carrega, nenhuma
  // requisição deste módulo foi disparada — mesmo esqueleto de carregamento
  // usado por `DashboardPage`/`TechnicalPage` para o mesmo estado.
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
        description="Nenhuma usina cadastrada para esta conta ainda. Quando uma usina for vinculada, economia, retorno e créditos aparecerão aqui."
        tone="brand"
      />
    )
  }

  const data = executive.data
  const indicators = data?.current_cycle.indicators

  // Fontes da faixa de indicadores (mesmo formato de Início e Energia).
  const cycleSource: KpiSource<MoneyCycle> =
    data && indicators
      ? { state: 'ready', data: { indicators, cycleLabel: formatCycleLabel(data.current_cycle.reference_month) } }
      : executive.error === NO_CYCLE
        ? { state: 'unavailable', text: 'Aparece depois da primeira fatura' }
        : executive.error
          ? { state: 'unavailable', text: 'Não carregou agora' }
          : { state: 'loading' }
  const returnSource: KpiSource<FinancialReturnResponse> = financialReturn.data
    ? { state: 'ready', data: financialReturn.data }
    : financialReturn.error
      ? { state: 'unavailable', text: 'Não carregou agora' }
      : { state: 'loading' }
  // Sem valor investido o retorno não aparece; a previsão da próxima fatura
  // ocupa então a linha toda em vez de deixar um vão ao lado.
  const returnShown = financialReturn.data?.unavailable_reason !== 'INVESTMENT_NOT_REGISTERED'

  return (
    <>
      {/* `<h1>` próprio do módulo (ADR-072, Etapa 6) — ver o mesmo comentário
          em `OverviewPage.tsx`. Sempre visível (inclusive durante erro/
          carregamento do recurso executivo), igual aos outros 3 módulos. */}
      <PageHeader
        eyebrow="Sua usina"
        title="Dinheiro"
        description="Quanto a usina já devolveu e quanto rende."
        headingRef={headingRef}
        actions={<RefreshBar onRefresh={refreshAll} loading={loading} className="mb-0 lg:justify-self-end" />}
        tabs={MONEY_SECTION_TABS}
      />
      {executive.error === NO_CYCLE && (
        <EmptyState
          title="Sua conta aparece depois da primeira fatura"
          description="Importe a fatura da distribuidora em PDF e confira os valores. Com a primeira fatura confirmada, o MPlacas mostra quanto você economizou no ciclo."
          tone="brand"
          className="mb-6"
          action={
            // Âncora comum: a rolagem até `#faturas` é nativa do navegador.
            <a
              href="#faturas"
              className="inline-flex min-h-[44px] items-center rounded-lg bg-[var(--color-brand-primary)] px-4 text-sm font-semibold text-[var(--color-on-brand)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)] focus-visible:ring-offset-2"
            >
              Importar uma fatura
            </a>
          }
        />
      )}
      {executive.error && executive.error !== NO_CYCLE && (
        <RetryableError
          message={executive.error}
          onRetry={executive.refetch}
          className="mb-6"
        />
      )}

      {/* Faixa de indicadores no topo (padrão de painel 2026-12, regra 3):
          a resposta de "quanto ganhei?" antes de qualquer detalhe. Com erro
          do executivo, cada cartão diz por que está sem número. */}
      {executive.error !== NO_CYCLE && <MoneyKpiStrip cycle={cycleSource} financialReturn={returnSource} />}

      {data && indicators && (
        // Grade de 12 colunas (regra 4): conta com e sem a usina (8) com o
        // detalhe da fatura ao lado (4); retorno do investimento (7) com a
        // próxima fatura ao lado (5); Usina × CDI e ampliação em linha cheia.
        <div className="mt-6 grid grid-cols-1 items-start gap-4 md:grid-cols-6 lg:grid-cols-12 lg:gap-6">
          <FinancialSection
            indicators={indicators}
            referenceMonth={data.current_cycle.reference_month}
            financialReturn={financialReturn}
          />
          <Suspense
            fallback={
              <div
                className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] md:col-span-6 lg:col-span-12"
                aria-hidden="true"
              />
            }
          >
            <NextBillForecastSection
              plantId={plantId}
              refreshKey={expansionRefresh}
              className={returnShown ? 'md:col-span-6 lg:col-span-5' : 'md:col-span-6 lg:col-span-12'}
            />
          </Suspense>
          <Suspense
            fallback={
              <div
                className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] md:col-span-6 lg:col-span-12"
                aria-hidden="true"
              />
            }
          >
            <InvestorPanelSection panel={investor.data} error={investor.error} onRetry={investor.refetch} />
          </Suspense>
          <Suspense
            fallback={
              <div
                className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] md:col-span-6 lg:col-span-12"
                aria-hidden="true"
              />
            }
          >
            <ExpansionSection plantId={plantId} refreshKey={expansionRefresh} />
          </Suspense>
        </div>
      )}

      {/* Conta ciclo a ciclo fora do bloco do executivo: não depende dele e o
          estado vazio ("nenhuma fatura") precisa aparecer mesmo sem ciclo.
          Vai no próprio módulo (não em chunk à parte): o módulo tem folga e um
          chunk novo cairia na soma "demais chunks", que já está no teto. */}
      <div className="mt-6">
        <CycleLedgerSection plantId={plantId} refreshKey={expansionRefresh} />
      </div>

      {/* Faturas sempre no fim e num ÚNICO ponto de montagem (ADR-083, etapa
          2). Mudar de lugar conforme o executivo carregava remontava a seção
          e apagava o retorno da importação, a lista de PDFs recusados e o
          foco (revisão da etapa 2). Usina sem ciclo não perde nada: acima
          delas só há o cabeçalho e o aviso do executivo. Fora do bloco do
          executivo, continuam disponíveis quando ele falha. */}
      <div id="faturas" className="mt-6 scroll-mt-4">
        <Suspense
          fallback={<div className="mb-6 h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]" aria-hidden="true" />}
        >
          <BillsSection plantId={plantId} onConfirmed={refreshAll} />
          <ScrollToBillsOnce />
        </Suspense>
      </div>
    </>
  )
}

// "Conferir faturas" no Início leva a `/dashboard/dinheiro#faturas`; o
// roteador não rola até a âncora sozinho. Montado junto de `BillsSection`
// (mesmo Suspense), rola UMA vez, quando as faturas já existem na tela — um
// "Atualizar" depois não puxa o usuário de volta para elas.
function ScrollToBillsOnce() {
  const location = useLocation()
  useEffect(() => {
    if (location.hash === '#faturas') {
      document.getElementById('faturas')?.scrollIntoView?.({ block: 'start' })
    }
    // Só na montagem: a rolagem é da chegada pelo link, não de cada render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  return null
}
