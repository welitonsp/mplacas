// Captura das telas reais do painel, com a API interceptada.
//
// Por que interceptar em vez de subir o backend: as telas precisam de dados
// para existir, mas o objetivo aqui é ver o LAYOUT, não validar o servidor. Com
// payload fixo, a mesma tela sai igual em qualquer máquina e qualquer dia — se
// a captura mudar, foi o frontend que mudou.
//
// As fixtures são as mesmas de `src/test/dashboardFixtures.ts`, já usadas pelos
// testes de componente. Manter uma fonte só evita a captura mostrar um estado
// que nenhum teste cobre.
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

// Rótulo do menu, não segmento de URL: a navegação é feita CLICANDO, nunca com
// `page.goto`. A sessão vive só em memória (ADR-073), então recarga completa a
// descarta e o app volta para o login — a primeira versão desta captura fazia
// `goto` e gravou quatro vezes a tela de "Sua sessão foi encerrada", com os
// testes passando. Captura errada com teste verde é pior que teste vermelho.
//
// `abrir`: subpágina alcançada por um link dentro da aba (ADR-083 — os detalhes
// técnicos moram dentro de Energia, sem item próprio no menu; desde o padrão de
// painel 2026-12 o link é a aba "Detalhes técnicos" no topo de Energia).
const MODULOS: ReadonlyArray<{ rotulo: string; nome: string; abrir?: RegExp }> = [
  { rotulo: 'Início', nome: 'inicio' },
  { rotulo: 'Energia', nome: 'energia' },
  { rotulo: 'Energia', nome: 'tecnico', abrir: /Detalhes técnicos/ },
  { rotulo: 'Dinheiro', nome: 'dinheiro' },
  { rotulo: 'Dinheiro', nome: 'como-calculamos', abrir: /Como calculamos/ },
  { rotulo: 'Minha usina', nome: 'minha-usina' },
]

