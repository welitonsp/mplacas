import { describe, expect, it } from 'vitest'
import { maintenanceEventsPayload } from '../../test/dashboardFixtures'
import {
  maintenanceEffectSentence,
  maintenanceHeading,
  parseMaintenanceEvents,
  type MaintenanceEffect,
} from './maintenance-contracts'

function effect(overrides: Partial<MaintenanceEffect>): MaintenanceEffect {
  return {
    status: 'IMPROVED',
    before_days_used: 14,
    after_days_used: 7,
    before_yield: '3.000',
    after_yield: '3.600',
    change_percent: '20.0',
    complete_on: '2026-08-05',
    ...overrides,
  }
}

describe('parseMaintenanceEvents', () => {
  it('lê a resposta de /maintenance/events', () => {
    const parsed = parseMaintenanceEvents(maintenanceEventsPayload)
    expect(parsed.normal_variation_percent).toBe('15')
    expect(parsed.events).toHaveLength(1)
    expect(parsed.events[0].kind).toBe('CLEANING')
    expect(parsed.events[0].effect.change_percent).toBe('20.0')
  })

  it('recusa tipo ou resultado desconhecido em vez de supor um', () => {
    const event = maintenanceEventsPayload.events[0]
    expect(() =>
      parseMaintenanceEvents({ ...maintenanceEventsPayload, events: [{ ...event, kind: 'PAINTING' }] }),
    ).toThrow('kind')
    expect(() =>
      parseMaintenanceEvents({
        ...maintenanceEventsPayload,
        events: [{ ...event, effect: { ...event.effect, status: 'GREAT' } }],
      }),
    ).toThrow('status')
    expect(() => parseMaintenanceEvents({ ...maintenanceEventsPayload, events: null })).toThrow('events')
  })
})

describe('frases do diário (as mesmas do Telegram)', () => {
  it('título com data e nota', () => {
    const parsed = parseMaintenanceEvents(maintenanceEventsPayload)
    expect(maintenanceHeading(parsed.events[0])).toBe('Limpeza de 29/07/2026 (lavou com água)')
    expect(maintenanceHeading({ ...parsed.events[0], kind: 'TECHNICIAN_VISIT', note: null })).toBe(
      'Visita técnica de 29/07/2026',
    )
  })

  it('cada resultado vira a frase do Telegram', () => {
    expect(maintenanceEffectSentence(effect({ change_percent: '18.4' }), '15')).toBe(
      'Na semana depois, a usina aproveitou o sol 18% melhor que nas duas semanas antes.',
    )
    expect(maintenanceEffectSentence(effect({ status: 'WORSENED', change_percent: '-21.0' }), '15')).toBe(
      'Na semana depois, a usina aproveitou o sol 21% pior que nas duas semanas antes. Vale conferir se algo ficou desligado ou fora do lugar.',
    )
    expect(maintenanceEffectSentence(effect({ status: 'WITHIN_NORMAL', change_percent: '-6.2' }), '15')).toBe(
      'Na semana depois, o aproveitamento do sol caiu 6%. O tempo sozinho costuma mudar até 15%, então não dá para dizer que a manutenção mudou a produção.',
    )
    expect(maintenanceEffectSentence(effect({ status: 'WITHIN_NORMAL', change_percent: '0.0' }), '15')).toContain(
      'ficou igual',
    )
    expect(
      maintenanceEffectSentence(effect({ status: 'WAITING', change_percent: null, complete_on: '2026-12-22' }), '15'),
    ).toBe(
      'O resultado sai depois de 22/12: aí eu comparo a semana depois com as duas semanas antes, já descontando o sol de cada dia.',
    )
    expect(maintenanceEffectSentence(effect({ status: 'NOT_ENOUGH_DATA', change_percent: null }), '15')).toBe(
      'Faltaram dias com leitura completa para medir o efeito.',
    )
  })
})
