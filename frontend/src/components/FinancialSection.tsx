import type { ExecutiveIndicators } from '../lib/dashboard/contracts'
import { savingsUnavailableMessage } from '../lib/dashboard/contracts'
import type { FinancialReturnResponse } from '../lib/dashboard/financial-return-contracts'
import type { PlantResource } from '../hooks/usePlantResource'
import { formatCurrency, formatCycleLabel, formatNumber, toNumber } from '../lib/format'
import { SectionTitle } from './SectionTitle'
import { StackedBar } from './charts/StackedBar'
import { BillComparisonCard } from './BillComparisonCard'
import { FinancialReturnSection } from './FinancialReturnSection'
import { RetryableError } from './RetryableError'
import { Card } from './Card'

// Aba Dinheiro (ADR-083, etapa 2) — "quanto ganhei?", do horizonte longo para
// o detalhe:
// 1. A conta do último ciclo com e sem a usina (BillComparisonCard) — a
//    resposta de "quanto ganhei?", primeira coisa da aba (refinamento ADR-077,
//    auditoria de 28/10/2026: antes vinha abaixo de um formulário);
// 2. Detalhes da fatura, recolhidos: decomposição do valor e as duas tarifas
//    da fatura, com o que cada uma significa;
// 3. Retorno do investimento (quanto a usina já devolveu). Sem valor investido
//    a seção não aparece: o painel "Usina × CDI", logo abaixo, já pede o dado
//    com o atalho para Minha usina — único lugar onde ele é cadastrado.
// Usina × CDI e Faturas ficam em `FinancialPage`, depois deste bloco.
//
// Saíram (ADR-083, regra "cada número uma vez por tela"): a faixa "Resumo
// financeiro" (repetia economia, ROI, payback e cobertura), o painel genérico
// "Decisão financeira" e o bloco "Créditos de energia" (o saldo já está na
// conta do ciclo, e a cobertura virou linha dela).
export function FinancialSection({
  indicators,
  referenceMonth,
  financialReturn,
}: {
  indicators: ExecutiveIndicators
  referenceMonth: string
  financialReturn: PlantResource<FinancialReturnResponse>
}) {
  const investmentMissing = financialReturn.data?.unavailable_reason === 'INVESTMENT_NOT_REGISTERED'

  return (
    <>
      {/* Padrão de painel 2026-12, regra 4: o cartão grande (a conta com e sem
          a usina) com o detalhe da fatura ao lado, aberto — antes era um
          cartão de "abrir" de largura cheia. */}
      <BillComparisonCard
        indicators={indicators}
        referenceMonth={referenceMonth}
        summarizedAbove
        className="md:col-span-6 lg:col-span-8"
      />
      <SavingsUnavailableCard indicators={indicators} referenceMonth={referenceMonth} />

      <BillDetails indicators={indicators} referenceMonth={referenceMonth} />

      {!investmentMissing && (
      <section className="md:col-span-6 lg:col-span-7">
        <SectionTitle as="h2">Retorno do investimento</SectionTitle>
        {financialReturn.error ? (
          <RetryableError message={financialReturn.error} onRetry={financialReturn.refetch} />
        ) : (
          <FinancialReturnSection financialReturn={financialReturn.data} summarizedAbove />
        )}
      </section>
      )}
    </>
  )
}

// Quando `BillComparisonCard` não aparece (economia sem cálculo, ou backend
// anterior ao ADR-080 sem a conta "sem a usina"), a economia não pode sumir em
// silêncio nem virar R$ 0,00: diz o motivo ou mostra só o valor. O saldo de
// créditos está na faixa de indicadores do topo e não se repete aqui.
function SavingsUnavailableCard({ indicators, referenceMonth }: { indicators: ExecutiveIndicators; referenceMonth: string }) {
  const savings = toNumber(indicators.estimated_savings_brl)
  const withoutSolar = toNumber(indicators.bill_without_solar_brl ?? null)
  const paid = toNumber(indicators.total_amount_brl)
  if (savings != null && withoutSolar != null && paid != null) return null
  // Com a economia calculada (backend anterior ao ADR-080, sem a conta "sem a
  // usina"), o valor já está na faixa de indicadores do topo: nada a repetir.
  if (savings != null) return null
  const cycle = formatCycleLabel(referenceMonth)
  // A cobertura mora na conta do ciclo; sem ela, continua aqui.
  const coverage = toNumber(indicators.credit_coverage_rate_percent)
  const imported = toNumber(indicators.imported_kwh)
  return (
    <section className="md:col-span-6 lg:col-span-8" aria-labelledby="savings-fallback-heading">
      <SectionTitle as="h2" id="savings-fallback-heading">
        {`Economia em ${cycle}`}
      </SectionTitle>
      <Card className="sm:p-6">
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
          {indicators.savings_unavailable_reason
            ? savingsUnavailableMessage(indicators.savings_unavailable_reason)
            : 'Economia ainda não disponível para este ciclo.'}
        </p>
        {coverage != null && imported != null && imported > 0 && (
          <dl className="mt-4 border-t border-[var(--color-border)] pt-4">
            <dt className="text-[13px] font-medium text-[var(--color-text-secondary)]">Pago com créditos</dt>
            <dd className="mt-0.5 text-sm font-semibold tabular-nums text-[var(--color-text-primary)]">{`${formatNumber(coverage, 1)}% da energia da rede`}</dd>
          </dl>
        )}
      </Card>
    </section>
  )
}

