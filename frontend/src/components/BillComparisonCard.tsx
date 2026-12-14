import type { ExecutiveIndicators } from '../lib/dashboard/contracts'
import { formatCurrency, formatNumber, toNumber, formatCycleLabel } from '../lib/format'
import { Card } from './Card'
import { SectionTitle } from './SectionTitle'

// "Sua conta com e sem a usina" — a pergunta que o dono da usina mais faz.
// Todos os números vêm prontos do backend (`intelligence/energy_engine.py`,
// versão de cálculo 0.4.0); aqui só se apresenta. A conta sem a usina usa a
// tarifa cheia homologada (ADR-080), informada no selo do card. O padrão segue o das
// plataformas de mercado (Arcadia/Genability): a fatura SEM solar é o mesmo
// ciclo recalculado com todo o consumo comprado da rede, e o modelo é
// conferido contra a fatura real antes de se confiar na economia.
//
// Sem tarifa no ciclo os campos vêm `null` e o card não aparece — o
// `SavingsUnavailableCard` (`FinancialSection`) explica o motivo, sem R$ 0,00
// fabricado.

const BILL_MATCH_TOLERANCE_BRL = 0.05

function BillBar({
  label,
  value,
  max,
  tone,
  note,
}: {
  label: string
  value: number
  max: number
  tone: 'muted' | 'brand'
  note?: string
}) {
  const percent = max > 0 ? Math.max(2, Math.round((value / max) * 100)) : 0
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-3">
        <span className="text-[13px] font-medium text-[var(--color-text-secondary)]">{label}</span>
        <span
          className={`font-display tabular-nums font-semibold ${
            tone === 'brand' ? 'text-2xl text-[var(--color-text-primary)]' : 'text-lg text-[var(--color-text-secondary)]'
          }`}
        >
          {formatCurrency(value)}
        </span>
      </div>
      <div className="mt-2 h-3 w-full overflow-hidden rounded-full bg-[var(--color-chart-track)]" aria-hidden="true">
        <div
          className={`h-full rounded-full ${
            tone === 'brand' ? 'bg-[var(--color-energy-solar)]' : 'bg-[var(--color-chart-reference)]'
          }`}
          style={{ width: `${percent}%` }}
        />
      </div>
      {note && <p className="mt-1 text-xs leading-5 text-[var(--color-text-secondary)]">{note}</p>}
    </div>
  )
}

function Detail({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="min-w-0">
      <dt className="text-[13px] font-medium leading-5 text-[var(--color-text-secondary)]">{label}</dt>
      <dd className="mt-0.5 text-sm font-semibold tabular-nums text-[var(--color-text-primary)]">{value}</dd>
      {note && <dd className="text-xs leading-5 text-[var(--color-text-secondary)]">{note}</dd>}
    </div>
  )
}

