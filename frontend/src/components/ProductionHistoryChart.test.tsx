import { describe, expect, it } from 'vitest'
import { fireEvent, render, screen, within } from '@testing-library/react'
import { ProductionHistoryChart } from './ProductionHistoryChart'
import type { AnomalyDailyPoint } from '../lib/dashboard/contracts'

function buildDaily(date: string, actual: number, overrides: Partial<AnomalyDailyPoint> = {}): AnomalyDailyPoint {
  return {
    date,
    actual_production_kwh: actual,
    expected_production_kwh: 50,
    level: 'NORMAL',
    deviation_percent: -9,
    irradiation_kwh_m2: null,
    yield_kwh_per_kwh_m2: null,
    yield_deviation_from_median_percent: null,
    temperature_mean_c: null,
    diagnostics: [],
    ...overrides,
  }
}

const DAILY: AnomalyDailyPoint[] = [
  buildDaily('2026-07-01', 10),
  buildDaily('2026-07-02', 20),
  buildDaily('2026-07-03', 30),
]

describe('ProductionHistoryChart — teclado e semântica ARIA', () => {
  it('é um único tab stop (role=slider) e não cria um <button> por dia', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    expect(screen.getAllByRole('slider')).toHaveLength(1)
    expect(screen.queryAllByRole('button')).toHaveLength(0)
  })

  it('mostra o último dia selecionado por padrão', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    expect(screen.getByRole('slider')).toHaveAttribute('aria-valuenow', '2')
  })

  it('seta esquerda/direita move o dia selecionado', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    const slider = screen.getByRole('slider')
    slider.focus()

    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(slider).toHaveAttribute('aria-valuenow', '1')

    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(slider).toHaveAttribute('aria-valuenow', '0')

    // Não passa do limite inferior.
    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(slider).toHaveAttribute('aria-valuenow', '0')

    fireEvent.keyDown(slider, { key: 'ArrowRight' })
    expect(slider).toHaveAttribute('aria-valuenow', '1')
  })

  it('o painel de detalhe do dia selecionado tem aria-live="polite"', () => {
    const { container } = render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    const liveRegion = container.querySelector('[aria-live="polite"]')
    expect(liveRegion).toBeInTheDocument()
    expect(liveRegion).toHaveTextContent('30 kWh')
  })

  it('a régua de datas é descendente do mesmo container overflow-x-auto que as barras (Etapa 1.3)', () => {
    const { container } = render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    const scrollContainer = container.querySelector('.overflow-x-auto')
    expect(scrollContainer).not.toBeNull()

    const slider = screen.getByRole('slider')
    expect(scrollContainer!.contains(slider)).toBe(true)

    // Rótulo do primeiro dia — a régua de datas precisa estar dentro do mesmo
    // container que rola horizontalmente junto com as barras, não fora dele.
    const firstDateLabels = screen.getAllByText('01/07')
    expect(firstDateLabels.some((label) => scrollContainer!.contains(label))).toBe(true)
  })

  it('mostra a data curta sob cada barra quando o recorte tem até 7 dias', () => {
    const daily = Array.from({ length: 7 }, (_, index) =>
      buildDaily(`2026-08-${String(index + 2).padStart(2, '0')}`, (index + 1) * 10)
    )

    render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    const dateLabels = screen.getAllByTestId('production-bar-date-label')
    expect(dateLabels).toHaveLength(7)
    expect(dateLabels.map((label) => label.textContent)).toEqual([
      '02/08',
      '03/08',
      '04/08',
      '05/08',
      '06/08',
      '07/08',
      '08/08',
    ])
  })

  it('não mostra data sob cada barra em recortes maiores para evitar poluição visual', () => {
    const daily = Array.from({ length: 30 }, (_, index) =>
      buildDaily(`2026-08-${String((index % 28) + 1).padStart(2, '0')}`, (index + 1) * 2)
    )

    render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    expect(screen.queryAllByTestId('production-bar-date-label')).toHaveLength(0)
  })

  it('mostra leitura executiva com total produzido, melhor dia e pior dia do período', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    const readout = screen.getByTestId('production-period-readout')
    expect(readout).toHaveTextContent('Total produzido')
    expect(readout).toHaveTextContent('60 kWh')
    expect(readout).toHaveTextContent('Melhor dia')
    expect(readout).toHaveTextContent('30 kWh')
    expect(readout).toHaveTextContent('em 03/07')
    expect(readout).toHaveTextContent('Pior dia')
    expect(readout).toHaveTextContent('10 kWh')
    expect(readout).toHaveTextContent('em 01/07')
  })

  it('mantém o dia selecionado explicitamente ao invés de resetar para o último dia', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    const slider = screen.getByRole('slider')
    slider.focus()
    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(slider).toHaveAttribute('aria-valuenow', '0')

    // "Sair" do gráfico (blur) não deve resetar a seleção para o último dia.
    slider.blur()
    expect(slider).toHaveAttribute('aria-valuenow', '0')
  })
})

