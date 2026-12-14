import { Link } from 'react-router'
import { fetchProviderAccount } from '../../lib/api'
import { usePlantResource } from '../../hooks/usePlantResource'
import { brandLabel, parseProviderAccount } from '../../lib/dashboard/provider-account-contracts'
import { CheckCircle2, Circle, CircleAlert } from 'lucide-react'
import type { PlantSetup, PlantSetupItem, PlantSetupItemKey } from '../../lib/dashboard/plant-setup-contracts'
import { formatCurrency, formatCycleLabel, formatNumber } from '../../lib/format'
import {
  DASHBOARD_FINANCIAL_PATH,
  DASHBOARD_SETUP_CONNECTION_PATH,
  DASHBOARD_SETUP_INSTALLATION_PATH,
  DASHBOARD_SETUP_INVESTMENT_PATH,
} from '../../routes'
import { Card } from '../../components/Card'
import { KpiStrip } from '../../components/KpiStrip'
import type { KpiTileProps } from '../../components/KpiTile'
import { SectionTitle } from '../../components/SectionTitle'
import { SECONDARY_BUTTON } from './plant-setup-form-controls'

// Aba "Resumo" de Minha usina (padrão de painel 2026-12): faixa de 4 números
// no topo, o checklist do cadastro como cartão grande (cada linha com a sua
// ação) e as faturas num cartão ao lado. Os formulários moram nas outras abas.

// Cada item diz o que libera no sistema e leva à aba onde é informado.
const ITEM_COPY: Record<PlantSetupItemKey, { title: string; unlocks: string; to: string }> = {
  LOCATION: {
    title: 'Localização da usina',
    unlocks: 'Clima e sol do local, base da produção esperada.',
    to: `${DASHBOARD_SETUP_CONNECTION_PATH}#localizacao`,
  },
  DC_CAPACITY: {
    title: 'Potência das placas (kWp)',
    unlocks: 'Produção esperada e rendimento por kWp.',
    to: `${DASHBOARD_SETUP_INSTALLATION_PATH}#instalacao`,
  },
  COMMISSIONED_ON: {
    title: 'Mês em que a usina foi ligada',
    unlocks: 'Retorno do investimento e quantos meses de histórico esperar.',
    to: `${DASHBOARD_SETUP_INSTALLATION_PATH}#instalacao`,
  },
  ORIENTATION: {
    title: 'Inclinação e direção das placas',
    unlocks: 'Quanto sol chega de fato nas placas.',
    to: `${DASHBOARD_SETUP_INSTALLATION_PATH}#instalacao`,
  },
  MODULE_TECHNOLOGY: {
    title: 'Tecnologia das placas',
    unlocks: 'Ajuste da produção esperada pela temperatura.',
    to: `${DASHBOARD_SETUP_INSTALLATION_PATH}#instalacao`,
  },
  INVESTMENT: {
    title: 'Valor investido',
    unlocks: 'Retorno do investimento (ROI) e tempo para se pagar.',
    to: `${DASHBOARD_SETUP_INVESTMENT_PATH}#investimento`,
  },
  CONFIRMED_BILL: {
    title: 'Primeira fatura confirmada',
    unlocks: 'Economia real na conta de luz.',
    to: DASHBOARD_FINANCIAL_PATH,
  },
}

function itemOf(setup: PlantSetup, key: PlantSetupItemKey): PlantSetupItem | undefined {
  return setup.items.find((item) => item.key === key)
}

// Selo de origem de um dado do cadastro: estimado pelo sistema na conexão
// (ADR-093 § 7, confira) ou informado pelo dono.
function sourceChip(item: PlantSetupItem | undefined): { text: string; tone: 'warning' | 'neutral' } {
  return item?.needsReview ? { text: 'Estimado', tone: 'warning' } : { text: 'Informado', tone: 'neutral' }
}

