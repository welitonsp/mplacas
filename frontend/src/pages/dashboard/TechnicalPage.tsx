import { lazy, Suspense } from 'react'
import { fetchDeviceDailyStatus, fetchPhotovoltaicSummary } from '../../lib/api'
import { usePlant } from '../../contexts/PlantContext'
import { usePlantResource } from '../../hooks/usePlantResource'
import { useModuleTitle } from '../../hooks/useModuleTitle'
import { ENERGY_SECTION_TABS } from '../../routes'
import { parseDeviceDailyStatus } from '../../lib/dashboard/device-contracts'
import type { PhotovoltaicLossItem, PhotovoltaicSummaryResponse } from '../../lib/dashboard/photovoltaic-contracts'
import { parsePhotovoltaicSummary, ratioToPercent } from '../../lib/dashboard/photovoltaic-contracts'
import type { Severity } from '../../lib/dashboard/contracts'
import { formatFullDate, formatNumber, toNumber } from '../../lib/format'
import {
  LOSS_CATEGORY_LABEL,
  performanceSeverity,
  lossEvidenceMeta,
} from '../../lib/dashboard/visuals'
import { DeviceStatusSection } from '../../components/DeviceStatusSection'
import { MetricCardSkeletonGrid } from '../../components/MetricCardSkeletonGrid'
import { RefreshBar } from '../../components/RefreshBar'
import { RetryableError } from '../../components/RetryableError'
import { EmptyState } from '../../components/EmptyState'
import { TechnicalPerformanceSection } from '../../components/TechnicalPerformanceSection'
import { PageHeader } from '../../components/PageHeader'
import { KpiStrip } from '../../components/KpiStrip'
import type { KpiTileProps, KpiTone } from '../../components/KpiTile'
import type { DeviceDailyStatusResponse } from '../../lib/dashboard/device-contracts'

// Precisão das estimativas (INT-014, ADR-103): chunk próprio, com a própria
// leitura de `/energy/backtest/latest`, baixado só por quem abre a aba Técnica.
const BacktestSection = lazy(() =>
  import('../../components/BacktestSection').then((module) => ({ default: module.BacktestSection })),
)

// Usado quando `/photovoltaic/summary` falha (rede ou erro de servidor, não
// 401): a seção mostra as mensagens de indisponibilidade por bloco em vez de
// ficar carregando indefinidamente. Cópia local da mesma função em
// `DashboardPage.tsx` — cada módulo tem sua própria instância de
// `usePlantResource` (ADR-072, Decisão 3: fronteira de fetch por módulo, sem
// estado compartilhado entre módulos), e `DashboardPage.tsx` ainda precisa
// da sua própria cópia para derivar `expectedProduction`, consumido por
// `ProductionHistorySection` até o módulo Produção migrar (Etapa 4).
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

function formatPercent(value: number | null, maximumFractionDigits = 0): string {
  return value === null ? '—' : `${formatNumber(value, maximumFractionDigits)}%`
}

function technicalHealthLabel(pr: number | null): string {
  if (pr === null) return 'Aguardando dados'
  const severity = performanceSeverity(pr)
  if (severity === 'success') return 'Saudável'
  if (severity === 'warning') return 'Atenção'
  return 'Crítico'
}

// Principal perda a verificar: com evidência, preferindo LIKELY e, dentro do
// mesmo nível, o maior percentual — por isso o rótulo não diz "maior". O calor
// é física (toda placa rende menos quente) e só aparece quando não há outra
// com evidência, com tom neutro. Comunicação nunca entra: o próprio motor diz
// que é capacidade sem dados, não perda de energia (ADR-083, etapa 3).
function topLossCandidate(losses: PhotovoltaicLossItem[] | null): PhotovoltaicLossItem | null {
  if (losses === null) return null

  const withEvidence = losses.filter(
    (loss) => loss.category !== 'COMMUNICATION' && (loss.evidence_level === 'LIKELY' || loss.evidence_level === 'POSSIBLE'),
  )
  const actionable = withEvidence.filter((loss) => loss.category !== 'TEMPERATURE')
  const candidates = (actionable.length > 0 ? actionable : withEvidence)
    .sort((left, right) => {
      const leftEvidence = left.evidence_level === 'LIKELY' ? 0 : 1
      const rightEvidence = right.evidence_level === 'LIKELY' ? 0 : 1
      if (leftEvidence !== rightEvidence) return leftEvidence - rightEvidence
      return (toNumber(right.estimated_loss_percent) ?? -1) - (toNumber(left.estimated_loss_percent) ?? -1)
    })

  return candidates[0] ?? null
}