const CLASS_LABELS: Readonly<Record<string, string>> = {
  RESIDENCIAL: 'residencial',
  RURAL: 'rural',
  COMERCIAL: 'comercial',
  INDUSTRIAL: 'industrial',
  PODER_PUBLICO: 'poder público',
  SERVICO_PUBLICO: 'serviço público',
  ILUMINACAO_PUBLICA: 'iluminação pública',
}
const MODALITY_LABELS: Readonly<Record<string, string>> = {
  CONVENCIONAL: 'convencional',
  BRANCA: ', tarifa branca',
  BAIXA_RENDA: ', baixa renda',
}

// "B1_RESIDENCIAL_CONVENCIONAL" → "B1 residencial convencional" (ADR-087).
export function describeTariffClass(key: string | null, presumed: boolean, source: string | null = null): string | null {
  if (key == null) return null
  if (key === 'NAO_IDENTIFICADA')
    return 'Classe tarifária não identificada na fatura: a conta “sem a usina” usa o preço da própria fatura.'
  const match = /^([A-Z0-9]+)_(.+)_(CONVENCIONAL|BRANCA|BAIXA_RENDA)$/.exec(key)
  const label = match
    ? `${match[1]} ${CLASS_LABELS[match[2]] ?? match[2].toLowerCase()}${match[3] === 'CONVENCIONAL' ? ' ' : ''}${MODALITY_LABELS[match[3]]}`
    : key
  // Classe lida sem tarifa homologada cadastrada: a conta usou o preço da
  // fatura — sem esta frase, o leitor acharia que a tarifa cheia é a da classe.
  const noTariff =
    source === 'BILL_TARIFF'
      ? ' Não há tarifa homologada cadastrada para essa classe em todo o período do ciclo; a conta “sem a usina” usa o preço da própria fatura.'
      : ''
  return presumed
    ? `Classe tarifária presumida: ${label}. Esta fatura foi importada antes da leitura da classe; reimporte o PDF para confirmar.${noTariff}`
    : `Classe tarifária lida da fatura: ${label}.${noTariff}`
}

