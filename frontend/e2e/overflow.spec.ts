// Guarda contra rolagem horizontal no celular (achado V-7).
//
// O painel inteiro rolava de lado no mobile: o documento media 750 px numa
// viewport de 412 px. A causa era o `<aside>` do AppShell sem `min-w-0` — item
// de grid tem `min-width: auto` e não encolhe abaixo da largura intrínseca do
// conteúdo, e o menu de módulos é um scroller de 4 itens com `min-w-[9.25rem]`
// cada. O `<main>` ao lado já tinha a proteção; o `<aside>` ficou sem.
//
// Ninguém percebeu porque nenhum teste olhava a largura da página, e a captura
// visual só passou a existir dias antes. As imagens do mobile saíam com 1922 px
// de largura — quase o dobro do esperado — e isso não chamava atenção sem alguém
// dividir pelo `deviceScaleFactor`.
//
// Rolagem lateral no celular é pior que vertical: some com conteúdo fora da tela
// sem sinal visível. Por isso esta é asserção, não relatório.
import { expect, test } from '@playwright/test'

import {
  anomalyPayload,
  deviceDailyStatusPayload,
  maintenanceEventsPayload,
  dayCurvePayload,
  executivePayload,
  financialReturnUnavailablePayload,
  monthlyHistoryPayload,
  photovoltaicSummaryPayload,
  singlePlant,
} from '../src/test/dashboardFixtures'
import { investorAvailablePayload } from '../src/test/investorFixtures'
import { expansionAvailablePayload } from '../src/test/expansionFixtures'
import { backtestAvailablePayload } from '../src/test/backtestFixtures'
import { forecastAvailablePayload } from '../src/test/forecastFixtures'

const MODULOS = ['Início', 'Energia', 'Dinheiro', 'Minha usina'] as const

