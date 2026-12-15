import type { AnomalyDailyPoint } from '../lib/dashboard/contracts'
import type { MaintenanceEvent, MaintenanceEventsResponse } from '../lib/dashboard/maintenance-contracts'
import { MAINTENANCE_KIND_LABEL } from '../lib/dashboard/maintenance-contracts'

// Diário de manutenção no gráfico de produção (ADR-107). Separado de
// `ProductionHistoryChart` para o gráfico não crescer além do orçamento de
// tamanho por módulo (`tests/test_module_boundaries.py`).

// Manutenções que caem dentro da janela exibida, por dia. `null` = diário não
// carregou ou falhou: nenhum marcador.
export function maintenanceByDay(
  daily: AnomalyDailyPoint[],
  maintenance: MaintenanceEventsResponse | null,
): Map<string, MaintenanceEvent[]> {
  const byDate = new Map<string, MaintenanceEvent[]>()
  if (!maintenance) return byDate
  const shownDates = new Set(daily.map((d) => d.date))
  for (const event of maintenance.events) {
    if (!shownDates.has(event.occurred_on)) continue
    byDate.set(event.occurred_on, [...(byDate.get(event.occurred_on) ?? []), event])
  }
  return byDate
}

// Trecho do texto acessível do dia ativo: " Limpeza registrada neste dia."
export function maintenanceAriaText(events: MaintenanceEvent[]): string {
  if (events.length === 0) return ''
  return ` ${events.map((event) => MAINTENANCE_KIND_LABEL[event.kind]).join(' e ')} registrada neste dia.`
}

export function MaintenanceLegendItem() {
  return (
    <li className="inline-flex items-center gap-2">
      <span className="h-2.5 w-2.5 rotate-45 rounded-[2px] bg-[var(--color-text-primary)]" />
      Manutenção registrada
    </li>
  )
}

// Traço vertical tracejado no meio da coluna do dia, com um losango no topo.
// Fica dentro da coluna para cair sobre a barra certa também no recorte curto
// (colunas centralizadas).
export function MaintenanceDayMarker() {
  return (
    <>
      <svg
        data-testid="production-history-maintenance-marker"
        className="pointer-events-none absolute inset-y-0 left-1/2 z-20 h-full w-[2px] -translate-x-1/2"
        viewBox="0 0 2 100"
        preserveAspectRatio="none"
        aria-hidden="true"
      >
        <line
          x1="1"
          x2="1"
          y1="0"
          y2="100"
          stroke="var(--color-text-primary)"
          strokeWidth="1.5"
          strokeDasharray="4 3"
          vectorEffect="non-scaling-stroke"
        />
      </svg>
      <span
        aria-hidden="true"
        className="pointer-events-none absolute left-1/2 top-0 z-20 h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rotate-45 rounded-[2px] bg-[var(--color-text-primary)]"
      />
    </>
  )
}
