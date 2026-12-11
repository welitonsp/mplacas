import { FormEvent, useCallback, useRef, useState } from 'react'
import { addCapacityEvidence, fetchCapacityEvidence } from '../../lib/api'
import {
  type CapacityEvidence,
  overlappingEvidence,
  parseCapacityEvidenceList,
  shiftIsoDate,
} from '../../lib/dashboard/capacity-evidence-contracts'
import type { PlantSetup, SetupDevice } from '../../lib/dashboard/plant-setup-contracts'
import { normalizeMeasurement } from '../../lib/forms/decimal'
import { formatFullDate, formatNumber } from '../../lib/format'
import { useMe } from '../../contexts/MeContext'
import { usePlantResource } from '../../hooks/usePlantResource'
import { Card } from '../../components/Card'
import { LoadingAnnouncement } from '../../components/LoadingAnnouncement'
import { RetryableError } from '../../components/RetryableError'
import { SectionTitle } from '../../components/SectionTitle'
import { Feedback, FeedbackLine, Field, INPUT_CLASS, PRIMARY_BUTTON } from './plant-setup-form-controls'

// DQ-003 — potência AC comprovada por inversor, com vigência (#364).
//
// O que esta tela NÃO faz, por regra de integridade: não sugere valor a partir
// da potência nominal atual, não estende uma evidência a períodos passados e não
// apaga nem edita evidências já gravadas (o histórico só cresce). Cada registro
// exige o documento que o comprova.

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/

const ERROR_MESSAGES: Record<string, string> = {
  capacity_exceeds_device_ac_rating:
    'O valor passa da potência nominal AC deste inversor (com 10% de tolerância). Confira o documento.',
  capacity_exceeds_plant_ac_rating:
    'O valor passa da potência AC nominal da usina (com 10% de tolerância). Confira o documento.',
  capacity_implausible_for_installed_dc:
    'O valor é mais que o dobro da potência das placas (DC). Confira se não está em W ou se AC e DC foram trocados.',
}

function kw(value: string | null, unit: string): string {
  return value === null ? 'não informada' : `${formatNumber(value, 3)} ${unit}`
}

async function submitErrorMessage(response: Response): Promise<string> {
  if (response.status === 403) return 'Seu perfil não tem permissão para registrar evidências.'
  if (response.status === 404) return 'Inversor não encontrado nesta usina.'
  if (response.status === 409) {
    return 'O período se sobrepõe a uma evidência já registrada para este inversor, ou os dados são inválidos.'
  }
  if (response.status === 422) {
    const detail = await response
      .clone()
      .json()
      .then((body: unknown) => (body as { detail?: unknown } | null)?.detail)
      .catch(() => undefined)
    if (typeof detail === 'string' && detail in ERROR_MESSAGES) return ERROR_MESSAGES[detail]
    return 'Algum valor está fora do permitido. Revise os campos e tente de novo.'
  }
  return 'Não foi possível salvar agora. Tente novamente.'
}

export function CapacityEvidenceSection({ setup }: { setup: PlantSetup }) {
  const [selectedId, setSelectedId] = useState(setup.devices[0]?.deviceId ?? '')
  // Se a lista recarregada não tiver mais o inversor escolhido, volta ao primeiro
  // (o select nunca aponta para um valor inexistente).
  const device = setup.devices.find((item) => item.deviceId === selectedId) ?? setup.devices[0] ?? null

  return (
    <section id="capacidade-ac" aria-labelledby="capacidade-ac-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="capacidade-ac-heading">
        Potência AC comprovada
      </SectionTitle>
      <Card className="space-y-5 sm:p-6">
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
          A saída máxima que o inversor pode entregar à rede (AC), comprovada por documento, em cada período. Não é a
          potência das placas (DC). Com ela, o MPlacas descarta leituras fisicamente impossíveis só nos períodos
          comprovados; sem ela, nenhum limite é presumido.
        </p>
        {setup.devices.length === 0 ? (
          <p className="text-sm text-[var(--color-text-secondary)]">
            Nenhum inversor vinculado a esta usina ainda. Eles aparecem aqui depois da primeira coleta da marca.
          </p>
        ) : (
          <>
            {setup.devices.length > 1 && (
              <Field id="capacity-device" label="Inversor">
                <select
                  id="capacity-device"
                  value={device?.deviceId ?? ''}
                  onChange={(event) => setSelectedId(event.target.value)}
                  className={INPUT_CLASS}
                >
                  {setup.devices.map((item) => (
                    <option key={item.deviceId} value={item.deviceId}>
                      {item.serialNumber}
                    </option>
                  ))}
                </select>
              </Field>
            )}
            {device && <DeviceEvidence key={device.deviceId} plantId={setup.plantId} device={device} />}
          </>
        )}
      </Card>
    </section>
  )
}