/** Responde a cada endpoint que o painel consome, sem tocar em rede real. */
async function interceptarApi(page: import('@playwright/test').Page) {
  const rotas: Array<[string, unknown]> = [
    ['**/auth/login', { access_token: 'captura', token_type: 'bearer' }],
    // Formato de REDE, não o pós-parse. `singlePlant` das fixtures é o objeto
    // já parseado (camelCase, sem envelope), porque os testes de componente
    // mockam `fetchPlants` no nível de módulo e nunca exercitam o fio. Aqui a
    // resposta passa por `parsePlantsResponse`, que exige envelope `{count,
    // items}` e `installed_power_kwp` em snake_case — servir o formato errado
    // rendia "Resposta inválida da API." nos quatro módulos.
    [
      '**/plants',
      {
        count: 1,
        items: [
          {
            id: singlePlant.id,
            name: singlePlant.name,
            installed_power_kwp: singlePlant.installedPowerKwp,
          },
        ],
      },
    ],
    // Ciclo coerente com a fatura real de set/2026 (ver
    // `BillComparisonCard`), para a captura mostrar "conta com e sem a usina".
    [
      '**/energy/executive/latest*',
      {
        ...executivePayload,
        current_cycle: {
          ...executivePayload.current_cycle,
          reference_month: '2026-09',
          indicators: {
            ...executivePayload.current_cycle.indicators,
            cycle_production_kwh: '400.000',
            imported_kwh: '221',
            injected_kwh: '235',
            estimated_self_consumption_kwh: '165.000',
            estimated_total_consumption_kwh: '386.000',
            bill_energy_component_brl: '40.01',
            total_amount_brl: '70.22',
            public_lighting_brl: '30.21',
            tariff_with_taxes_brl_kwh: '0.787589',
            tariff_without_taxes_brl_kwh: '0.613030',
            credit_balance_kwh: '17.98',
            estimated_savings_brl: '264.00',
            compensated_kwh: '221',
            excess_credit_kwh: '14.000',
            bill_without_solar_brl: '334.22',
            credit_balance_value_brl: '11.01',
            modeled_bill_brl: '68.91',
            bill_model_difference_brl: '1.31',
          },
        },
      },
    ],
    // Com rendimento do período, para a captura mostrar a "Leitura do
    // período" em paisagem (Produção diária + Rendimento lado a lado).
    [
      '**/energy/anomalies/latest*',
      { ...anomalyPayload, period_yield_kwh_per_kwh_m2: '4.12', period_yield_sample_days: 3 },
    ],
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
    // Cadastro parcial (4 de 7), para a captura mostrar itens feitos e pendentes.
    [
      '**/plants/*/setup',
      {
        plant_id: singlePlant.id,
        name: singlePlant.name,
        technical: {
          plant_id: singlePlant.id,
          dc_capacity_kwp: '4.400',
          ac_capacity_kw: null,
          array_tilt_degrees: null,
          array_azimuth_degrees: null,
          module_technology: 'MONOCRYSTALLINE_SILICON',
          commissioned_on: '2025-09-01',
          // DQ-003: um inversor com potências declaradas, para a captura mostrar
          // AC e DC lado a lado e o histórico de potência AC comprovada.
          devices: [
            { device_id: 'device-1', serial_number: 'INV-5K-0001', dc_capacity_kwp: '4.400', ac_capacity_kw: '5.000' },
          ],
        },
        latitude: null,
        longitude: null,
        // Coerente com `financialReturnUnavailablePayload` (INVESTMENT_NOT_REGISTERED):
        // antes o cadastro dizia "investido R$ 11.200,00" enquanto Início e Dinheiro
        // pediam para cadastrar — a captura mostrava um estado que não existe.
        financial: { plant_id: singlePlant.id, investment_amount_brl: null, investment_recorded_on: null },
        confirmed_bills: 0,
        pending_bills: 1,
        items: [
          { key: 'LOCATION', done: false },
          { key: 'DC_CAPACITY', done: true },
          { key: 'COMMISSIONED_ON', done: true },
          { key: 'ORIENTATION', done: false },
          { key: 'MODULE_TECHNOLOGY', done: true },
          { key: 'INVESTMENT', done: false },
          { key: 'CONFIRMED_BILL', done: false },
        ],
        completed: 3,
        total: 7,
      },
    ],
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
          evidence_ref: 'Datasheet do inversor e parecer de acesso',
          timezone: 'America/Sao_Paulo',
        },
      ],
    ],
    // Uma fatura aguardando conferência, para a captura mostrar o card
    // "Faturas de energia" do Financeiro no estado mais rico.
    [
      '**/billing/pending*',
      {
        count: 1,
        items: [
          {
            id: 'bill-captura',
            plant_id: 'plant-1',
            distributor: 'EQUATORIAL_GO',
            reference_month: '2026-09',
            cycle_start: '2026-08-17',
            cycle_end: '2026-09-14',
            billed_days: 29,
            imported_kwh: '221.00',
            injected_kwh: '221.00',
            compensated_kwh: '221.00',
            credit_balance_kwh: '17.98',
            total_amount_brl: '70.22',
            public_lighting_brl: '30.21',
            generation_cycle_kwh: '235.00',
            tariff_with_taxes_brl_kwh: '0.787589',
            tariff_without_taxes_brl_kwh: '0.613030',
            wire_b_tariff_brl_kwh: '0.175126',
            status: 'PENDING_REVIEW',
            created_at: null,
            reviewed_at: null,
          },
        ],
      },
    ],
  ]

  // O catch-all vem PRIMEIRO de propósito: o Playwright resolve rotas em ordem
  // INVERSA de registro, então a última registrada tem precedência. Registrado
  // por último, este bloco interceptava até `/auth/login` e devolvia 404 — o
  // login falhava e as 4 telas do painel nunca eram alcançadas.
  //
  // Ele existe para que um endpoint novo, não previsto abaixo, apareça como
  // estado de erro na captura em vez de vazar para a rede e morrer em timeout.
  await page.route(
    (url) => url.pathname.startsWith('/api/'),
    (rota) => rota.fulfill({ status: 404, contentType: 'application/json', body: '{}' })
  )

  // ADR-102: sem cookie de sessão, o refresh do carregamento responde 401.

  await page.route('**/api/auth/refresh', (r) => r.fulfill({ status: 401, contentType: 'application/json', body: '{}' }))

  for (const [padrao, corpo] of rotas) {
    await page.route(padrao, (rota) =>
      rota.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(corpo),
      })
    )
  }
}

