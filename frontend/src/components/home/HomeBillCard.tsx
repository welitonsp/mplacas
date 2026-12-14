import { Link } from 'react-router'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'
import { savingsUnavailableMessage } from '../../lib/dashboard/contracts'
import { formatCurrency, formatCycleLabel, toNumber } from '../../lib/format'
import { DASHBOARD_FINANCIAL_PATH } from '../../routes'

// Conta de luz do último ciclo com fatura, no Início (ADR-083; padrão de
// painel 2026-12). O número de destaque (a economia) e o retorno do
// investimento ficam na faixa de indicadores do topo; aqui fica a conta com e
// sem a usina, que explica de onde a economia vem. Os detalhes (tarifa,
// créditos, CDI) moram na aba Dinheiro.
//
// Selo "Estimado": a economia combina a fatura com a produção do inversor
// (autoconsumo), então não é "pela fatura". Ciclo com dia sem leitura ou em
// consolidação vira "Estimado · ciclo parcial" — o valor pode estar abaixo do
// real (ver `buildCalmNote`).
export function HomeBillCard({
  indicators,
  referenceMonth,
  partial,
}: {
  indicators: ExecutiveIndicators
  referenceMonth: string
  partial: boolean
}) {
  const savings = toNumber(indicators.estimated_savings_brl)
  const withoutSolar = toNumber(indicators.bill_without_solar_brl ?? null)
  const paid = toNumber(indicators.total_amount_brl)
  const cycle = formatCycleLabel(referenceMonth)
  // Largura da barra "com a usina" relativa à conta sem a usina — o mesmo
  // par de números, desenhado (skill `chart-standards`, regra 3).
  const paidShare =
    withoutSolar != null && paid != null && withoutSolar > 0 ? Math.min(100, Math.max(2, (paid / withoutSolar) * 100)) : null

  return (
    <section
      aria-labelledby="home-bill-heading"
      className="flex h-full flex-col gap-4 rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-[var(--shadow-card)] sm:p-6"
    >
      <div className="flex items-start justify-between gap-3">
        <h2 id="home-bill-heading" className="font-display text-lg font-semibold text-[var(--color-text-primary)]">
          Sua conta de luz em {cycle}
        </h2>
        <span className="shrink-0 rounded-full bg-[var(--color-gray-100)] px-2 py-0.5 text-xs font-semibold text-[var(--color-chart-reference)]">
          {partial ? 'Estimado · ciclo parcial' : 'Estimado'}
        </span>
      </div>

      {withoutSolar != null && paid != null ? (
        <dl className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <dt className="text-[13px] text-[var(--color-text-secondary)]">Sem a usina</dt>
              <dd className="text-sm font-semibold tabular-nums text-[var(--color-text-secondary)] line-through">
                {formatCurrency(withoutSolar)}
              </dd>
            </div>
            <span aria-hidden="true" className="h-2.5 rounded-full bg-[var(--color-chart-reference)]" />
          </div>
          <div className="flex flex-col gap-1.5">
            <div className="flex items-baseline justify-between gap-3">
              <dt className="text-[13px] text-[var(--color-text-secondary)]">Valor da fatura</dt>
              <dd className="text-sm font-semibold tabular-nums text-[var(--color-text-primary)]">{formatCurrency(paid)}</dd>
            </div>
            {paidShare != null && (
              <span aria-hidden="true" className="h-2.5 rounded-full bg-[var(--color-chart-track)]">
                <span className="block h-full rounded-full bg-[var(--color-energy-solar)]" style={{ width: `${paidShare}%` }} />
              </span>
            )}
          </div>
        </dl>
      ) : null}

      {savings == null ? (
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
          {indicators.savings_unavailable_reason
            ? savingsUnavailableMessage(indicators.savings_unavailable_reason)
            : 'Economia ainda não disponível para este ciclo.'}
        </p>
      ) : (
        <p className="text-sm text-[var(--color-text-secondary)]">
          Diferença de{' '}
          <strong className="font-semibold tabular-nums text-[var(--color-success-text)]">{formatCurrency(savings)}</strong> no
          ciclo.
        </p>
      )}

      <Link
        to={DASHBOARD_FINANCIAL_PATH}
        className="mt-auto inline-flex min-h-[44px] items-center gap-1 self-start rounded text-sm font-semibold text-[var(--color-brand-primary)] hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
      >
        Ver meu dinheiro <span aria-hidden="true">→</span>
      </Link>
    </section>
  )
}