// Cartão "Inversores": quantos mandaram leitura no último dia observado. A
// queda de rendimento e quem não reportou estão em cada cartão de inversor,
// logo abaixo; aqui só o selo resume (ADR-083: o número aparece uma vez).
function inverterTile(status: DeviceDailyStatusResponse | null, error: string | null): KpiTileProps {
  const label = 'Inversores'
  if (error) return { label, state: 'unavailable', unavailableText: 'Não deu para ler agora' }
  if (status === null) return { label, state: 'loading' }
  if (status.device_count === 0) return { label, state: 'unavailable', unavailableText: 'Nenhum inversor ainda' }
  const dropped = status.devices.some((device) => device.yield_status === 'DROPPED')
  const missing = status.reporting_device_count < status.device_count
  // "Normal" só com evidência: todos com rendimento NORMAL. Sem irradiação ou
  // histórico o backend devolve UNKNOWN, e aí o selo fica neutro, como o
  // "Sem avaliação de rendimento" do cartão de cada inversor logo abaixo.
  const allNormal = status.devices.every((device) => device.yield_status === 'NORMAL')
  const chip: { text: string; tone: KpiTone } = dropped
    ? { text: 'Queda', tone: 'danger' }
    : missing
      ? { text: 'Confira', tone: 'warning' }
      : allNormal
        ? { text: 'Normal', tone: 'success' }
        : { text: 'Sem avaliação', tone: 'neutral' }
  return {
    label,
    state: 'ready',
    value: `${status.reporting_device_count} de ${status.device_count}`,
    unit: 'reportaram',
    chip,
    foot:
      status.observation_date !== null ? `Leitura de ${formatFullDate(status.observation_date)}` : 'Ainda sem dia de leitura',
  }
}