describe('ProductionHistoryChart — dia sem expectativa (level: null)', () => {
  it('renderiza sem lançar erro e usa tom neutro para o dia com level: null', () => {
    const dailyWithNullLevel: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, { expected_production_kwh: null, level: null, deviation_percent: null }),
      buildDaily('2026-07-02', 20),
      buildDaily('2026-07-03', 30),
    ]

    render(<ProductionHistoryChart daily={dailyWithNullLevel} currentStreakDays={0} />)

    // A legenda ganha uma entrada explícita pra explicar o tom neutro — cor
    // nunca aparece sem rótulo (regra de acessibilidade).
    expect(screen.getByText('Sem expectativa')).toBeInTheDocument()
  })

  it('o aria-label do dia ativo não menciona "esperado" nem fabrica um nível quando expected_production_kwh é null', () => {
    const dailyWithNullLevel: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10),
      buildDaily('2026-07-02', 20),
      buildDaily('2026-07-03', 40, { expected_production_kwh: null, level: null, deviation_percent: null }),
    ]

    render(<ProductionHistoryChart daily={dailyWithNullLevel} currentStreakDays={0} />)

    const slider = screen.getByRole('slider')
    expect(slider).toHaveAttribute('aria-valuetext', '03/07: 40 kWh produzidos.')
    expect(slider.getAttribute('aria-valuetext')).not.toMatch(/esperado/i)
  })

  it('o painel de detalhe do dia ativo não mostra "Esperado" quando o valor é null, mas mostra o nível em tom neutro ("Sem expectativa")', () => {
    const dailyWithNullLevel: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10),
      buildDaily('2026-07-02', 20),
      buildDaily('2026-07-03', 40, { expected_production_kwh: null, level: null, deviation_percent: null }),
    ]

    render(<ProductionHistoryChart daily={dailyWithNullLevel} currentStreakDays={0} />)

    const liveRegion = document.querySelector('[aria-live="polite"]')
    expect(liveRegion).toBeInTheDocument()
    expect(within(liveRegion as HTMLElement).getByText('40 kWh')).toBeInTheDocument()
    expect(screen.queryByText(/Esperado:/)).not.toBeInTheDocument()
    // Aparece duas vezes: uma na legenda (explicando a cor) e outra como
    // rótulo de nível do dia ativo no painel de detalhe.
    expect(screen.getAllByText('Sem expectativa').length).toBeGreaterThanOrEqual(2)
  })

  it('não soma zero fabricado nos dias sem expectativa ao calcular o percentual de desempenho do período', () => {
    // Só o dia 2 tem par completo (actual=20, expected=50) — desempenho =
    // 20/50 = 40%. Se os dias sem expectativa contribuíssem com `expected=0`,
    // o total esperado cairia pra 50 (igual), mas se contribuíssem só no
    // `actual` sem entrar no `expected`, o percentual ficaria inflado
    // (60/50 = 120%) em vez dos 40% corretos.
    const mixedDaily: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, { expected_production_kwh: null, level: null, deviation_percent: null }),
      buildDaily('2026-07-02', 20, { expected_production_kwh: 50 }),
      buildDaily('2026-07-03', 30, { expected_production_kwh: null, level: null, deviation_percent: null }),
    ]

    render(<ProductionHistoryChart daily={mixedDaily} currentStreakDays={0} />)

    expect(screen.getByText(/Desempenho: 40%/)).toBeInTheDocument()
  })

  // Caso real da usina sem baseline sazonal: TODOS os dias sem expectativa.
  // Antes as barras saíam cinza (`bg-gray-400`) e o gráfico inteiro ficava
  // "sem cor". Agora são produção medida, na cor de produção da marca.
  it('com todos os dias sem expectativa, as barras usam a cor de produção (não cinza) e a legenda diz "Produção medida"', () => {
    const allUnassessed: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, { expected_production_kwh: null, level: null, deviation_percent: null }),
      buildDaily('2026-07-02', 20, { expected_production_kwh: null, level: null, deviation_percent: null }),
    ]

    render(<ProductionHistoryChart daily={allUnassessed} currentStreakDays={0} />)

    const bars = screen.getAllByTestId('production-history-bar')
    expect(bars).toHaveLength(2)
    for (const bar of bars) {
      expect(bar.className).toMatch(/bg-\[var\(--color-energy-solar\)\]/)
      expect(bar.className).not.toMatch(/bg-gray-/)
    }
    expect(screen.getByText('Produção medida (sem esperado para comparar)')).toBeInTheDocument()
    // Sem dia avaliado, não há normal/atenção/anomalia para legendar.
    expect(screen.queryByText('Anomalia/crítico')).not.toBeInTheDocument()
  })

  it('misturando dias avaliados e não avaliados, o dia sem expectativa usa azul próprio — nunca cinza nem o verde de "Normal"', () => {
    const mixed: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, { expected_production_kwh: null, level: null, deviation_percent: null }),
      buildDaily('2026-07-02', 20),
    ]

    render(<ProductionHistoryChart daily={mixed} currentStreakDays={0} />)

    const [semEsperado, normal] = screen.getAllByTestId('production-history-bar')
    expect(semEsperado.className).toMatch(/bg-\[var\(--color-chart-unassessed\)\]/)
    expect(semEsperado.className).not.toMatch(/bg-gray-/)
    expect(normal.className).toMatch(/--color-success/)
  })
})

