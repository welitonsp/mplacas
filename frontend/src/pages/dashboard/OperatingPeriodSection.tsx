import { FormEvent, useCallback, useState } from 'react'
import { fetchOperatingPeriods, updateOperatingPeriod } from '../../lib/api'
import {
  type OperatingPeriod,
  parseOperatingPeriods,
  shiftDay as shiftIsoDate,
} from '../../lib/dashboard/operating-period-contracts'
import type { PlantSetup, SetupDevice } from '../../lib/dashboard/plant-setup-contracts'
import { formatFullDate } from '../../lib/format'
import { useMe } from '../../contexts/MeContext'
import { usePlantResource } from '../../hooks/usePlantResource'
import { Card } from '../../components/Card'
import { LoadingAnnouncement } from '../../components/LoadingAnnouncement'
import { RetryableError } from '../../components/RetryableError'
import { SectionTitle } from '../../components/SectionTitle'
import { Feedback, FeedbackLine, Field, INPUT_CLASS, PRIMARY_BUTTON, SECONDARY_BUTTON } from './plant-setup-form-controls'

// INT-002 — datas de operação verificadas de cada inversor.
//
// São evidência, não suposição: nada é pré-preenchido com a data de cadastro
// nem com a primeira leitura. Sem data, o MPlacas trata o inversor como em
// operação desde a primeira leitura (comportamento de antes). Um único período
// por inversor (períodos múltiplos ficaram fora, ver INT_002_ENERGY_INTEGRITY).

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

function todayIso(): string {
  const now = new Date()
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 10)
}

function statusLabel(period: OperatingPeriod | undefined, today: string): string {
  if (!period || (period.firstDay === null && period.lastDay === null)) {
    return 'Sem datas informadas: considerado em operação desde a primeira leitura.'
  }
  if (period.lastDay !== null && period.lastDay < today) {
    return `Fora de operação desde ${formatFullDate(shiftIsoDate(period.lastDay, 1))}.`
  }
  return 'Em operação.'
}

async function saveErrorMessage(response: Response): Promise<string> {
  if (response.status === 403) return 'Seu perfil não tem permissão para alterar as datas de operação.'
  if (response.status === 404) return 'Inversor não encontrado nesta usina.'
  if (response.status === 409) {
    return 'As datas contradizem leituras já registradas deste inversor: há produção antes do primeiro dia ou depois do último. Revise as datas.'
  }
  if (response.status === 422) return 'Datas inválidas. O último dia precisa vir depois do primeiro.'
  return 'Não foi possível salvar agora. Tente novamente.'
}

export function OperatingPeriodSection({ setup }: { setup: PlantSetup }) {
  // Sem inversor não há o que datar: nem a leitura é feita.
  if (setup.devices.length === 0) return null
  return <OperatingPeriods setup={setup} />
}

function OperatingPeriods({ setup }: { setup: PlantSetup }) {
  const periods = usePlantResource({
    plantId: setup.plantId,
    fetcher: fetchOperatingPeriods,
    parse: parseOperatingPeriods,
    errorMessage: 'Erro ao buscar as datas de operação.',
  })
  const { me } = useMe()
  const canWrite = me?.role === 'ADMIN'
  const today = todayIso()

  return (
    <section id="datas-operacao" aria-labelledby="datas-operacao-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="datas-operacao-heading">
        Datas de operação dos inversores
      </SectionTitle>
      <Card className="space-y-5 sm:p-6">
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
          Informe quando cada inversor começou e, se for o caso, quando deixou de operar. Fora desse período, a
          falta de leitura não conta como falha e leituras que aparecerem não entram nos totais. Sem datas, o inversor
          é considerado em operação desde a primeira leitura.
        </p>
        {periods.status === 'error' ? (
          <RetryableError message={periods.error ?? 'Erro ao buscar as datas de operação.'} onRetry={periods.refetch} />
        ) : periods.data === null ? (
          <div className="h-16 animate-pulse rounded-lg bg-[var(--color-surface-subtle)]" aria-hidden="true" />
        ) : (
          <ul className="space-y-5">
            {setup.devices.map((device) => (
              <DevicePeriod
                key={device.deviceId}
                plantId={setup.plantId}
                device={device}
                period={periods.data?.find((item) => item.deviceId === device.deviceId)}
                today={today}
                canWrite={canWrite}
                onSaved={periods.refetch}
              />
            ))}
          </ul>
        )}
        <LoadingAnnouncement active={periods.data === null && periods.status !== 'error'} message="Carregando datas de operação." />
        {!canWrite && me && (
          <p className="text-sm text-[var(--color-text-secondary)]">
            Seu perfil pode consultar as datas; só administradores as alteram.
          </p>
        )}
      </Card>
    </section>
  )
}