// Módulo Técnico (ADR-072, Etapa 2) — originalmente o menor dos 4, com um
// único recurso (`/photovoltaic/summary`, ver ADR seção 2). ADR-074, Decisão
// 5 acrescenta um segundo recurso (`/devices/daily-status`, estado por
// inversor) — 2 requisições ao entrar no módulo, custo aceito no próprio ADR.
// Sem o toggle expandir/colapsar que `TechnicalPerformanceSection` tinha
// antes desta etapa: a rota já é a divulgação progressiva.
export function TechnicalPage() {
  const { plantId, plants, loading: plantsLoading, error: plantsError, reload: reloadPlants } = usePlant()
  // `document.title`/foco por rota (ADR-072, Etapa 6) — ver `useModuleTitle`.
  // Chamado antes de qualquer `return` condicional abaixo (regra dos hooks).
  const headingRef = useModuleTitle('Detalhes técnicos')

  const pvSummaryResource = usePlantResource({
    plantId,
    fetcher: fetchPhotovoltaicSummary,
    parse: parsePhotovoltaicSummary,
    errorMessage: 'Erro ao buscar resumo fotovoltaico.',
  })

  // Segundo recurso do módulo (ADR-074, Decisão 5): estado por inversor —
  // drill-down do agregado "Disponibilidade dos dados" acima. Fronteira de
  // fetch própria (ADR-072, Decisão 3), isolada de `pvSummaryResource`: uma
  // falha de `/devices/daily-status` nunca apaga PR/perdas/degradação, e
  // vice-versa. O módulo passa de 1 para 2 requisições ao entrar — custo
  // aceito no ADR (o mais barato do painel hoje, §1.4 do plano de auditoria).
  const deviceStatusResource = usePlantResource({
    plantId,
    fetcher: fetchDeviceDailyStatus,
    parse: parseDeviceDailyStatus,
    errorMessage: 'Erro ao buscar status dos inversores.',
  })

  // Enquanto a lista de usinas (`PlantContext`) ainda carrega, nenhuma
  // requisição deste módulo foi disparada — mesmo esqueleto de carregamento
  // usado por `DashboardPage` para o mesmo estado.
  if (plantsLoading) {
    return <MetricCardSkeletonGrid />
  }

  // Falha ao carregar `/plants`: sem usina resolvida, não há como buscar
  // `/photovoltaic/summary`.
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
        description="Nenhuma usina cadastrada para esta conta ainda. Quando uma usina for vinculada, PR, perdas, degradação e disponibilidade aparecerão aqui."
        tone="brand"
      />
    )
  }

  // A partir daqui `plantId` está estreitado para `string` pelas guardas
  // acima. Cai no fallback só quando `pvSummaryResource.status === 'error'`
  // — enquanto `'loading'` (inclusive num refetch da MESMA usina, que
  // preserva o `data` anterior em vez de zerar), `pvSummary` reflete o
  // `data` já resolvido ou `null` enquanto a primeira resposta ainda não
  // chegou, nunca o fallback prematuramente (mesmo comportamento de
  // `DashboardPage`).
  const pvSummary = pvSummaryResource.status === 'error' ? fallbackPvSummary(plantId) : pvSummaryResource.data
  const loading = pvSummaryResource.status === 'loading'
  // Refetch único para os 2 recursos deste módulo, mesmo padrão de
  // `refreshAll` em `FinancialPage.tsx` — o botão "Atualizar" força uma nova
  // tentativa dos dois ao mesmo tempo; cada recurso mantém seu próprio
  // estado de erro/retry independente.
  const refreshAll = () => {
    pvSummaryResource.refetch()
    deviceStatusResource.refetch()
  }
  const anyLoading = loading || deviceStatusResource.status === 'loading'
  const performanceRatio = ratioToPercent(pvSummary?.performance?.performance_ratio ?? null)
  const correctedPerformanceRatio = ratioToPercent(
    pvSummary?.performance?.temperature_corrected_performance_ratio ?? null
  )
  const expectedDailyProduction = pvSummary?.expectedProduction.available
    ? pvSummary.expectedProduction.kwh
    : null
  // Saúde pela performance CORRIGIDA pelo calor quando existe: o PR bruto de um
  // dia quente cai sem que nada esteja errado (ex.: 80% bruto, 86% corrigido),
  // e chamar isso de "Atenção" era alarme sem motivo (ADR-083, etapa 3). Os
  // números de PR ficam só em "Desempenho técnico", abaixo (cada número uma vez).
  const healthRatio = correctedPerformanceRatio ?? performanceRatio
  const healthTone: Severity = healthRatio === null ? 'neutral' : performanceSeverity(healthRatio)
  const leadingLoss = topLossCandidate(pvSummary?.losses ?? null)
  const leadingLossMeta = leadingLoss ? lossEvidenceMeta(leadingLoss.category, leadingLoss.evidence_level) : null
  const leadingLossTone: Severity = leadingLossMeta?.severity ?? 'success'
  const leadingLossValue = leadingLoss ? toNumber(leadingLoss.estimated_loss_percent) : null
  const expectedPending =
    pvSummary && !pvSummary.expectedProduction.available ? pvSummary.expectedProduction.referenceCompleteOn : null

  const firstLoad = loading && pvSummary === null
  const technicalTiles: KpiTileProps[] = [
    firstLoad
      ? { label: 'Saúde técnica', state: 'loading' }
      : {
          label: 'Saúde técnica',
          state: 'ready',
          value: technicalHealthLabel(healthRatio),
          chip:
            healthRatio === null
              ? { text: 'Aguardando', tone: 'neutral' }
              : { text: correctedPerformanceRatio !== null ? 'Sem o efeito do calor' : 'Do dia', tone: healthTone },
          foot: 'Pela performance das placas',
        },
    firstLoad
      ? { label: 'Principal perda a verificar', state: 'loading' }
      : {
          label: 'Principal perda a verificar',
          state: 'ready',
          value: leadingLoss ? LOSS_CATEGORY_LABEL[leadingLoss.category] : 'Nenhuma relevante',
          chip: leadingLoss && leadingLossMeta
            ? { text: leadingLossMeta.label, tone: leadingLossTone }
            : { text: 'Sem evidência', tone: 'success' },
          foot: leadingLoss ? `Cerca de ${formatPercent(leadingLossValue, 1)} da produção` : 'Nenhuma perda com evidência',
        },
    firstLoad
      ? { label: 'Produção esperada', state: 'loading' }
      : expectedDailyProduction !== null
        ? {
            label: 'Produção esperada',
            state: 'ready',
            value: formatNumber(expectedDailyProduction),
            unit: 'kWh/dia',
            valueTone: 'brand',
            chip: { text: 'Estimado', tone: 'warning' },
            foot: 'Referência do dia, pela própria usina',
          }
        : {
            label: 'Produção esperada',
            state: 'unavailable',
            unavailableText: expectedPending ? `Começa em ${formatFullDate(expectedPending)}` : 'Ainda sem referência',
          },
    inverterTile(deviceStatusResource.data, deviceStatusResource.error),
  ]

  return (
    <>
      <PageHeader
        eyebrow="Sua usina"
        title="Energia"
        description="Performance, perdas e inversores, para quem quer ir a fundo."
        tabs={ENERGY_SECTION_TABS}
        headingRef={headingRef}
        actions={<RefreshBar onRefresh={refreshAll} loading={anyLoading} className="mb-0 lg:justify-self-end" />}
      />
      {/* Faixa de 4 números (padrão de painel, regra 3), igual às outras abas:
          cada cartão com o selo de onde vem o dado e a linha de energia. */}
      <div className="mb-6">
        <KpiStrip id="technical-kpis-heading" heading="Resumo técnico" tiles={technicalTiles} />
      </div>

      {/* Visão por inversor (ADR-074, Decisão 5). O painel genérico de
          "Diagnóstico de causa" (confiança, "Agir hoje", plano de 3 passos)
          saiu (ADR-083): as causas, com evidência, estão em "Por que produzi
          menos", dentro de "Desempenho técnico". */}
      <section className="mb-6">
        <DeviceStatusSection resource={deviceStatusResource} />
      </section>

      <TechnicalPerformanceSection summary={pvSummary} />

      <Suspense
        fallback={
          <div
            className="mb-6 h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]"
            aria-hidden="true"
          />
        }
      >
        <BacktestSection plantId={plantId} />
      </Suspense>
    </>
  )
}
