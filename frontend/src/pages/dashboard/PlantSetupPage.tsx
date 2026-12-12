import { FormEvent, lazy, Suspense, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { CheckCircle2, Circle, CircleAlert } from 'lucide-react'
import {
  fetchPlantSetup,
  updateFinancialConfiguration,
  updatePlantLocation,
} from '../../lib/api'
import {
  parsePlantSetup,
  type PlantSetup,
  type PlantSetupItemKey,
} from '../../lib/dashboard/plant-setup-contracts'
import { normalizeMeasurement, normalizeMoneyBrl } from '../../lib/forms/decimal'
import { formatCurrency } from '../../lib/format'
import { usePlant } from '../../contexts/PlantContext'
import { usePlantResource } from '../../hooks/usePlantResource'
import { useModuleTitle } from '../../hooks/useModuleTitle'
import { DASHBOARD_FINANCIAL_PATH } from '../../routes'
import { Card } from '../../components/Card'
import { EmptyState } from '../../components/EmptyState'
import { LoadingAnnouncement } from '../../components/LoadingAnnouncement'
import { MetricCardSkeletonGrid } from '../../components/MetricCardSkeletonGrid'
import { PageHeader } from '../../components/PageHeader'
import { ProviderConnectionSection } from '../../components/ProviderConnectionSection'
import { RetryableError } from '../../components/RetryableError'
import { SectionTitle } from '../../components/SectionTitle'
import { InstallationForm } from './PlantInstallationForm'

// Potência AC comprovada (DQ-003): chunk próprio, com a própria leitura por
// inversor; não pesa no carregamento do resto de Minha usina.
const CapacityEvidenceSection = lazy(() =>
  import('./CapacityEvidenceSection').then((module) => ({ default: module.CapacityEvidenceSection })),
)
// Datas de operação (INT-002): também sob demanda, pelo mesmo motivo.
const OperatingPeriodSection = lazy(() =>
  import('./OperatingPeriodSection').then((module) => ({ default: module.OperatingPeriodSection })),
)
import {
  INPUT_CLASS, PRIMARY_BUTTON, SECONDARY_BUTTON, type Feedback,
  differs, toInput, saveErrorMessage, Field, FeedbackLine,
} from './plant-setup-form-controls'

// "Minha usina" — onde o próprio cliente informa os dados da usina, sem
// depender de suporte (o sistema será vendido a outros donos de usina).
//
// O checklist vem pronto do backend (`GET /plants/{id}/setup`): a regra de
// "item feito" não é decidida aqui. Cada item diz o que libera no sistema,
// para o dono entender por que vale preencher. Os formulários usam as rotas
// de escrita que já existiam (técnica, localização, investimento); salvar
// recarrega o checklist.

const ITEM_COPY: Record<PlantSetupItemKey, { title: string; unlocks: string; anchor: string }> = {
  LOCATION: {
    title: 'Localização da usina',
    unlocks: 'Clima e sol do local, base da produção esperada.',
    anchor: 'localizacao',
  },
  DC_CAPACITY: {
    title: 'Potência das placas (kWp)',
    unlocks: 'Produção esperada e rendimento por kWp.',
    anchor: 'instalacao',
  },
  COMMISSIONED_ON: {
    title: 'Mês em que a usina foi ligada',
    unlocks: 'Retorno do investimento e quantos meses de histórico esperar.',
    anchor: 'instalacao',
  },
  ORIENTATION: {
    title: 'Inclinação e direção das placas',
    unlocks: 'Quanto sol chega de fato nas placas.',
    anchor: 'instalacao',
  },
  MODULE_TECHNOLOGY: {
    title: 'Tecnologia das placas',
    unlocks: 'Ajuste da produção esperada pela temperatura.',
    anchor: 'instalacao',
  },
  INVESTMENT: {
    title: 'Valor investido',
    unlocks: 'Retorno do investimento (ROI) e tempo para se pagar.',
    anchor: 'investimento',
  },
  CONFIRMED_BILL: {
    title: 'Primeira fatura confirmada',
    unlocks: 'Economia real na conta de luz.',
    anchor: 'faturas',
  },
}

function SetupChecklist({ setup }: { setup: PlantSetup }) {
  const percent = setup.total > 0 ? Math.round((setup.completed / setup.total) * 100) : 0
  const complete = setup.completed === setup.total
  // ADR-093 § 7: item estimado conta como feito, mas não como "pronto".
  const toReview = setup.items.filter((item) => item.needsReview).length
  return (
    <Card className="sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-[13px] font-medium text-[var(--color-text-secondary)]">Cadastro da usina</p>
          <p className="mt-1 font-display text-2xl font-semibold tabular-nums text-[var(--color-text-primary)]">
            {setup.completed} de {setup.total} itens informados
          </p>
        </div>
        <p className="text-[13px] text-[var(--color-text-secondary)]">
          {toReview > 0
            ? `${toReview === 1 ? '1 item foi estimado' : `${toReview} itens foram estimados`} pelo sistema: confira.`
            : complete
              ? 'Tudo pronto: o sistema tem o que precisa.'
              : 'Cada item libera uma parte do sistema.'}
        </p>
      </div>
      <div
        className="mt-4 h-2 w-full overflow-hidden rounded-full bg-[var(--color-chart-track)]"
        role="progressbar"
        aria-label="Progresso do cadastro"
        aria-valuemin={0}
        aria-valuemax={setup.total}
        aria-valuenow={setup.completed}
      >
        <div className="h-full rounded-full bg-[var(--color-success)]" style={{ width: `${percent}%` }} />
      </div>

      <ul className="mt-5 divide-y divide-[var(--color-border)]" aria-label="Itens do cadastro">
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
                <a
                  href={`#${copy.anchor}`}
                  className="inline-flex min-h-[44px] shrink-0 items-center rounded-md px-3 text-[13px] font-semibold text-[var(--color-brand-primary)] underline-offset-2 hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
                >
                  {item.needsReview ? 'Conferir' : 'Informar'}
                </a>
              )}
            </li>
          )
        })}
      </ul>
    </Card>
  )
}

