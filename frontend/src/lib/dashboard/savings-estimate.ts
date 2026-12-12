// Avisos sobre a economia acumulada que é ESTIMADA (INT-AUD-2026-12, F-02).
//
// O painel "Usina × CDI" e o "Retorno do investimento" somam a mesma economia
// dos mesmos ciclos (regra única no backend, `savings_quality`). Por isso os
// dois usam as mesmas frases: estimado nunca se apresenta como confirmado.

export interface SavingsEstimateFlags {
  // Ciclos calculados antes da correção da energia injetada e da tarifa cheia
  // (versão < 0.4.0): tendem a SUBESTIMAR a economia.
  preInjectionFix: boolean
  // Ciclo sem tarifa homologada cadastrada: economia pelo preço da fatura, um PISO.
  billTariffFloor: boolean
}

export const PRE_INJECTION_FIX_CAUTION =
  'Parte das faturas foi calculada por uma versão anterior do cálculo (antes da correção da energia injetada e da tarifa cheia) e tende a subestimar a economia.'

export const BILL_TARIFF_FLOOR_CAUTION =
  'Em parte das faturas não há tarifa homologada cadastrada para o ciclo: a economia usa o preço da própria fatura e é um valor mínimo (piso), podendo ser maior na realidade.'

export function savingsEstimateCautions(flags: SavingsEstimateFlags): string[] {
  const cautions: string[] = []
  if (flags.preInjectionFix) cautions.push(PRE_INJECTION_FIX_CAUTION)
  if (flags.billTariffFloor) cautions.push(BILL_TARIFF_FLOOR_CAUTION)
  return cautions
}