function DeviceRatings({ device }: { device: SetupDevice }) {
  return (
    <dl className="grid grid-cols-1 gap-3 text-sm sm:grid-cols-3">
      <div className="min-w-0">
        <dt className="text-xs text-[var(--color-text-secondary)]">Inversor</dt>
        <dd className="break-all font-semibold text-[var(--color-text-primary)]">{device.serialNumber}</dd>
      </div>
      <div>
        <dt className="text-xs text-[var(--color-text-secondary)]">Placas ligadas a ele (DC)</dt>
        <dd className="font-semibold text-[var(--color-text-primary)]">{kw(device.dcCapacityKwp, 'kWp')}</dd>
      </div>
      <div>
        <dt className="text-xs text-[var(--color-text-secondary)]">Nominal do inversor (AC)</dt>
        <dd className="font-semibold text-[var(--color-text-primary)]">{kw(device.acCapacityKw, 'kW')}</dd>
      </div>
    </dl>
  )
}

function DeviceEvidence({ plantId, device }: { plantId: string; device: SetupDevice }) {
  // Chave usina+inversor: o hook descarta resposta atrasada de outro inversor.
  const fetcher = useCallback(() => fetchCapacityEvidence(plantId, device.deviceId), [plantId, device.deviceId])
  const evidence = usePlantResource({
    plantId: `${plantId}:${device.deviceId}`,
    fetcher,
    parse: parseCapacityEvidenceList,
    errorMessage: 'Erro ao buscar as evidências deste inversor.',
  })
  const { me } = useMe()
  const canWrite = me?.role === 'ADMIN'
  // Última lista lida com sucesso: se o recarregamento depois de registrar
  // falhar, o formulário (e o aviso "Evidência registrada.") continua na tela,
  // e a sobreposição segue checada contra o que já se sabia.
  const lastKnown = useRef<CapacityEvidence[] | null>(null)
  if (evidence.data !== null) lastKnown.current = evidence.data
  const known = evidence.data ?? lastKnown.current

  return (
    <div className="space-y-5">
      <DeviceRatings device={device} />
      <div>
        <h3 className="mb-2 text-sm font-semibold text-[var(--color-text-primary)]">Histórico</h3>
        {evidence.status === 'error' ? (
          <RetryableError message={evidence.error ?? 'Erro ao buscar as evidências.'} onRetry={evidence.refetch} />
        ) : evidence.data === null ? (
          <div className="h-16 animate-pulse rounded-lg bg-[var(--color-surface-subtle)]" aria-hidden="true" />
        ) : evidence.data.length === 0 ? (
          <p className="text-sm text-[var(--color-text-secondary)]">
            Nenhuma evidência registrada para este inversor. Nenhum limite físico é aplicado às leituras dele.
          </p>
        ) : (
          <EvidenceHistory items={evidence.data} />
        )}
        <LoadingAnnouncement active={evidence.data === null && evidence.status !== 'error'} message="Carregando evidências." />
      </div>
      {canWrite ? (
        known !== null && (
          <EvidenceForm plantId={plantId} device={device} existing={known} onSaved={evidence.refetch} />
        )
      ) : (
        me && (
          <p className="text-sm text-[var(--color-text-secondary)]">
            Seu perfil pode consultar o histórico; só administradores registram evidências.
          </p>
        )
      )}
    </div>
  )
}

function EvidenceHistory({ items }: { items: readonly CapacityEvidence[] }) {
  return (
    <ul className="divide-y divide-[var(--color-border)] rounded-lg border border-[var(--color-border)]">
      {items.map((item) => (
        <li key={item.id} className="flex flex-col gap-1 px-3 py-2 sm:flex-row sm:items-baseline sm:gap-4">
          <span className="text-sm font-semibold text-[var(--color-text-primary)] sm:w-28 sm:shrink-0">
            {formatNumber(item.maxAcOutputKw, 3)} kW
          </span>
          <span className="text-sm text-[var(--color-text-primary)] sm:w-56 sm:shrink-0">
            {formatFullDate(item.validFrom)} a {formatFullDate(item.lastDay)}
          </span>
          <span className="min-w-0 break-words text-xs text-[var(--color-text-secondary)]">
            Documento: {item.evidenceRef}
          </span>
        </li>
      ))}
    </ul>
  )
}