function DevicePeriod({
  plantId,
  device,
  period,
  today,
  canWrite,
  onSaved,
}: {
  plantId: string
  device: SetupDevice
  period: OperatingPeriod | undefined
  today: string
  canWrite: boolean
  onSaved: () => void
}) {
  const [firstDay, setFirstDay] = useState(period?.firstDay ?? '')
  const [lastDay, setLastDay] = useState(period?.lastDay ?? '')
  const [confirming, setConfirming] = useState(false)
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const idBase = `operating-${device.deviceId}`
  const retiring = lastDay !== '' && lastDay !== (period?.lastDay ?? '')

  const validate = useCallback((): string | null => {
    if (firstDay !== '' && !ISO_DATE.test(firstDay)) return 'Primeiro dia inválido.'
    if (lastDay !== '' && !ISO_DATE.test(lastDay)) return 'Último dia inválido.'
    if (lastDay !== '' && firstDay === '') return 'Para informar o último dia, informe também o primeiro.'
    if (firstDay !== '' && lastDay !== '' && lastDay < firstDay) return 'O último dia não pode ser antes do primeiro.'
    if (firstDay > today || lastDay > today) return 'As datas são de fatos já ocorridos: não podem estar no futuro.'
    return null
  }, [firstDay, lastDay, today])

  async function save() {
    setSaving(true)
    try {
      const response = await updateOperatingPeriod(plantId, device.deviceId, {
        active_from: firstDay || null,
        retired_on: lastDay ? shiftIsoDate(lastDay, 1) : null,
      })
      if (!response.ok) {
        setFeedback({ tone: 'error', message: await saveErrorMessage(response) })
        return
      }
      setFeedback({ tone: 'success', message: 'Datas de operação salvas.' })
      onSaved()
    } catch {
      setFeedback({ tone: 'error', message: 'Não foi possível salvar agora. Tente novamente.' })
    } finally {
      setSaving(false)
      setConfirming(false)
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFeedback(null)
    const problem = validate()
    if (problem) {
      setFeedback({ tone: 'error', message: problem })
      return
    }
    if ((firstDay || null) === (period?.firstDay ?? null) && (lastDay || null) === (period?.lastDay ?? null)) {
      setFeedback({ tone: 'success', message: 'Nada mudou desde o último salvamento.' })
      return
    }
    // Encerrar a operação muda como os dias seguintes são lidos: pede confirmação.
    if (retiring && !confirming) {
      setConfirming(true)
      return
    }
    void save()
  }

  return (
    <li className="space-y-3 rounded-lg border border-[var(--color-border)] p-3 sm:p-4">
      <div className="flex flex-col gap-1 sm:flex-row sm:items-baseline sm:justify-between">
        <span className="break-all text-sm font-semibold text-[var(--color-text-primary)]">{device.serialNumber}</span>
        <span className="text-xs text-[var(--color-text-secondary)]">{statusLabel(period, today)}</span>
      </div>
      {canWrite ? (
        <form onSubmit={handleSubmit} noValidate className="space-y-4" aria-label={`Datas de operação do inversor ${device.serialNumber}`}>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field id={`${idBase}-first`} label="Primeiro dia em operação">
              <input
                id={`${idBase}-first`}
                type="date"
                value={firstDay}
                max={today}
                onChange={(e) => {
                  setFirstDay(e.target.value)
                  setConfirming(false)
                }}
                disabled={saving}
                className={INPUT_CLASS}
              />
            </Field>
            <Field id={`${idBase}-last`} label="Último dia em operação (vazio se ainda opera)">
              <input
                id={`${idBase}-last`}
                type="date"
                value={lastDay}
                max={today}
                onChange={(e) => {
                  setLastDay(e.target.value)
                  setConfirming(false)
                }}
                disabled={saving}
                className={INPUT_CLASS}
              />
            </Field>
          </div>
          {confirming && (
            <div role="alertdialog" aria-labelledby={`${idBase}-confirm`} className="rounded-lg border border-[var(--color-warning)]/40 bg-[var(--color-warning-light)] px-3 py-2 text-sm text-[var(--color-warning-text)]">
              <p id={`${idBase}-confirm`}>
                A partir de {formatFullDate(shiftIsoDate(lastDay, 1))}, este inversor deixa de ser esperado: a falta de
                leitura não conta como falha e leituras que aparecerem não entram nos totais. Confirma?
              </p>
            </div>
          )}
          <FeedbackLine feedback={feedback} />
          <div className="flex flex-wrap gap-3">
            <button type="submit" className={PRIMARY_BUTTON} disabled={saving} aria-busy={saving}>
              {saving ? 'Salvando...' : confirming ? 'Confirmar e salvar' : 'Salvar datas'}
            </button>
            {confirming && (
              <button type="button" className={SECONDARY_BUTTON} onClick={() => setConfirming(false)} disabled={saving}>
                Cancelar
              </button>
            )}
          </div>
          <LoadingAnnouncement active={saving} message="Salvando datas de operação, aguarde." />
        </form>
      ) : (
        <p className="text-sm text-[var(--color-text-primary)]">
          {period?.firstDay ? `Desde ${formatFullDate(period.firstDay)}` : 'Início não informado'}
          {period?.lastDay ? ` até ${formatFullDate(period.lastDay)}` : ''}
        </p>
      )}
    </li>
  )
}