describe('ProductionHistoryChart — eixo Y e linha do esperado de cada dia', () => {
  it('mostra o eixo Y com rótulos numéricos de 0, metade e máximo, baseados no maxValue real', () => {
    // maxValue = max(actual, expected) do conjunto (expected=50 em todo dia) * 1.1 = 55.
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    expect(screen.getByText('55 kWh')).toBeInTheDocument()
    expect(screen.getByText('28 kWh')).toBeInTheDocument()
    expect(screen.getByText('0 kWh')).toBeInTheDocument()
  })

  it('desenha o esperado como uma polilinha tracejada ponto a ponto, porque o esperado muda com o sol de cada dia', () => {
    const daily = [
      buildDaily('2026-07-01', 10, { expected_production_kwh: 20 }),
      buildDaily('2026-07-02', 20, { expected_production_kwh: null, level: null }),
      buildDaily('2026-07-03', 30, { expected_production_kwh: 50 }),
      buildDaily('2026-07-04', 30, { expected_production_kwh: 40 }),
    ]
    const { container } = render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    expect(container.querySelectorAll('line[stroke="var(--color-chart-reference)"]')).toHaveLength(0)
    const path = container.querySelector('path[stroke="var(--color-chart-reference)"]')
    expect(path).toBeInTheDocument()
    expect(path).toHaveAttribute('stroke-dasharray', '6 4')
    // Um trecho por sequência de dias com esperado: o dia sem esperado
    // interrompe a linha em vez de ligar 20 a 50 por cima dele.
    const d = path?.getAttribute('d') ?? ''
    expect(d.match(/M/g)).toHaveLength(2)
    // O dia 1 está isolado (o dia 2 não tem esperado): vira um traço curto
    // dentro da coluna dele, não um `M` solto que não pinta nada.
    expect(d.startsWith('M0.2 ')).toBe(true)
    expect(d).toMatch(/^M0\.2 \S+ L0\.8 /)

    expect(screen.getByText('Esperado para o sol de cada dia')).toBeInTheDocument()
  })

  it('mostra o esperado mesmo com um único dia no histórico, como traço curto na coluna do dia', () => {
    const daily = [buildDaily('2026-07-01', 10, { expected_production_kwh: 20 })]
    const { container } = render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    const d = container.querySelector('path[stroke="var(--color-chart-reference)"]')?.getAttribute('d') ?? ''
    expect(d).toMatch(/^M0\.2 (\S+) L0\.8 \1$/)
  })

  it('desenha uma linha de média da janela exibida, rotulada no próprio gráfico — sem repetir o valor no painel do dia', () => {
    const { container } = render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    expect(screen.getByText('Média da janela exibida')).toBeInTheDocument()
    expect(screen.getByText('Média 20')).toBeInTheDocument()
    // ADR-077, decisão 15: a média do recorte aparece uma vez (rótulo da linha).
    const liveRegion = document.querySelector('[aria-live="polite"]') as HTMLElement
    expect(within(liveRegion).queryByText(/Média da janela exibida/)).not.toBeInTheDocument()
    expect(screen.getByText('1 dia abaixo da média')).toBeInTheDocument()
    expect(screen.getByText('Vs. média: +50%')).toBeInTheDocument()
    expect(container.querySelector('line[stroke="var(--color-brand-primary)"]')).toBeInTheDocument()
  })

  it('não desenha a linha de referência esperada quando expectedAvailable é false, mas as barras de produção real continuam', () => {
    const { container } = render(
      <ProductionHistoryChart daily={DAILY} currentStreakDays={0} expectedAvailable={false} />
    )

    expect(container.querySelectorAll('path[stroke-dasharray]')).toHaveLength(0)
    expect(container.querySelectorAll('line[stroke="var(--color-chart-reference)"]')).toHaveLength(0)
    expect(screen.queryByText('Esperado para o sol de cada dia')).not.toBeInTheDocument()
    // As barras de produção real continuam presentes.
    expect(screen.getByRole('slider')).toBeInTheDocument()
  })

  it('o painel do dia mostra o esperado do próprio dia, junto da produção real e do desvio do backend', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    const liveRegion = document.querySelector('[aria-live="polite"]') as HTMLElement
    expect(within(liveRegion).getByText(/Esperado:/)).toBeInTheDocument()
    expect(within(liveRegion).getByText('50 kWh')).toBeInTheDocument()
    expect(within(liveRegion).getByText(/Real:/)).toBeInTheDocument()
    expect(within(liveRegion).getByText(/Desvio:/)).toBeInTheDocument()
    expect(screen.queryByText('Esperado 50')).not.toBeInTheDocument()
  })

  it('o texto acessível (aria-valuetext) do dia ativo descreve o esperado para o sol daquele dia', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    const slider = screen.getByRole('slider')
    expect(slider).toHaveAttribute(
      'aria-valuetext',
      '03/07: 30 kWh produzidos. Esperado para o sol do dia: 50 kWh. Nível: Normal.'
    )
  })
})