function EvidenceForm({
  plantId,
  device,
  existing,
  onSaved,
}: {
  plantId: string
  device: SetupDevice
  existing: readonly CapacityEvidence[]
  onSaved: () => void
}) {
  const [power, setPower] = useState('')
  const [reference, setReference] = useState('')
  const [firstDay, setFirstDay] = useState('')
  const [lastDay, setLastDay] = useState('')
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFeedback(null)
    const value = normalizeMeasurement(power)
    if (value == null || !(Number(value) > 0) || !/^\d+(\.\d{1,3})?$/.test(value)) {
      setFeedback({ tone: 'error', message: 'Potência AC: informe um número maior que zero, em kW, com até 3 casas. Ex.: 5 ou 4,6.' })
      return
    }
    const documentRef = reference.trim()
    if (documentRef === '' || documentRef.length > 200) {
      setFeedback({ tone: 'error', message: 'Informe o documento que comprova o valor (até 200 caracteres).' })
      return
    }
    if (!ISO_DATE.test(firstDay) || !ISO_DATE.test(lastDay)) {
      setFeedback({ tone: 'error', message: 'Informe o primeiro e o último dia de vigência.' })
      return
    }
    if (lastDay < firstDay) {
      setFeedback({ tone: 'error', message: 'O último dia de vigência não pode ser antes do primeiro.' })
      return
    }
    const clash = overlappingEvidence(existing, firstDay, lastDay)
    if (clash) {
      setFeedback({
        tone: 'error',
        message: `O período cruza a evidência de ${formatFullDate(clash.validFrom)} a ${formatFullDate(clash.lastDay)}. Evidências não se sobrepõem.`,
      })
      return
    }
    setSaving(true)
    try {
      const response = await addCapacityEvidence(plantId, device.deviceId, {
        valid_from: firstDay,
        valid_until: shiftIsoDate(lastDay, 1),
        max_ac_output_kw: Number(value).toFixed(3),
        evidence_ref: documentRef,
      })
      if (!response.ok) {
        setFeedback({ tone: 'error', message: await submitErrorMessage(response) })
        return
      }
      setPower('')
      setReference('')
      setFirstDay('')
      setLastDay('')
      setFeedback({ tone: 'success', message: 'Evidência registrada.' })
      onSaved()
    } catch {
      setFeedback({ tone: 'error', message: 'Não foi possível salvar agora. Tente novamente.' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      noValidate
      className="space-y-5 border-t border-[var(--color-border)] pt-5"
      aria-label={`Registrar evidência para o inversor ${device.serialNumber}`}
    >
      <h3 className="text-sm font-semibold text-[var(--color-text-primary)]">Registrar evidência</h3>
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
        <Field
          id="capacity-power"
          label="Potência AC máxima comprovada (kW)"
          help="Saída do inversor para a rede, como consta no documento. Não é a soma das placas."
        >
          <input
            id="capacity-power"
            type="text"
            inputMode="decimal"
            value={power}
            onChange={(e) => setPower(e.target.value)}
            disabled={saving}
            placeholder="Ex.: 5"
            aria-describedby="capacity-power-help"
            className={INPUT_CLASS}
          />
        </Field>
        <Field
          id="capacity-reference"
          label="Documento que comprova"
          help="Ex.: datasheet do modelo, parecer de acesso da distribuidora, nota fiscal."
        >
          <input
            id="capacity-reference"
            type="text"
            value={reference}
            maxLength={200}
            onChange={(e) => setReference(e.target.value)}
            disabled={saving}
            aria-describedby="capacity-reference-help"
            className={INPUT_CLASS}
          />
        </Field>
        <Field id="capacity-first-day" label="Primeiro dia de vigência">
          <input
            id="capacity-first-day"
            type="date"
            value={firstDay}
            onChange={(e) => setFirstDay(e.target.value)}
            disabled={saving}
            className={INPUT_CLASS}
          />
        </Field>
        <Field
          id="capacity-last-day"
          label="Último dia de vigência"
          help="O valor vale só entre estes dias. Para um período sem fim definido, registre até a data que o documento cobre."
        >
          <input
            id="capacity-last-day"
            type="date"
            value={lastDay}
            onChange={(e) => setLastDay(e.target.value)}
            disabled={saving}
            aria-describedby="capacity-last-day-help"
            className={INPUT_CLASS}
          />
        </Field>
      </div>
      <FeedbackLine feedback={feedback} />
      <button type="submit" className={PRIMARY_BUTTON} disabled={saving} aria-busy={saving}>
        {saving ? 'Registrando...' : 'Registrar evidência'}
      </button>
      <LoadingAnnouncement active={saving} message="Registrando evidência, aguarde." />
    </form>
  )
}
