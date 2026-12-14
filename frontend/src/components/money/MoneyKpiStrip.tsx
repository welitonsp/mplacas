import type { KpiTileProps } from '../KpiTile'
import { KpiStrip } from '../KpiStrip'
import type { KpiSource } from '../kpi/generationTiles'
import type { ExecutiveIndicators } from '../../lib/dashboard/contracts'
import type { FinancialReturnResponse } from '../../lib/dashboard/financial-return-contracts'
import { formatCurrency, formatNumber, toNumber } from '../../lib/format'

export type MoneyCycle = { indicators: ExecutiveIndicators; cycleLabel: string }

const INVOICE_CHIP = { text: 'Medido na fatura', tone: 'neutral' } as const
const ESTIMATE_CHIP = { text: 'Estimado', tone: 'neutral' } as const

function pending(label: string, source: KpiSource<unknown>): KpiTileProps {
  return source.state === 'loading'
    ? { label, state: 'loading' }
    : { label, state: 'unavailable', unavailableText: source.state === 'unavailable' ? source.text : '' }
}

// Economia do ciclo: a conta "sem a usina" menos a fatura, pronta do motor.
// É estimada (a conta sem a usina é recalculada), por isso o selo. Sem cálculo,
// o cartão diz que ainda não há número; o porquê fica no cartão logo abaixo.
function savingsTile(source: KpiSource<MoneyCycle>): KpiTileProps {
  if (source.state !== 'ready') return pending('Economia no ciclo', source)
  const { indicators, cycleLabel } = source.data
  const label = `Economia em ${cycleLabel}`
  const savings = toNumber(indicators.estimated_savings_brl)
  if (savings == null) return { label, state: 'unavailable', unavailableText: 'Ainda não calculada' }
  return {
    label,
    state: 'ready',
    value: formatCurrency(savings),
    valueTone: 'success',
    chip: ESTIMATE_CHIP,
    foot: 'Conta sem a usina menos o valor da fatura',
  }
}

// Valor da fatura: impresso pela distribuidora. "Valor", não "pago": o sistema
// não sabe se a conta foi paga.
function billTile(source: KpiSource<MoneyCycle>): KpiTileProps {
  if (source.state !== 'ready') return pending('Valor da fatura', source)
  const { indicators, cycleLabel } = source.data
  const label = `Fatura de ${cycleLabel}`
  const total = toNumber(indicators.total_amount_brl)
  if (total == null) return { label, state: 'unavailable', unavailableText: 'Ainda não lida da fatura' }
  return {
    label,
    state: 'ready',
    value: formatCurrency(total),
    chip: INVOICE_CHIP,
    foot: 'Inclui a iluminação pública',
  }
}

// Quanto do valor investido já voltou em economia (ROI do backend, ADR-067).
function returnTile(source: KpiSource<FinancialReturnResponse>): KpiTileProps {
  const label = 'Já voltou do investimento'
  if (source.state !== 'ready') return pending(label, source)
  const data = source.data
  if (data.unavailable_reason === 'INVESTMENT_NOT_REGISTERED') {
    return { label, state: 'unavailable', unavailableText: 'Falta o valor investido, em Minha usina' }
  }
  const roi = toNumber(data.roi_percent)
  if (data.unavailable_reason !== null || roi == null) {
    return { label, state: 'unavailable', unavailableText: 'Ainda não calculado' }
  }
  return {
    label,
    state: 'ready',
    value: `${formatNumber(roi, 0)}%`,
    valueTone: 'brand',
    chip: ESTIMATE_CHIP,
    foot: 'Economia das faturas sobre o valor investido',
  }
}

// Saldo de créditos: registrado pela distribuidora na fatura.
function creditsTile(source: KpiSource<MoneyCycle>): KpiTileProps {
  const label = 'Créditos guardados'
  if (source.state !== 'ready') return pending(label, source)
  const { indicators } = source.data
  const balance = toNumber(indicators.credit_balance_kwh)
  if (balance == null) return { label, state: 'unavailable', unavailableText: 'Ainda não lido da fatura' }
  const value = toNumber(indicators.credit_balance_value_brl ?? null)
  return {
    label,
    state: 'ready',
    value: formatNumber(balance, 0),
    unit: 'kWh',
    chip: INVOICE_CHIP,
    foot: value != null ? `Valem cerca de ${formatCurrency(value)} a preços deste ciclo` : undefined,
  }
}

// Faixa de indicadores de Dinheiro (padrão de painel 2026-12, regra 3): a
// resposta de "quanto ganhei?" antes de qualquer detalhe. Cada número aparece
// uma vez na tela (ADR-083): os cartões abaixo deixam de repetir estes.
export function MoneyKpiStrip({
  cycle,
  financialReturn,
}: {
  cycle: KpiSource<MoneyCycle>
  financialReturn: KpiSource<FinancialReturnResponse>
}) {
  const tiles: KpiTileProps[] = [
    savingsTile(cycle),
    billTile(cycle),
    returnTile(financialReturn),
    creditsTile(cycle),
  ]
  return <KpiStrip id="money-kpis-heading" heading="Resumo do dinheiro" tiles={tiles} />
}
