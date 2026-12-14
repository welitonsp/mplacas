import type { FinancialReturnResponse } from '../lib/dashboard/financial-return-contracts'
import {
  coverageLabel,
  financialReturnEstimateFlags,
  financialReturnUnavailableMessage,
  isPaybackAlreadyReached,
  paybackUnavailableMessage,
} from '../lib/dashboard/financial-return-contracts'
import { savingsEstimateCautions } from '../lib/dashboard/savings-estimate'
import { clampPercent, formatCurrency, formatNumber, toNumber } from '../lib/format'
import { Card } from './Card'

// Seção "Retorno do investimento" (ADR-067, Decisão item 7). `financialReturn ===
// null` é o estado de carregamento; a partir daí, três formas de indisponibilidade
// e o estado com dados, cada um com sua própria mensagem/ação — nunca um card vazio
// silencioso nem um "R$ 0,00"/"0%" fabricado quando o backend manda `null`.
export function FinancialReturnSection({
  financialReturn,
  summarizedAbove = false,
}: {
  financialReturn: FinancialReturnResponse | null
  // Na aba Dinheiro o percentual "Já voltou do investimento" está na faixa de
  // indicadores do topo; aqui fica só a barra de progresso e o lucro.
  summarizedAbove?: boolean
}) {
  if (financialReturn === null) {
    return (
      <Card className="animate-pulse">
        <div className="h-3 w-1/3 rounded bg-gray-200" />
        <div className="mt-4 h-8 w-1/2 rounded bg-gray-100" />
      </Card>
    )
  }

  // Sem CAPEX cadastrado: nenhum campo derivado existe (todos `null` por contrato),
  // e é aqui que o diálogo de cadastro do CAPEX vive — não em uma área de
  // configurações nova (ADR-067, Decisão item 7).
  // Sem valor investido o pai (`FinancialSection`) nem monta esta seção; se
  // montar, cai no estado indisponível genérico abaixo, com o motivo tipado.
  // O cadastro do investimento fica só em Minha usina.
  if (financialReturn.unavailable_reason !== null) {
    return (
      <Card>
        <p className="text-xs font-medium text-gray-500">Retorno do investimento</p>
        <p className="mt-4 text-sm text-gray-500">
          {financialReturnUnavailableMessage(financialReturn.unavailable_reason)}
        </p>
      </Card>
    )
  }

  // ROI disponível a partir daqui — `payback_unavailable_reason` ainda pode ser
  // não-nulo mesmo com ROI válido (ver ADR-067, Decisão item 5).
  const roiPercent = toNumber(financialReturn.roi_percent)
  // Lucro = o que sobrou depois de devolver o investimento; pronto do backend.
  const netGain = toNumber(financialReturn.net_gain_percent ?? null)
  const barPercent = clampPercent(roiPercent ?? 0)
  const coverage = coverageLabel(financialReturn)
  const cautions = savingsEstimateCautions(financialReturnEstimateFlags(financialReturn))
  const paybackReached = isPaybackAlreadyReached(financialReturn)
  const paybackLabel = paybackReached
    ? 'Recuperado'
    : financialReturn.payback_projection_months !== null
      ? `${financialReturn.payback_projection_months} ciclos`
      : 'Em cálculo'
  const paybackSupportingText = paybackReached
    ? 'Investimento já recuperado'
    : financialReturn.payback_projection_months !== null
      ? 'Pela média das faturas, sem custos de manutenção e inversor'
      : 'Aguardando histórico suficiente'

  return (
    <Card padding="p-0" className="overflow-hidden">
      <div className="bg-[var(--color-surface)] p-4 sm:p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <p className="text-xs font-semibold text-[var(--color-brand-primary)]">
              Retorno do investimento
            </p>
            <p className="mt-2 text-sm leading-6 text-gray-600">
              Quanto do valor investido já voltou em economia calculada a partir das faturas confirmadas.
            </p>
          </div>
          <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-3 shadow-sm sm:min-w-40 sm:text-right">
            <p className="text-xs font-medium text-gray-500">Payback simples (pela média das faturas)</p>
            <p className="mt-1 text-2xl font-bold tabular-nums tracking-tight text-gray-950">
              {paybackLabel}
            </p>
            <p className="mt-1 text-xs leading-5 text-gray-500">{paybackSupportingText}</p>
          </div>
        </div>

        {/* Aviso ACIMA dos números, como no painel "Usina × CDI": economia
            estimada nunca aparece como realizada (INT-AUD-2026-12, F-02). */}
        {cautions.length > 0 && (
          <div
            role="note"
            aria-label="Avisos sobre o retorno do investimento"
            className="mt-4 rounded-[var(--radius-card)] border border-[var(--color-warning)]/40 bg-[var(--color-warning-light)] px-4 py-3 text-[13px] leading-5 text-[var(--color-warning-text)]"
          >
            <p className="font-semibold">Estimativa preliminar</p>
            {cautions.length === 1 ? (
              <p className="mt-1">{cautions[0]}</p>
            ) : (
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {cautions.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            )}
          </div>
        )}

        <div className="mt-5">
          {!summarizedAbove && (
          <div className="flex items-end justify-between gap-3">
            <div>
              <p className="text-xs font-medium text-gray-500">Já voltou do investimento</p>
              <p className="mt-1 text-4xl font-bold tabular-nums tracking-tight text-gray-950">
                {formatNumber(roiPercent, 0)}
                <span className="ml-1 text-base font-semibold text-gray-500">%</span>
              </p>
            </div>
            <span className="rounded-full bg-[var(--color-surface)] px-3 py-1 text-xs font-semibold text-[var(--color-brand-primary)] shadow-sm">
              Progresso financeiro
            </span>
          </div>
          )}
          {netGain != null && (
            <p className="mt-2 text-sm font-semibold tabular-nums text-gray-900">
              {netGain >= 0
                ? `Lucro sobre o investimento: ${formatNumber(netGain, 0)}%`
                : `Ainda falta recuperar ${formatNumber(Math.abs(netGain), 0)}% do investimento`}
            </p>
          )}

          {/* Cor de preenchimento `brand-primary` deliberadamente: é progresso
              financeiro, não estado de saúde. `success` sugeriria "está tudo bem",
              o que este indicador não afirma (ADR-067, Decisão item 7). */}
          <div
            className="mt-3 h-2.5 w-full overflow-hidden rounded-full bg-[var(--color-chart-track)] shadow-inner"
            role="progressbar"
            aria-valuenow={barPercent}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label="Progresso do acumulado em direção ao investimento"
          >
            <div
              className="h-full rounded-full bg-[var(--color-brand-primary)] transition-[width] duration-500 ease-out motion-reduce:transition-none"
              style={{ width: `${barPercent}%` }}
            />
          </div>
        </div>
      </div>

      <div className="p-4 sm:p-5">
        <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-3">
          <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-3">
            <dt className="text-xs font-medium text-gray-500">Investido</dt>
            <dd className="mt-1 font-semibold tabular-nums text-gray-900">
              {formatCurrency(financialReturn.investment_amount_brl)}
            </dd>
          </div>
          <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-3">
            <dt className="text-xs font-medium text-gray-500">Economia acumulada</dt>
            <dd className="mt-1 font-semibold tabular-nums text-gray-900">
              {formatCurrency(financialReturn.accumulated_savings_brl)}
            </dd>
          </div>
          <div className="rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-3">
            <dt className="text-xs font-medium text-gray-500">Média mensal</dt>
            <dd className="mt-1 font-semibold tabular-nums text-gray-900">
              {formatCurrency(financialReturn.average_monthly_savings_brl)}
            </dd>
          </div>
        </dl>

        {/* Rótulo de cobertura: parte do contrato de honestidade do indicador, não
            um detalhe de UI — sem ele o retorno parece mais completo do que é
            (ADR-067, Decisão item 7). Sempre visível: "Baseado em N ciclos". */}
        {coverage && <p className="mt-3 text-xs text-gray-500">{coverage}</p>}

        <div className="mt-4 rounded-2xl border border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-4 py-3">
          {financialReturn.payback_unavailable_reason !== null ? (
            <p className="text-sm text-gray-600">
              {paybackUnavailableMessage(financialReturn.payback_unavailable_reason)}
            </p>
          ) : paybackReached ? (
            <p className="text-sm font-semibold text-[var(--color-success-text)]">
              Investimento já recuperado.
            </p>
          ) : financialReturn.payback_projection_months !== null ? (
            <>
              <p className="text-sm text-gray-900">
                <span className="font-semibold">Projeção de payback:</span>{' '}
                <span className="tabular-nums">{financialReturn.payback_projection_months}</span> ciclos.
              </p>
              {/* Sempre rotulado como PROJEÇÃO, com a premissa visível — nunca uma
                  data certa (ADR-067, Decisão item 7). */}
              <p className="mt-1 text-xs text-gray-500">
                Projeção pela média de economia dos ciclos, sem custos de manutenção e inversor. A projeção com
                esses custos está em &quot;Usina × CDI&quot;, mais abaixo.
              </p>
            </>
          ) : null}
        </div>
      </div>
    </Card>
  )
}
