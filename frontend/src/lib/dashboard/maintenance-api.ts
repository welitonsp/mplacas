import { apiFetch } from '../api'
import type { MaintenanceKind } from './maintenance-contracts'

// Registro e remoção do diário de manutenção pelo painel (ADR-112), só para
// administradores da usina: o mesmo diário que o Telegram alimenta, com o
// mesmo cálculo de resultado. A leitura continua em `api.ts`
// (`fetchMaintenanceEvents`); este arquivo existe à parte para `api.ts` caber
// no limite de tamanho dos módulos.
export interface MaintenanceEventPayload {
  occurred_on: string
  kind: MaintenanceKind
  note: string | null
}

function eventsPath(plantId: string, eventId?: string): string {
  const id = eventId ? `/${encodeURIComponent(eventId)}` : ''
  return `/maintenance/events${id}?plant_id=${encodeURIComponent(plantId)}`
}

export async function addMaintenanceEvent(plantId: string, payload: MaintenanceEventPayload): Promise<Response> {
  return apiFetch(eventsPath(plantId), { method: 'POST', body: JSON.stringify(payload) })
}

export async function deleteMaintenanceEvent(plantId: string, eventId: string): Promise<Response> {
  return apiFetch(eventsPath(plantId, eventId), { method: 'DELETE' })
}