/**
 * Textos visíveis abaixo de `minimoPx` (achado 8/14 da auditoria visual de
 * 28/10/2026). O painel tem piso de 12 px; esta guarda impede que um
 * `text-[11px]` volte sem ninguém notar. Devolve amostras legíveis para o erro.
 */
async function textosPequenos(page: import('@playwright/test').Page, minimoPx = 12, ignorar?: string) {
  return page.evaluate(({ minimo, ignorar }) => {
    const achados: string[] = []
    const percurso = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    let no: Node | null
    while ((no = percurso.nextNode())) {
      const texto = (no.textContent ?? '').trim()
      const el = no.parentElement
      if (!texto || !el) continue
      const caixa = el.getBoundingClientRect()
      const estilo = getComputedStyle(el)
      if (caixa.width === 0 || caixa.height === 0 || estilo.visibility === 'hidden' || estilo.display === 'none') continue
      if (el.closest('.sr-only')) continue
      if (ignorar && el.closest(ignorar)) continue
      const tamanho = parseFloat(estilo.fontSize)
      if (tamanho < minimo) achados.push(`${tamanho}px: ${texto.slice(0, 40)}`)
    }
    return achados
  }, { minimo: minimoPx, ignorar })
}

/**
 * Controles do painel com menos de 44 px de altura (auditoria visual, itens 5
 * e 15; mínimo da skill `wcag-aa` do projeto). Fica de fora o que a WCAG 2.5.8
 * também isenta: link dentro de frase (`<p>`, `<li>`, `<dd>`), elemento
 * visualmente escondido (`sr-only`, 1 px) e o que está dentro de ilustração.
 */
async function controlesPequenos(page: import('@playwright/test').Page) {
  return page.evaluate(() => {
    const achados: string[] = []
    for (const el of Array.from(document.querySelectorAll('button, a[href], input:not([type=hidden]), select, textarea, summary'))) {
      const caixa = el.getBoundingClientRect()
      const estilo = getComputedStyle(el)
      if (caixa.width <= 1 || caixa.height <= 1 || estilo.visibility === 'hidden' || estilo.display === 'none') continue
      if (el.closest('.sr-only, [role="img"]')) continue
      if (el.tagName === 'A' && el.closest('p, li, dd') && estilo.display === 'inline') continue
      if (caixa.height < 44) achados.push(`${Math.round(caixa.width)}x${Math.round(caixa.height)} ${(el.textContent || el.getAttribute('aria-label') || el.tagName).trim().slice(0, 30)}`)
    }
    return achados
  })
}

/** Tamanhos de letra distintos entre os textos visíveis (escala: até 7 por tela). */
async function tamanhosDeLetra(page: import('@playwright/test').Page) {
  return page.evaluate(() => {
    const tamanhos = new Set<string>()
    const percurso = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT)
    let no: Node | null
    while ((no = percurso.nextNode())) {
      const el = no.parentElement
      if (!el || !(no.textContent ?? '').trim()) continue
      const caixa = el.getBoundingClientRect()
      if (caixa.width <= 1 || caixa.height <= 1 || el.closest('.sr-only, [role="img"]')) continue
      tamanhos.add(getComputedStyle(el).fontSize)
    }
    return [...tamanhos].sort((a, b) => parseFloat(a) - parseFloat(b))
  })
}

async function autenticar(page: import('@playwright/test').Page) {
  await page.goto('/login')
  await page.getByLabel(/usuári|usuario/i).fill('operador')
  await page.getByLabel(/senha/i).fill('senha-de-captura')
  await page.getByRole('button', { name: /entrar/i }).click()
  await page.waitForURL('**/dashboard/**', { timeout: 15_000 })
}

// Same runner, browser, fixtures and test harness for the approved base and PR.
async function capture(
  page: import('@playwright/test').Page,
  info: import('@playwright/test').TestInfo,
  name: string,
) {
  const options = { fullPage: true, animations: 'disabled', caret: 'hide' } as const
  await page.screenshot({ ...options, path: `e2e/capturas/${info.project.name}/${name}` })
  if (process.env.MPLACAS_VISUAL_COMPARE === '1') {
    await expect.soft(page).toHaveScreenshot(name, {
      ...options,
      threshold: 0.15,
      maxDiffPixelRatio: 0.001,
      timeout: 15_000,
    })
  }
}