describe('ProductionHistoryChart — classificação por dia permanece inalterada pela correção de rótulo/desenho (T5)', () => {
  it('mostra, para cada dia navegado, exatamente o nível e a severidade que o backend calculou em `level` — a mudança de rótulo/linha do "esperado" não recalcula nem reclassifica nada no cliente', () => {
    // Três dias com níveis distintos vindos prontos do backend (mesmo valor
    // escalar de `expected_production_kwh` em todos, como no payload real —
    // ver `anomaly_service.py:145-171` — mas `level`/`deviation_percent` já
    // diferem por dia, calculados por `assess_daily_performance` no backend,
    // não recalculados aqui).
    const mixedLevels: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 48, { level: 'NORMAL', deviation_percent: -4 }),
      buildDaily('2026-07-02', 35, { level: 'ATTENTION', deviation_percent: -30 }),
      buildDaily('2026-07-03', 15, { level: 'CRITICAL', deviation_percent: -70 }),
    ]

    render(<ProductionHistoryChart daily={mixedLevels} currentStreakDays={0} />)

    const slider = screen.getByRole('slider')
    const liveRegion = document.querySelector('[aria-live="polite"]') as HTMLElement

    // Dia 3 (índice 2) é o padrão inicial — nível CRÍTICO, como veio do backend.
    expect(within(liveRegion).getByText('Crítico')).toBeInTheDocument()

    slider.focus()
    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(slider).toHaveAttribute('aria-valuenow', '1')
    expect(within(liveRegion).getByText('Atenção')).toBeInTheDocument()

    fireEvent.keyDown(slider, { key: 'ArrowLeft' })
    expect(slider).toHaveAttribute('aria-valuenow', '0')
    expect(within(liveRegion).getByText('Normal')).toBeInTheDocument()
  })
})