export function BillComparisonCard({
  indicators,
  referenceMonth,
  summarizedAbove = false,
  className = 'md:col-span-6 lg:col-span-12',
}: {
  indicators: ExecutiveIndicators
  referenceMonth: string
  // Na aba Dinheiro a faixa de indicadores do topo já mostra a economia, o
  // valor da fatura (com o aviso da iluminação pública) e os créditos: aqui
  // eles não se repetem (ADR-083, cada número uma vez por tela).
  summarizedAbove?: boolean
  className?: string
}) {
  const withoutSolar = toNumber(indicators.bill_without_solar_brl ?? null)
  const paid = toNumber(indicators.total_amount_brl)
  const savings = toNumber(indicators.estimated_savings_brl)
  if (withoutSolar == null || paid == null || savings == null) return null

  const max = Math.max(withoutSolar, paid)
  const savingsTariff = toNumber(indicators.savings_tariff_brl_kwh ?? null)
  const source = indicators.savings_tariff_source ?? null
  // Sem o campo (backend anterior ao ADR-080), nada é afirmado sobre a tarifa.
  const tariffLabel =
    source === 'DISTRIBUTOR_FULL_TARIFF'
      ? savingsTariff == null
        ? 'Com a tarifa cheia da distribuidora'
        : `Com a tarifa cheia da distribuidora: R$ ${formatNumber(savingsTariff, 3)}/kWh com impostos`
      : source === 'BILL_TARIFF'
        ? 'Com a tarifa da própria fatura: pode subestimar a economia'
        : null
  const excess = toNumber(indicators.excess_credit_kwh ?? null)
  const creditValue = toNumber(indicators.credit_balance_value_brl ?? null)
  const difference = toNumber(indicators.bill_model_difference_brl ?? null)
  // Quanto da energia que veio da rede foi paga com créditos (percentual do
  // motor, `credit_coverage_rate_percent`, 1 casa). Abaixo de 100%, o restante
  // foi cobrado sem crédito — o que mais encarece a conta (ex.: out/26). Texto
  // neutro de propósito: em faturas antigas o restante é o mínimo faturável,
  // não falta de crédito. Sem energia da rede no ciclo, a linha não aparece.
  const coverage = toNumber(indicators.credit_coverage_rate_percent)
  const compensated = toNumber(indicators.compensated_kwh ?? null)
  const imported = toNumber(indicators.imported_kwh)

  let matchText: string
  let matchNote: string | undefined
  if (difference == null) {
    matchText = 'Indisponível'
    matchNote = 'A fatura deste ciclo não trouxe a tarifa do Fio B.'
  } else if (Math.abs(difference) <= BILL_MATCH_TOLERANCE_BRL) {
    matchText = 'Confere com o valor cobrado'
    matchNote = 'Diferença de centavos entre o cálculo e a fatura.'
  } else if (difference > 0) {
    matchText = `${formatCurrency(difference)} de outros itens`
    matchNote = 'Cobrado além do cálculo. Pode ser custo mínimo, retroativo ou multa: confira a fatura.'
  } else {
    matchText = `${formatCurrency(Math.abs(difference))} a menos`
    matchNote = 'A fatura veio abaixo do cálculo. Pode ser desconto ou devolução: confira a fatura.'
  }

  return (
    <section className={className} aria-labelledby="bill-comparison-heading">
      <SectionTitle as="h2" id="bill-comparison-heading">
        Sua conta com e sem a usina
      </SectionTitle>
      <Card className="sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          {!summarizedAbove && (
          <div className="min-w-0">
            <p className="text-[13px] font-medium text-[var(--color-text-secondary)]">
              Economia no ciclo {formatCycleLabel(referenceMonth)}
            </p>
            <p className="mt-1 font-display text-[28px] font-semibold leading-tight tabular-nums text-[var(--color-success-text)]">
              {formatCurrency(savings)}
              <span className="ml-2 align-middle font-sans text-xs font-semibold text-[var(--color-chart-reference)]">Estimado</span>
            </p>
          </div>
          )}
          {tariffLabel && (
            <span className="inline-flex rounded-md bg-[var(--color-surface-subtle)] px-2 py-1 text-xs font-semibold text-[var(--color-text-secondary)]">
              {tariffLabel}
            </span>
          )}
        </div>

        <div className="mt-5 space-y-4">
          <BillBar label="Sem a usina, você pagaria" value={withoutSolar} max={max} tone="muted" />
          <BillBar
            label="Valor da fatura com a usina"
            value={paid}
            max={max}
            tone="brand"
            note={summarizedAbove ? undefined : 'Inclui a iluminação pública.'}
          />
        </div>

        <dl className="mt-6 grid grid-cols-1 gap-x-6 gap-y-4 border-t border-[var(--color-border)] pt-5 sm:grid-cols-2 xl:grid-cols-3">
          <Detail
            label="Consumo da casa no ciclo"
            value={`${formatNumber(indicators.estimated_total_consumption_kwh, 0)} kWh`}
            note="Da rede + direto do telhado (pelo inversor)."
          />
          <Detail
            label="Energia que saiu para a rede"
            value={`${formatNumber(indicators.injected_kwh, 0)} kWh`}
            note={
              excess != null && excess > 0
                ? `${formatNumber(excess, 0)} kWh passaram do consumo e viraram crédito.`
                : undefined
            }
          />
          {!summarizedAbove && (
          <Detail
            label="Créditos guardados"
            value={`${formatNumber(indicators.credit_balance_kwh, 2)} kWh`}
            note={creditValue != null ? `Valem cerca de ${formatCurrency(creditValue)} a preços deste ciclo.` : undefined}
          />
          )}
          {coverage != null && imported != null && imported > 0 && (
            <Detail
              label="Pago com créditos"
              value={`${formatNumber(coverage, 1)}% da energia da rede`}
              note={
                compensated != null
                  ? `${formatNumber(compensated, 2)} de ${formatNumber(imported, 2)} kWh.${
                      coverage < 100 ? ' O restante foi cobrado sem crédito.' : ''
                    }`
                  : coverage < 100
                    ? 'O restante foi cobrado sem crédito.'
                    : undefined
              }
            />
          )}
          <Detail label="Conferência com a fatura" value={matchText} note={matchNote} />
        </dl>
      </Card>
    </section>
  )
}