test.describe('layout não rola de lado', () => {
  test.skip(({ isMobile }) => !isMobile, 'específico de viewport estreita')

  test('nenhum módulo estoura a largura da viewport', async ({ page }) => {
    test.setTimeout(120_000)

    await page.route(
      (url) => url.pathname.startsWith('/api/'),
      (rota) => rota.fulfill({ status: 200, contentType: 'application/json', body: '{}' })
    )
    const rotas: Array<[string, unknown]> = [
      ['**/auth/login', { access_token: 'x', refresh_token: 'x' }],
      [
        '**/plants',
        { count: 1, items: [{ id: singlePlant.id, name: singlePlant.name, installed_power_kwp: null }] },
      ],
      ['**/energy/executive/latest*', executivePayload],
      ['**/energy/anomalies/latest*', anomalyPayload],
      ['**/photovoltaic/summary*', photovoltaicSummaryPayload],
      ['**/energy/financial-return/latest*', financialReturnUnavailablePayload],
      ['**/devices/daily-status*', deviceDailyStatusPayload],
      ['**/maintenance/events*', maintenanceEventsPayload],
      ['**/day-curve*', dayCurvePayload],
      ['**/reports/monthly/history*', monthlyHistoryPayload],
      ['**/plants/*/provider-account', {
        status: 'CONECTADA',
        provider: 'NEPVIEWER',
        login_hint: 'cl***@example.com',
        connected_at: '2026-10-29T18:44:00Z',
        last_success_at: '2026-10-30T09:07:00Z',
        last_failure_at: null,
        devices_found: null,
      }],
      ['**/billing/pending*', { count: 0, items: [] }],
      ['**/energy/investor/latest*', investorAvailablePayload],
      ['**/energy/expansion/latest*', expansionAvailablePayload],
    ['**/energy/backtest/latest*', backtestAvailablePayload],
    ['**/energy/forecast/latest*', forecastAvailablePayload],
    ['**/device-operating-periods', [{ device_id: 'device-1', active_from: '2025-09-01', retired_on: null }]],
    [
      '**/devices/*/capacity-evidence',
      [
        {
          id: 'evidence-1',
          device_id: 'device-1',
          valid_from: '2025-09-01',
          valid_until: '2026-09-01',
          max_ac_output_kw: '5.000',
          evidence_ref: 'Documento com referência bem longa para testar quebra de linha sem rolagem lateral no celular',
          timezone: 'America/Sao_Paulo',
        },
      ],
    ],
      [
        '**/plants/*/setup',
        {
          plant_id: singlePlant.id,
          name: singlePlant.name,
          technical: {
            plant_id: singlePlant.id,
            dc_capacity_kwp: null,
            ac_capacity_kw: null,
            array_tilt_degrees: null,
            array_azimuth_degrees: null,
            module_technology: null,
            commissioned_on: null,
            devices: [{ device_id: 'device-1', serial_number: 'INV-5K-0001-NUMERO-DE-SERIE-LONGO', dc_capacity_kwp: null, ac_capacity_kw: null }],
          },
          latitude: null,
          longitude: null,
          financial: { plant_id: singlePlant.id, investment_amount_brl: null, investment_recorded_on: null },
          confirmed_bills: 0,
          pending_bills: 0,
          items: ['LOCATION', 'DC_CAPACITY', 'COMMISSIONED_ON', 'ORIENTATION', 'MODULE_TECHNOLOGY', 'INVESTMENT', 'CONFIRMED_BILL'].map(
            (key) => ({ key, done: false })
          ),
          completed: 0,
          total: 7,
        },
      ],
    ]
    // ADR-102: sem cookie de sessão, o refresh do carregamento responde 401.
    await page.route('**/api/auth/refresh', (r) => r.fulfill({ status: 401, contentType: 'application/json', body: '{}' }))
    for (const [padrao, corpo] of rotas) {
      await page.route(padrao, (r) =>
        r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(corpo) })
      )
    }

    await page.goto('/login')
    await page.getByLabel(/usuári|usuario/i).fill('operador')
    await page.getByLabel(/senha/i).fill('guarda')
    await page.getByRole('button', { name: /entrar/i }).click()
    await page.waitForURL('**/dashboard/**')

    for (const rotulo of MODULOS) {
      const link = page.getByRole('navigation', { name: 'Seções do painel' }).getByRole('link', { name: rotulo, exact: true })
      await link.scrollIntoViewIfNeeded()
      await link.click({ force: true })
      await expect(page.getByRole('main')).toBeVisible()
      // Seções sob demanda (ex.: potência AC comprovada em Minha usina) entram
      // depois do clique; medir antes delas não testaria nada. Vale para o
      // build base e para o candidato.
      await expect(page.locator('.animate-pulse')).toHaveCount(0, { timeout: 15_000 })

      const medida = await page.evaluate(() => ({
        viewport: document.documentElement.clientWidth,
        documento: document.documentElement.scrollWidth,
        // Nomear o culpado poupa a investigação inteira de quem quebrar isto.
        culpados: Array.from(document.querySelectorAll('*'))
          .filter((el) => el.getBoundingClientRect().width > document.documentElement.clientWidth + 1)
          .slice(0, 3)
          .map((el) => `<${el.tagName.toLowerCase()} class="${String(el.className).slice(0, 60)}">`),
      }))

      expect(
        medida.documento,
        `${rotulo}: documento tem ${medida.documento}px numa viewport de ${medida.viewport}px. ` +
          `Elementos estourando: ${medida.culpados.join(' ') || '(nenhum identificado)'}. ` +
          'Item de grid/flex precisa de min-w-0 para encolher — ver AppShell.tsx.'
      ).toBeLessThanOrEqual(medida.viewport)
    }

    // Detalhes técnicos (aba de Energia, ADR-083; abas no topo no padrão de
    // painel 2026-12): mesma guarda.
    await page.getByRole('navigation', { name: 'Seções do painel' }).getByRole('link', { name: 'Energia', exact: true }).click({ force: true })
    const detalhes = page.getByRole('main').getByRole('link', { name: /Detalhes técnicos/ })
    // O MESMO harness roda sobre o build base e sobre o candidato
    // (visual-regression), então só vale o que é verdade nos dois: um link
    // "Detalhes técnicos" dentro de `main` (cartão no fim da tela antes, aba
    // no topo desde o padrão de painel 2026-12) que leva à rota técnica.
    // Volta ao topo e clica sem `force`: no celular, a rolagem herdada do
    // módulo anterior deixava a aba sob o cabeçalho fixo, e o clique forçado
    // acertava o cabeçalho; sem `force` o Playwright recusa alvo coberto.
    await page.evaluate(() => window.scrollTo(0, 0))
    await detalhes.click()
    await expect(page).toHaveURL(/\/energia\/tecnico/)
    await expect(page.getByRole('heading', { level: 2, name: 'Resumo técnico' })).toBeVisible()
    const larguras = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      documento: document.documentElement.scrollWidth,
    }))
    expect(larguras.documento, 'Detalhes técnicos: rolagem lateral').toBeLessThanOrEqual(larguras.viewport)

    // "Como calculamos" (subpágina de Dinheiro, ADR-086): fórmulas em fonte
    // mono são o risco de estourar a largura no celular.
    await page.getByRole('navigation', { name: 'Seções do painel' }).getByRole('link', { name: 'Dinheiro', exact: true }).click({ force: true })
    // Aba no topo desde o padrão de painel (antes: cartão no fim). Topo antes
    // do clique forçado, para não acertar o cabeçalho fixo; as asserções
    // abaixo valem nos dois builds (referência e candidato).
    await page.evaluate(() => window.scrollTo(0, 0))
    const metodo = page.getByRole('main').getByRole('link', { name: /Como calculamos/ })
    await metodo.scrollIntoViewIfNeeded()
    await metodo.click({ force: true })
    await expect(page).toHaveURL(/\/como-calculamos/)
    await expect(page.getByRole('heading', { level: 2, name: 'De onde vem cada número' })).toBeVisible()
    const larguras2 = await page.evaluate(() => ({
      viewport: document.documentElement.clientWidth,
      documento: document.documentElement.scrollWidth,
    }))
    expect(larguras2.documento, 'Como calculamos: rolagem lateral').toBeLessThanOrEqual(larguras2.viewport)
  })
})