// Decomposição do valor da fatura e as tarifas impressas nela. As duas tarifas eram mostradas lado a
// lado com a tarifa cheia do cálculo "sem a usina" sem explicação, o que parecia
// erro (auditoria de 2026-10-23); aqui cada uma diz o que é.
function BillDetails({ indicators, referenceMonth }: { indicators: ExecutiveIndicators; referenceMonth: string }) {
  const total = toNumber(indicators.total_amount_brl)
  const energy = toNumber(indicators.bill_energy_component_brl)
  const lighting = toNumber(indicators.public_lighting_brl)
  const billTariffWithTaxes = toNumber(indicators.tariff_with_taxes_brl_kwh)
  const billTariffWithoutTaxes = toNumber(indicators.tariff_without_taxes_brl_kwh)
  const savingsTariff = toNumber(indicators.savings_tariff_brl_kwh ?? null)
  const cycle = formatCycleLabel(referenceMonth)
  // O que a conta "sem a usina" usou, dito pelo próprio motor
  // (`savings_tariff_source`, ADR-080). Sem o campo, nada é afirmado. Não diz
  // de qual linha da fatura veio a tarifa: depende do layout (SCEE ou, antes
  // de dez/2024, "energia ativa fornecida"), que o backend não informa.
  const source = indicators.savings_tariff_source ?? null
  // ADR-085: o que entrou e o que saiu da conta da economia, como lido na fatura.
  const tariffClassNote = describeTariffClass(
    indicators.tariff_class ?? null,
    indicators.tariff_class_presumed === true,
    indicators.savings_tariff_source ?? null,
  )
  const flagTariff = toNumber(indicators.flag_tariff_brl_kwh ?? null)
  const nonEnergyCredits = toNumber(indicators.non_energy_credits_brl ?? null)
  const tariffNote =
    source === 'DISTRIBUTOR_FULL_TARIFF'
      ? savingsTariff != null && billTariffWithTaxes != null && Math.abs(savingsTariff - billTariffWithTaxes) < 0.0005
        ? 'A conta “sem a usina” usa a tarifa cheia da distribuidora, que neste ciclo é a mesma impressa na fatura.'
        : savingsTariff != null
        ? `A conta “sem a usina” não usa esta tarifa: usa a tarifa cheia da distribuidora, R$ ${formatNumber(savingsTariff, 3)}/kWh com impostos, que é o que você pagaria sem créditos.`
        : 'A conta “sem a usina” não usa esta tarifa: usa a tarifa cheia da distribuidora, que é o que você pagaria sem créditos.'
      : source === 'BILL_TARIFF'
        ? 'A conta “sem a usina” usa esta tarifa da própria fatura e, por isso, pode subestimar a economia.'
        : null

  if (total == null && billTariffWithTaxes == null) return null

  // Aberto, ao lado da conta com e sem a usina (padrão de painel 2026-12,
  // regras 4 e 5): o valor da fatura está na faixa do topo; aqui fica do que
  // ele é feito e as tarifas, cada uma dizendo o que é.
  return (
    <section className="md:col-span-6 lg:col-span-4" aria-labelledby="bill-details-heading">
      <SectionTitle as="h2" id="bill-details-heading">
        {`Detalhes da fatura de ${cycle}`}
      </SectionTitle>
      <Card className="sm:p-6">
        <div className="flex flex-col gap-5">
          {total != null && energy != null && lighting != null && (
            <div>
              <p className="mb-3 text-[13px] font-medium text-[var(--color-text-secondary)]">Do que é feito o valor</p>
              <StackedBar
                segments={[
                  { label: 'Energia e encargos', value: energy, tone: 'neutral' },
                  { label: 'Iluminação pública', value: lighting, color: 'var(--color-energy-consumption)' },
                ]}
                total={total}
                valueFormatter={formatCurrency}
              />
            </div>
          )}
          {billTariffWithTaxes != null && (
            <div className="flex flex-col gap-3 border-t border-[var(--color-border)] pt-4">
              <dl>
                <dt className="text-[13px] font-medium text-[var(--color-text-secondary)]">Tarifa impressa na fatura</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums text-[var(--color-text-primary)]">
                  {`R$ ${formatNumber(billTariffWithTaxes, 3)}/kWh com impostos`}
                </dd>
                {billTariffWithoutTaxes != null && (
                  <dd className="text-xs text-[var(--color-text-secondary)]">{`R$ ${formatNumber(billTariffWithoutTaxes, 3)}/kWh sem impostos`}</dd>
                )}
              </dl>
              {tariffNote && (
                <p className="text-[13px] leading-5 text-[var(--color-text-secondary)]">{tariffNote}</p>
              )}
            </div>
          )}
          {(tariffClassNote || (flagTariff != null && flagTariff > 0) || (nonEnergyCredits != null && nonEnergyCredits > 0)) && (
            <ul className="flex flex-col gap-1.5 border-t border-[var(--color-border)] pt-4 text-[13px] leading-5 text-[var(--color-text-secondary)]">
              {tariffClassNote && <li>{tariffClassNote}</li>}
              {flagTariff != null && flagTariff > 0 && (
                <li>{`Bandeira tarifária do ciclo (R$ ${formatNumber(flagTariff, 3)}/kWh com impostos) incluída na conta “sem a usina”: sem as placas, todo o consumo pagaria a bandeira.`}</li>
              )}
              {nonEnergyCredits != null && nonEnergyCredits > 0 && (
                <li>{`${formatCurrency(nonEnergyCredits)} de créditos da fatura que não vêm da usina (compensação por falta de luz ou Bônus de Itaipu) ficaram fora da economia.`}</li>
              )}
            </ul>
          )}
        </div>
      </Card>
    </section>
  )
}