export function SetupKpiStrip({ setup }: { setup: PlantSetup }) {
  const toReview = setup.items.filter((item) => item.needsReview).length
  const complete = setup.completed === setup.total
  const commissionedMonth = setup.commissionedOn?.slice(0, 7) ?? null
  const tiles: KpiTileProps[] = [
    {
      label: 'Cadastro',
      state: 'ready',
      value: `${setup.completed} de ${setup.total}`,
      unit: 'itens',
      valueTone: complete && toReview === 0 ? 'success' : 'default',
      chip:
        toReview > 0
          ? { text: 'Confira', tone: 'warning' }
          : complete
            ? { text: 'Completo', tone: 'success' }
            : { text: 'Em andamento', tone: 'neutral' },
      foot: 'Cada item libera uma parte do sistema',
    },
    setup.dcCapacityKwp == null
      ? { label: 'Potência das placas', state: 'unavailable', unavailableText: 'Falta informar, na aba Instalação' }
      : {
          label: 'Potência das placas',
          state: 'ready',
          value: formatNumber(setup.dcCapacityKwp),
          unit: 'kWp',
          chip: sourceChip(itemOf(setup, 'DC_CAPACITY')),
          foot: 'Base da produção esperada',
        },
    commissionedMonth == null
      ? { label: 'Ligada desde', state: 'unavailable', unavailableText: 'Falta informar, na aba Instalação' }
      : {
          label: 'Ligada desde',
          state: 'ready',
          value: formatCycleLabel(commissionedMonth),
          chip: sourceChip(itemOf(setup, 'COMMISSIONED_ON')),
          foot: 'Mês em que a usina começou a gerar',
        },
    setup.investmentAmountBrl == null
      ? { label: 'Valor investido', state: 'unavailable', unavailableText: 'Falta informar, na aba Investimento' }
      : {
          label: 'Valor investido',
          state: 'ready',
          value: formatCurrency(setup.investmentAmountBrl),
          valueTone: 'brand',
          chip: { text: 'Informado', tone: 'neutral' },
          foot: 'Base do retorno, em Dinheiro',
        },
  ]
  return <KpiStrip id="setup-kpis-heading" heading="Resumo do cadastro" tiles={tiles} />
}

export function SetupChecklist({ setup }: { setup: PlantSetup }) {
  const percent = setup.total > 0 ? Math.round((setup.completed / setup.total) * 100) : 0
  const complete = setup.completed === setup.total
  // ADR-093 § 7: item estimado conta como feito, mas não como "pronto".
  const toReview = setup.items.filter((item) => item.needsReview).length
  return (
    <section aria-labelledby="setup-checklist-heading" className="md:col-span-6 lg:col-span-8">
      <SectionTitle as="h2" id="setup-checklist-heading">
        Itens do cadastro
      </SectionTitle>
      <Card className="sm:p-6">
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
          {toReview > 0
            ? `${toReview === 1 ? '1 item foi estimado' : `${toReview} itens foram estimados`} pelo sistema: confira.`
            : complete
              ? 'Tudo pronto: o sistema tem o que precisa.'
              : 'Cada item libera uma parte do sistema.'}
        </p>
        {/* Barra em degradê, no espírito da "linha de energia" dos cartões de
            número (toque futurista do padrão). Começa no verde de TEXTO, não
            no verde solar: o solar dá 2,96:1 sobre o trilho, e uma barra de
            progresso precisa de 3:1 (WCAG 1.4.11). O valor também está em
            texto, no cartão "Cadastro" acima, e nos atributos da barra. */}
        <div
          className="mt-3 h-2 w-full overflow-hidden rounded-full bg-[var(--color-chart-track)]"
          role="progressbar"
          aria-label="Progresso do cadastro"
          aria-valuemin={0}
          aria-valuemax={setup.total}
          aria-valuenow={setup.completed}
        >
          <div
            data-testid="setup-progress-fill"
            className="h-full rounded-full"
            style={{
              width: `${percent}%`,
              backgroundImage: 'linear-gradient(90deg, var(--color-success-text), var(--color-brand-primary))',
            }}
          />
        </div>

        <ul className="mt-4 divide-y divide-[var(--color-border)]" aria-label="Itens do cadastro">
          {setup.items.map((item) => {
            const copy = ITEM_COPY[item.key]
            const Icon = item.needsReview ? CircleAlert : item.done ? CheckCircle2 : Circle
            return (
              <li key={item.key} className="flex items-start gap-3 py-3">
                <Icon
                  aria-hidden="true"
                  className={`mt-0.5 h-5 w-5 shrink-0 ${
                    item.needsReview
                      ? 'text-[var(--color-warning)]'
                      : item.done
                        ? 'text-[var(--color-success)]'
                        : 'text-[var(--color-gray-400)]'
                  }`}
                />
                <div className="min-w-0 flex-1">
                  <p className="text-sm font-semibold text-[var(--color-text-primary)]">
                    {copy.title}
                    <span className="sr-only">
                      {item.needsReview ? ': estimado, confira' : item.done ? ': informado' : ': pendente'}
                    </span>
                    {item.needsReview && (
                      <span
                        aria-hidden="true"
                        className="ml-2 inline-flex items-center rounded-full bg-[var(--color-warning-light)] px-2 py-0.5 text-xs font-semibold text-[var(--color-warning-text)]"
                      >
                        Estimado — confira
                      </span>
                    )}
                  </p>
                  <p className="text-[13px] leading-5 text-[var(--color-text-secondary)]">Libera: {copy.unlocks}</p>
                </div>
                {(!item.done || item.needsReview) && (
                  <Link
                    to={copy.to}
                    className="inline-flex min-h-[44px] shrink-0 items-center rounded-md px-3 text-[13px] font-semibold text-[var(--color-brand-primary)] underline-offset-2 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
                  >
                    {item.needsReview ? 'Conferir' : 'Informar'}
                  </Link>
                )}
              </li>
            )
          })}
        </ul>
      </Card>
    </section>
  )
}