describe('ProductionHistoryChart — rendimento do dia ativo (plano T7: valor pronto do backend, nunca recalculado)', () => {
  it('mostra rendimento e desvio do dia ativo lendo `yield_kwh_per_kwh_m2`/`yield_deviation_from_median_percent` prontos, sem recomputar', () => {
    const daily: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, {
        irradiation_kwh_m2: 4,
        yield_kwh_per_kwh_m2: 2.5,
        yield_deviation_from_median_percent: 25,
        diagnostics: [],
      }),
    ]

    render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    const liveRegion = document.querySelector('[aria-live="polite"]') as HTMLElement
    expect(within(liveRegion).getByText('Rendimento:')).toBeInTheDocument()
    expect(within(liveRegion).getByText('2,5 kWh por kWh/m²')).toBeInTheDocument()
    expect(within(liveRegion).getByText(/\(\+25% vs\. mediana dos 30 dias\s+anteriores\)/)).toBeInTheDocument()
  })

  it('não mostra a linha de rendimento quando o dia não tem rendimento calculável (sem irradiância ou sem produção positiva)', () => {
    const daily: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, {
        irradiation_kwh_m2: null,
        yield_kwh_per_kwh_m2: null,
        yield_deviation_from_median_percent: null,
        diagnostics: [],
      }),
    ]

    render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    const liveRegion = document.querySelector('[aria-live="polite"]') as HTMLElement
    expect(within(liveRegion).queryByText('Rendimento:')).not.toBeInTheDocument()
  })
})

describe('ProductionHistoryChart — temperatura do dia ativo (plano T7b, P2: dado servido e antes descartado)', () => {
  it('mostra a temperatura média do dia ativo, com unidade °C sempre visível', () => {
    const daily: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, { temperature_mean_c: 31.5 }),
    ]

    render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    const liveRegion = document.querySelector('[aria-live="polite"]') as HTMLElement
    expect(within(liveRegion).getByText('Temperatura média:')).toBeInTheDocument()
    expect(within(liveRegion).getByText('31,5 °C')).toBeInTheDocument()
  })

  it('não mostra a linha de temperatura quando o dia não tem leitura de clima (indisponibilidade explícita, nunca 0 fabricado)', () => {
    const daily: AnomalyDailyPoint[] = [
      buildDaily('2026-07-01', 10, { temperature_mean_c: null }),
    ]

    render(<ProductionHistoryChart daily={daily} currentStreakDays={0} />)

    const liveRegion = document.querySelector('[aria-live="polite"]') as HTMLElement
    expect(within(liveRegion).queryByText('Temperatura média:')).not.toBeInTheDocument()
  })
})

describe('ProductionHistoryChart — sem decoração (ADR-077) e seleção distinta do foco', () => {
  it('nenhuma barra tem gradiente/brilho em estilo inline', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    for (const bar of screen.getAllByTestId('production-history-bar')) {
      expect(bar.getAttribute('style') ?? '').not.toMatch(/gradient/)
    }
  })

  it('marca o dia ativo com um único traço sob a barra, sem anel (o anel fica para o foco de teclado)', () => {
    render(<ProductionHistoryChart daily={DAILY} currentStreakDays={0} />)

    expect(screen.getAllByTestId('production-history-active-marker')).toHaveLength(1)
    for (const bar of screen.getAllByTestId('production-history-bar')) {
      expect(bar.className).not.toMatch(/\bring-2\b/)
    }
  })
})