test.describe('captura das telas', () => {
  test.beforeEach(async ({ page }) => {
    // Rolagem instantânea durante a captura. O `reducedMotion: 'reduce'` do
    // config cobre transição CSS, mas não `scroll-behavior`, e no mobile o menu
    // de módulos é um scroller horizontal: com rolagem animada o Playwright
    // encontra o link "sempre em movimento" e a ação de clique expira.
    //
    // É ajuste de determinismo da captura, não mudança de produto — a rolagem
    // suave da landing continua valendo para quem usa o site.
    await page.addInitScript(() => {
      const estilo = document.createElement('style')
      // Rolagem instantânea e zero animação. Duas razões:
      //
      // 1. Determinismo da imagem: sem isto a captura pega um quadro no meio de
      //    transição e a mesma tela sai diferente a cada execução.
      // 2. Estabilidade da ação: o link do menu tem `transition-all
      //    duration-200` com `hover:-translate-y-0.5`. No mobile, o Playwright
      //    encontrava o elemento sempre em movimento e o clique expirava.
      estilo.textContent =
        '*, *::before, *::after {' +
        ' scroll-behavior: auto !important;' +
        ' transition: none !important;' +
        ' animation: none !important;' +
        ' }'
      document.documentElement.appendChild(estilo)
    })
    await page.clock.setFixedTime(new Date('2026-11-01T15:00:00Z'))
    await interceptarApi(page)
  })

  test('pagina publica', async ({ page }, info) => {
    await page.goto('/')
    // A landing usa Manrope e Space Grotesk; esperar as fontes evita capturar
    // o quadro em que o texto ainda está no fallback (`font-display: swap`).
    await page.evaluate(() => document.fonts.ready)
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible()
    // Piso de 12 px também na landing (PR 10 do refinamento). A prévia
    // ilustrativa do painel (`role="img"`) é ilustração, não texto de leitura.
    expect(await textosPequenos(page, 12, '.dashboard-mockup')).toEqual([])
    // Identidade da ADR-077 na landing (ADR-090): nenhum rótulo em CAIXA ALTA
    // por CSS e a ação primária no marinho do tema escuro do painel.
    const emCaixaAlta = await page.evaluate(() =>
      Array.from(document.querySelectorAll('.site-shell *'))
        .filter((el) => getComputedStyle(el).textTransform === 'uppercase' && (el.textContent ?? '').trim())
        .map((el) => (el.textContent ?? '').trim().slice(0, 30)),
    )
    expect(emCaixaAlta).toEqual([])
    await expect(page.locator('.hero-actions .button--primary')).toHaveCSS('background-color', 'rgb(122, 174, 219)')
    // O item "Avaliar minha usina" do menu é só do celular (`.site-nav__mobile-cta`).
    if (!info.project.use.isMobile) {
      await expect(page.locator('.site-nav__mobile-cta')).toBeHidden()
    }

    await capture(page, info, 'publica.png')
  })

  test('login', async ({ page }, info) => {
    await page.goto('/login')
    await page.evaluate(() => document.fonts.ready)
    await expect(page.getByRole('button', { name: /entrar/i })).toBeVisible()
    expect(await textosPequenos(page)).toEqual([])

    await capture(page, info, 'login.png')
  })

  test('painel — os modulos', async ({ page }, info) => {
    await autenticar(page)

    for (const modulo of MODULOS) {
      // No mobile o menu de módulos é um scroller horizontal (`lg:overflow-visible`
      // no DashboardNav), e a partir do terceiro item o link nasce fora da
      // viewport. Trazer para a área visível antes de clicar evita depender do
      // auto-scroll no limite do tempo de ação.
      const link = page.getByRole('navigation', { name: 'Seções do painel' }).getByRole('link', { name: modulo.rotulo, exact: true })
      await link.scrollIntoViewIfNeeded()
      // `force` pula a checagem de estabilidade do Playwright, e isso é
      // deliberado. No mobile o menu é um scroller horizontal (`overflow-x-auto`
      // no DashboardNav) e o par rolar/reposicionar mantém o link em movimento
      // por tempo suficiente para a ação expirar — sem que haja defeito algum.
      //
      // A checagem de acionabilidade é a ferramenta errada aqui: o objetivo é
      // capturar a tela, não validar interação. O que prova que a navegação de
      // fato aconteceu são as asserções ABAIXO — URL e `aria-current` —, e elas
      // falham de verdade se o clique não surtir efeito.
      await link.click({ force: true })
      if (modulo.abrir) {
        const sub = page.getByRole('main').getByRole('link', { name: modulo.abrir })
        // Aba no topo (Energia): com a rolagem herdada do módulo anterior ela
        // ficaria sob o cabeçalho fixo e o clique forçado acertaria o cabeçalho.
        await page.evaluate(() => window.scrollTo(0, 0))
        await sub.scrollIntoViewIfNeeded()
        await sub.click({ force: true })
      }
      await page.evaluate(() => document.fonts.ready)

      // Guarda contra a captura silenciosamente errada: se a sessão cair, o app
      // manda para o login e a imagem sairia da tela errada com o teste verde.
      await expect(page).toHaveURL(new RegExp(`/dashboard/`))
      await expect(page.getByRole('navigation', { name: 'Seções do painel' }).getByRole('link', { name: modulo.rotulo, exact: true })).toHaveAttribute(
        'aria-current',
        'page'
      )

      // Esperar o conteúdo, não um tempo fixo: `waitForTimeout` capturaria o
      // esqueleto de carregamento em máquina lenta e a tela pronta em máquina
      // rápida, tornando a captura não comparável entre execuções.
      // Guarda contra captura de tela de erro: sem isto a imagem sairia com o
      // card "Não foi possível carregar os dados" e o teste passaria — foi
      // exatamente o que aconteceu enquanto o mock de `/plants` servia o
      // formato pós-parse em vez do formato de rede.
      await expect(page.getByText(/Não foi possível carregar/)).toHaveCount(0)
      await expect(page.getByRole('main')).toBeVisible()
      await expect(page.getByText(/carregando/i)).toHaveCount(0, { timeout: 15_000 })
      if (modulo.nome === 'dinheiro') {
        // O painel do investidor é carregado sob demanda (React.lazy): sem
        // esperar o gráfico, a captura sairia sem a seção "Usina × CDI".
        await expect(page.getByRole('img', { name: /Patrimônio em 25 anos/ })).toBeVisible({ timeout: 15_000 })
        // Faturas também carregam sob demanda e ficam no fim da aba (ADR-083).
        await expect(page.getByRole('heading', { name: 'Faturas de energia' })).toBeVisible({ timeout: 15_000 })
      }

      if (modulo.nome === 'energia') {
        // "Último dia contra o esperado", diagnóstico e episódios carregam sob
        // demanda (Suspense). Sem esperar, a captura saía com um vão vazio de
        // ~180 px no lugar delas (auditoria visual de 28/10/2026, achado 8).
        await expect(page.getByRole('heading', { name: 'Último dia contra o esperado' })).toBeVisible({ timeout: 15_000 })
      }

      if (modulo.nome === 'minha-usina') {
        // Potência AC comprovada (DQ-003) carrega sob demanda e lê o histórico
        // do inversor. Esperar o fim de todo esqueleto, não um texto da seção:
        // a referência é capturada com o build base, que não tem a seção.
        await expect(page.locator('.animate-pulse')).toHaveCount(0, { timeout: 15_000 })
      }

      expect(await textosPequenos(page), `texto abaixo de 12 px em ${modulo.nome}`).toEqual([])
      expect(await controlesPequenos(page), `controle abaixo de 44 px em ${modulo.nome}`).toEqual([])
      expect((await tamanhosDeLetra(page)).length, `tamanhos de letra em ${modulo.nome}`).toBeLessThanOrEqual(7)

      await capture(page, info, `painel-${modulo.nome}.png`)
    }
  })
})