export function BillsStatus({ setup }: { setup: PlantSetup }) {
  return (
    <section id="faturas" aria-labelledby="faturas-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="faturas-heading">
        Faturas de energia
      </SectionTitle>
      <Card className="space-y-4 sm:p-6">
        <div>
          <p className="text-sm font-semibold text-[var(--color-text-primary)]">
            {setup.confirmedBills === 1 ? '1 fatura confirmada' : `${setup.confirmedBills} faturas confirmadas`}
          </p>
          {setup.pendingBills > 0 && (
            <p className="text-sm text-[var(--color-warning-text)]">
              {setup.pendingBills === 1 ? '1 aguardando' : `${setup.pendingBills} aguardando`} conferência
            </p>
          )}
          <p className="mt-1 text-[13px] leading-5 text-[var(--color-text-secondary)]">
            Importe a fatura da distribuidora em PDF, todo mês. É dela que sai a economia real.
          </p>
        </div>
        <Link to={DASHBOARD_FINANCIAL_PATH} className={SECONDARY_BUTTON}>
          Importar ou conferir faturas
        </Link>
      </Card>
    </section>
  )
}

function formatReading(iso: string | null): string | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })
}

// "Está lendo?" é a primeira pergunta de quem abre Minha usina, então o
// Resumo responde sem mandar para outra aba. O ponto de sinal é o toque
// futurista: pulsa enquanto a conexão está viva (parado para quem pede menos
// movimento) e é só reforço — a frase ao lado diz o estado.
export function ConnectionStatus({ plantId }: { plantId: string }) {
  const account = usePlantResource({
    plantId,
    fetcher: fetchProviderAccount,
    parse: parseProviderAccount,
    errorMessage: 'Não deu para conferir a conexão agora.',
  })
  const data = account.data
  const live = data?.status === 'CONECTADA'
  const dotClass = live ? 'bg-[var(--color-success-text)]' : 'bg-[var(--color-warning-text)]'
  let title: string
  let detail: string
  if (account.error) {
    title = 'Não deu para conferir agora'
    detail = 'Abra a aba Conexão e local para ver o estado.'
  } else if (!data) {
    title = 'Conferindo a conexão...'
    detail = ''
  } else if (data.status === 'SEM_CONEXAO') {
    title = 'Nenhuma conta conectada'
    detail = 'Sem a conta do aplicativo NEPViewer, o sistema não busca a produção da usina.'
  } else if (data.status === 'FALHA') {
    title = 'A última leitura falhou'
    detail = `Se a senha mudou no aplicativo ${brandLabel(data.provider)}, informe a nova na aba Conexão e local.`
  } else {
    const last = formatReading(data.lastSuccessAt)
    title = 'Conectada, lendo todo dia'
    detail = last ? `${brandLabel(data.provider)} · última leitura em ${last}.` : 'A primeira leitura acontece na próxima coleta, de madrugada.'
  }
  return (
    <section id="conexao" aria-labelledby="conexao-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="conexao-heading">
        Conexão com o inversor
      </SectionTitle>
      <Card className="space-y-4 sm:p-6">
        <div role={data || account.error ? undefined : 'status'}>
          <p className="flex items-center gap-2 text-sm font-semibold text-[var(--color-text-primary)]">
            {(data || account.error) && (
              <span aria-hidden="true" data-testid="connection-signal" data-live={live || undefined} className="relative inline-flex h-2.5 w-2.5 shrink-0">
                {live && (
                  <span className={`absolute inline-flex h-full w-full animate-ping rounded-full opacity-60 motion-reduce:hidden ${dotClass}`} />
                )}
                <span className={`relative inline-flex h-2.5 w-2.5 rounded-full ${dotClass}`} />
              </span>
            )}
            <span>{title}</span>
          </p>
          {detail && <p className="mt-1 text-[13px] leading-5 text-[var(--color-text-secondary)]">{detail}</p>}
        </div>
        <Link to={DASHBOARD_SETUP_CONNECTION_PATH} className={SECONDARY_BUTTON}>
          {data && data.status !== 'CONECTADA' ? 'Conectar o inversor' : 'Ver a conexão'}
        </Link>
      </Card>
    </section>
  )
}