function LocationForm({ setup, onSaved }: { setup: PlantSetup; onSaved: () => void }) {
  const [latitude, setLatitude] = useState(toInput(setup.latitude))
  const [longitude, setLongitude] = useState(toInput(setup.longitude))
  const [saving, setSaving] = useState(false)
  const [locating, setLocating] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const geolocationAvailable = typeof navigator !== 'undefined' && 'geolocation' in navigator

  function useDeviceLocation() {
    setFeedback(null)
    setLocating(true)
    navigator.geolocation.getCurrentPosition(
      (position) => {
        setLatitude(position.coords.latitude.toFixed(5).replace('.', ','))
        setLongitude(position.coords.longitude.toFixed(5).replace('.', ','))
        setLocating(false)
        setFeedback({ tone: 'success', message: 'Localização preenchida. Confira e salve.' })
      },
      () => {
        setLocating(false)
        setFeedback({
          tone: 'error',
          message: 'Não foi possível obter a localização. Permita o acesso no navegador ou digite os números.',
        })
      },
      { enableHighAccuracy: true, timeout: 15000 },
    )
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFeedback(null)
    const lat = normalizeMeasurement(latitude)
    const lon = normalizeMeasurement(longitude)
    if (lat == null || lon == null) {
      setFeedback({ tone: 'error', message: 'Informe a latitude e a longitude, por exemplo -17,74 e -48,62.' })
      return
    }
    if (Math.abs(Number(lat)) > 90 || Math.abs(Number(lon)) > 180) {
      setFeedback({ tone: 'error', message: 'Latitude vai de -90 a 90 e longitude de -180 a 180.' })
      return
    }
    setSaving(true)
    try {
      const response = await updatePlantLocation(setup.plantId, { latitude: lat, longitude: lon })
      if (!response.ok) {
        setFeedback({ tone: 'error', message: await saveErrorMessage(response) })
        return
      }
      setFeedback({ tone: 'success', message: 'Localização salva. O clima do local passa a ser coletado.' })
      onSaved()
    } catch {
      setFeedback({ tone: 'error', message: 'Não foi possível salvar agora. Tente novamente.' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <section id="localizacao" aria-labelledby="localizacao-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="localizacao-heading">
        Localização
      </SectionTitle>
      <Card className="sm:p-6">
        <form onSubmit={handleSubmit} noValidate className="space-y-5" aria-label="Localização da usina">
          <p className="text-[13px] leading-5 text-[var(--color-text-secondary)]">
            Se estiver na usina agora, use a localização do aparelho. Se não, abra o Google Maps, toque e segure sobre
            o telhado e copie os dois números que aparecem.
          </p>
          {geolocationAvailable && (
            <button
              type="button"
              className={SECONDARY_BUTTON}
              onClick={useDeviceLocation}
              disabled={saving || locating}
              aria-busy={locating}
            >
              {locating ? 'Obtendo localização...' : 'Usar a localização deste aparelho'}
            </button>
          )}
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
            <Field id="setup-lat" label="Latitude" help="No Brasil, quase sempre negativa. Ex.: -17,74.">
              <input
                id="setup-lat"
                type="text"
                inputMode="decimal"
                value={latitude}
                onChange={(e) => setLatitude(e.target.value)}
                disabled={saving}
                aria-describedby="setup-lat-help"
                className={INPUT_CLASS}
              />
            </Field>
            <Field id="setup-lon" label="Longitude" help="No Brasil, sempre negativa. Ex.: -48,62.">
              <input
                id="setup-lon"
                type="text"
                inputMode="decimal"
                value={longitude}
                onChange={(e) => setLongitude(e.target.value)}
                disabled={saving}
                aria-describedby="setup-lon-help"
                className={INPUT_CLASS}
              />
            </Field>
          </div>
          <FeedbackLine feedback={feedback} />
          <button type="submit" className={PRIMARY_BUTTON} disabled={saving} aria-busy={saving}>
            {saving ? 'Salvando...' : 'Salvar localização'}
          </button>
          <LoadingAnnouncement active={saving} message="Salvando localização, aguarde." />
        </form>
      </Card>
    </section>
  )
}

// Abaixo disso, um valor investido numa usina solar quase sempre é erro de
// digitação (faltou um zero ou o ponto dos milhares: "1.5" por "1.500").
// É só um aviso: o backend aceita qualquer valor maior que zero
// (investment_amount_brl, gt=0), então o front nunca bloqueia por isto.
const LOW_INVESTMENT_WARNING_BELOW_BRL = 1000

// Mostra, logo abaixo do campo, como o sistema entendeu o valor digitado.
// Vazio ou inválido não mostra nada: o erro de valor inválido continua sendo o
// do envio do formulário.
function InvestmentInterpretation({ id, raw }: { id: string; raw: string }) {
  const normalized = normalizeMoneyBrl(raw)
  const amount = normalized ? Number(normalized) : null
  const understood = amount !== null && Number.isFinite(amount) ? amount : null
  const isLow = understood !== null && understood > 0 && understood < LOW_INVESTMENT_WARNING_BELOW_BRL
  return (
    <div id={id} aria-live="polite" className="text-xs leading-5">
      {understood !== null && (
        <p className="mt-1 text-[var(--color-text-secondary)]">Entendemos: {formatCurrency(understood)}</p>
      )}
      {isLow && (
        <p className="text-[var(--color-warning-text)]">
          Valor baixo para uma usina solar. Confira se não faltou um zero ou o ponto dos milhares.
        </p>
      )}
    </div>
  )
}

function InvestmentForm({ setup, onSaved }: { setup: PlantSetup; onSaved: () => void }) {
  const [amount, setAmount] = useState(
    setup.investmentAmountBrl == null
      ? ''
      : Number(setup.investmentAmountBrl).toLocaleString('pt-BR', { minimumFractionDigits: 2 }),
  )
  const [recordedOn, setRecordedOn] = useState(setup.investmentRecordedOn ?? '')
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFeedback(null)
    const value = normalizeMoneyBrl(amount)
    if (value == null || Number(value) <= 0) {
      setFeedback({ tone: 'error', message: 'Informe o valor investido, maior que zero. Ex.: 11.200,00.' })
      return
    }
    const payload: { investment_amount_brl?: string; investment_recorded_on?: string | null } = {}
    if (differs(value, setup.investmentAmountBrl)) payload.investment_amount_brl = Number(value).toFixed(2)
    if ((recordedOn || null) !== setup.investmentRecordedOn) payload.investment_recorded_on = recordedOn || null
    if (Object.keys(payload).length === 0) {
      setFeedback({ tone: 'success', message: 'Nada mudou desde o último salvamento.' })
      return
    }
    setSaving(true)
    try {
      const response = await updateFinancialConfiguration(setup.plantId, payload)
      if (!response.ok) {
        setFeedback({ tone: 'error', message: await saveErrorMessage(response) })
        return
      }
      setFeedback({ tone: 'success', message: 'Investimento salvo.' })
      onSaved()
    } catch {
      setFeedback({ tone: 'error', message: 'Não foi possível salvar agora. Tente novamente.' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <section id="investimento" aria-labelledby="investimento-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="investimento-heading">
        Investimento
      </SectionTitle>
      <Card className="sm:p-6">
        <form onSubmit={handleSubmit} noValidate className="space-y-5" aria-label="Investimento na usina">
          <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
            <Field
              id="setup-amount"
              label="Valor total investido (R$)"
              help="Tudo o que foi pago: placas, inversor, instalação, projeto e homologação."
            >
              <input
                id="setup-amount"
                type="text"
                inputMode="decimal"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                disabled={saving}
                placeholder="Ex.: 11.200,00"
                aria-describedby="setup-amount-help setup-amount-interpretation"
                className={INPUT_CLASS}
              />
              <InvestmentInterpretation id="setup-amount-interpretation" raw={amount} />
            </Field>
            <Field id="setup-paid-on" label="Data do pagamento (opcional)" help="Usada só como referência.">
              <input
                id="setup-paid-on"
                type="date"
                value={recordedOn}
                onChange={(e) => setRecordedOn(e.target.value)}
                disabled={saving}
                aria-describedby="setup-paid-on-help"
                className={INPUT_CLASS}
              />
            </Field>
          </div>
          <FeedbackLine feedback={feedback} />
          <button type="submit" className={PRIMARY_BUTTON} disabled={saving} aria-busy={saving}>
            {saving ? 'Salvando...' : 'Salvar investimento'}
          </button>
          <LoadingAnnouncement active={saving} message="Salvando investimento, aguarde." />
        </form>
      </Card>
    </section>
  )
}

function BillsStatus({ setup }: { setup: PlantSetup }) {
  return (
    <section id="faturas" aria-labelledby="faturas-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="faturas-heading">
        Faturas de energia
      </SectionTitle>
      <Card className="sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <p className="text-sm font-semibold text-[var(--color-text-primary)]">
              {setup.confirmedBills === 1 ? '1 fatura confirmada' : `${setup.confirmedBills} faturas confirmadas`}
              {setup.pendingBills > 0 &&
                ` · ${setup.pendingBills === 1 ? '1 aguardando' : `${setup.pendingBills} aguardando`} conferência`}
            </p>
            <p className="mt-1 text-[13px] leading-5 text-[var(--color-text-secondary)]">
              Importe a fatura da distribuidora em PDF, todo mês. É dela que sai a economia real.
            </p>
          </div>
          <Link to={DASHBOARD_FINANCIAL_PATH} className={SECONDARY_BUTTON}>
            Importar ou conferir faturas
          </Link>
        </div>
      </Card>
    </section>
  )
}

export function PlantSetupPage() {
  const { plantId, plants, loading: plantsLoading, error: plantsError, reload: reloadPlants } = usePlant()
  const headingRef = useModuleTitle('Minha usina')
  // Remonta os formulários quando os dados relidos na marca chegam.
  const pendingProfileRef = useRef(false)
  const [profileVersion, setProfileVersion] = useState(0)
  const setup = usePlantResource({
    plantId,
    fetcher: fetchPlantSetup,
    parse: parsePlantSetup,
    errorMessage: 'Erro ao buscar os dados da usina.',
  })

  useEffect(() => {
    if (pendingProfileRef.current && setup.data) {
      pendingProfileRef.current = false
      setProfileVersion((value) => value + 1)
    }
  }, [setup.data])

  if (plantsLoading) return <MetricCardSkeletonGrid />
  if (plantsError) {
    return <RetryableError message={plantsError} onRetry={reloadPlants} className="mb-6" />
  }
  if (!plantId || plants.length === 0) {
    return (
      <EmptyState
        eyebrow="Configuração inicial"
        title="Nenhuma usina cadastrada"
        description="Nenhuma usina cadastrada para esta conta ainda. Quando uma usina for vinculada, os dados dela aparecem aqui."
        tone="brand"
      />
    )
  }

  const data = setup.data
  return (
    <>
      <PageHeader
        eyebrow="Cadastro"
        title="Minha usina"
        description={
          data
            ? `Informe os dados de ${data.name}. Cada item preenchido libera uma parte do sistema.`
            : 'Informe os dados da sua usina. Cada item preenchido libera uma parte do sistema.'
        }
        headingRef={headingRef}
      />
      {setup.error && <RetryableError message={setup.error} onRetry={setup.refetch} className="mb-6" />}
      {!data && !setup.error && <MetricCardSkeletonGrid />}
      {data && (
        // Os formulários guardam o que o usuário digita; ao trocar de usina
        // recomeçam dos dados da usina nova (`key`). Depois de salvar, ficam
        // como estão (o texto digitado já é o que foi gravado) e só o
        // checklist é recarregado.
        <div className="space-y-6" key={data.plantId}>
          <SetupChecklist setup={data} />
          <ProviderConnectionSection
            plantId={data.plantId}
            onProfileRefreshed={() => {
              pendingProfileRef.current = true
              setup.refetch()
            }}
          />
          {/* Recomeçam só depois de "Buscar dados da usina na marca" trazer os
              dados novos — nunca depois de o próprio dono salvar (o aviso
              "Salvo" e o que ele digitou continuam na tela). */}
          <InstallationForm key={`installation-${profileVersion}`} setup={data} onSaved={setup.refetch} />
          <Suspense
            fallback={
              <div
                className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]"
                aria-hidden="true"
              />
            }
          >
            <CapacityEvidenceSection setup={data} />
          </Suspense>
          <Suspense
            fallback={
              <div
                className="h-40 animate-pulse rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)]"
                aria-hidden="true"
              />
            }
          >
            <OperatingPeriodSection setup={data} />
          </Suspense>
          <LocationForm key={`location-${profileVersion}`} setup={data} onSaved={setup.refetch} />
          <InvestmentForm setup={data} onSaved={setup.refetch} />
          <BillsStatus setup={data} />
        </div>
      )}
    </>
  )
}
