import { FormEvent, useEffect, useRef, useState } from 'react'
import { addMaintenanceEvent, deleteMaintenanceEvent } from '../../lib/dashboard/maintenance-api'
import {
  MAINTENANCE_KIND_LABEL,
  maintenanceEffectSentence,
  maintenanceHeading,
  type MaintenanceEvent,
  type MaintenanceEventsResponse,
  type MaintenanceKind,
} from '../../lib/dashboard/maintenance-contracts'
import { useMe } from '../../contexts/MeContext'
import { Card } from '../../components/Card'
import { LoadingAnnouncement } from '../../components/LoadingAnnouncement'
import { RetryableError } from '../../components/RetryableError'
import {
  Feedback,
  FeedbackLine,
  Field,
  INPUT_CLASS,
  PRIMARY_BUTTON,
  SECONDARY_BUTTON,
} from './plant-setup-form-controls'

// Diário de manutenção no painel (ADR-112): o mesmo diário que o Telegram
// alimenta (/limpeza, /visita, /manutencao), agora também com registro e
// remoção por aqui. O resultado de cada registro (antes e depois) é calculado
// no backend (`maintenance/effect.py`); esta tela só mostra as frases prontas.

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/
const NOTE_MAX_LENGTH = 280
const KIND_OPTIONS: MaintenanceKind[] = ['CLEANING', 'TECHNICIAN_VISIT', 'OTHER']

// Só sugere o dia de hoje no campo. Se o serviço está no futuro quem decide é
// o backend, pelo fuso da usina (`plant_local_today`): o fuso do navegador
// pode estar um dia atrás ou à frente.
function todayIso(): string {
  const now = new Date()
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 10)
}

async function saveErrorMessage(response: Response): Promise<string> {
  if (response.status === 403) return 'Seu perfil não tem permissão para registrar manutenções.'
  if (response.status === 404) return 'Usina não encontrada.'
  if (response.status === 422) {
    const detail = await response
      .clone()
      .json()
      .then((body: unknown) => (body as { detail?: unknown } | null)?.detail)
      .catch(() => undefined)
    if (detail === 'maintenance_date_in_future') return 'O dia do serviço não pode estar no futuro.'
    if (detail === 'maintenance_date_too_old') return 'O dia do serviço está antigo demais (mais de 5 anos).'
    return 'Algum valor está fora do permitido. Revise os campos e tente de novo.'
  }
  return 'Não foi possível salvar agora. Tente novamente.'
}

// A página monta a seção com `key={plantId}`: trocar de usina desmonta o
// formulário (o rascunho não passa para a outra usina) e uma resposta que
// chegar depois disso é ignorada, sem aviso nem releitura na usina nova.
function useAlive() {
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  return alive
}

export function MaintenanceLogSection({
  plantId,
  data,
  loading,
  error,
  onRetry,
  onChanged,
}: {
  plantId: string
  data: MaintenanceEventsResponse | null
  loading: boolean
  error: string | null
  onRetry: () => void
  onChanged: () => void
}) {
  const { me } = useMe()
  const canWrite = me?.role === 'ADMIN'

  return (
    <Card className="space-y-5 sm:p-6">
      <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
        Limpezas das placas, visitas técnicas e outros serviços. Uma semana depois de cada um, o MPlacas compara o
        aproveitamento do sol com as duas semanas antes, já descontando o tempo, e mostra o resultado aqui e no
        Telegram.
      </p>
      {canWrite ? (
        <MaintenanceForm plantId={plantId} onSaved={onChanged} />
      ) : (
        <p className="text-sm text-[var(--color-text-secondary)]">
          Seu perfil pode consultar o diário; só administradores registram.
        </p>
      )}
      <MaintenanceList
        plantId={plantId}
        data={data}
        loading={loading}
        error={error}
        onRetry={onRetry}
        canWrite={canWrite}
        onDeleted={onChanged}
      />
    </Card>
  )
}

function MaintenanceForm({ plantId, onSaved }: { plantId: string; onSaved: () => void }) {
  const [occurredOn, setOccurredOn] = useState(todayIso)
  const [kind, setKind] = useState<MaintenanceKind>('CLEANING')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)
  const alive = useAlive()

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!ISO_DATE.test(occurredOn)) {
      setFeedback({ tone: 'error', message: 'Informe o dia do serviço.' })
      return
    }
    setSaving(true)
    setFeedback(null)
    try {
      const trimmed = note.trim()
      const response = await addMaintenanceEvent(plantId, {
        occurred_on: occurredOn,
        kind,
        note: trimmed === '' ? null : trimmed,
      })
      if (!alive.current) return
      if (!response.ok) {
        const message = await saveErrorMessage(response)
        if (alive.current) setFeedback({ tone: 'error', message })
        return
      }
      setNote('')
      setFeedback({ tone: 'success', message: `${MAINTENANCE_KIND_LABEL[kind]} registrada.` })
      onSaved()
    } catch {
      if (alive.current) setFeedback({ tone: 'error', message: 'Não foi possível salvar agora. Tente novamente.' })
    } finally {
      if (alive.current) setSaving(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-4" noValidate>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Field id="maintenance-day" label="Dia do serviço">
          <input
            id="maintenance-day"
            type="date"
            value={occurredOn}
            onChange={(e) => setOccurredOn(e.target.value)}
            disabled={saving}
            className={INPUT_CLASS}
          />
        </Field>
        <Field id="maintenance-kind" label="Tipo">
          <select
            id="maintenance-kind"
            value={kind}
            onChange={(e) => setKind(e.target.value as MaintenanceKind)}
            disabled={saving}
            className={INPUT_CLASS}
          >
            {KIND_OPTIONS.map((option) => (
              <option key={option} value={option}>
                {MAINTENANCE_KIND_LABEL[option]}
              </option>
            ))}
          </select>
        </Field>
        <Field id="maintenance-note" label="Observação (opcional)" help="Ex.: lavou com água, trocou o disjuntor.">
          <input
            id="maintenance-note"
            type="text"
            value={note}
            maxLength={NOTE_MAX_LENGTH}
            onChange={(e) => setNote(e.target.value)}
            disabled={saving}
            aria-describedby="maintenance-note-help"
            className={INPUT_CLASS}
          />
        </Field>
      </div>
      <FeedbackLine feedback={feedback} />
      <button type="submit" className={PRIMARY_BUTTON} disabled={saving} aria-busy={saving}>
        {saving ? 'Registrando...' : 'Registrar manutenção'}
      </button>
      <LoadingAnnouncement active={saving} message="Registrando manutenção, aguarde." />
    </form>
  )
}

function MaintenanceList({
  plantId,
  data,
  loading,
  error,
  onRetry,
  canWrite,
  onDeleted,
}: {
  plantId: string
  data: MaintenanceEventsResponse | null
  loading: boolean
  error: string | null
  onRetry: () => void
  canWrite: boolean
  onDeleted: () => void
}) {
  if (error && !data) return <RetryableError message={error} onRetry={onRetry} />
  if (!data) {
    return loading ? (
      <div className="h-24 animate-pulse rounded-lg bg-[var(--color-surface-subtle)]" aria-hidden="true" />
    ) : null
  }
  if (data.events.length === 0) {
    return <p className="text-sm text-[var(--color-text-secondary)]">Nenhuma manutenção registrada ainda.</p>
  }
  return (
    <ul className="divide-y divide-[var(--color-border)]" aria-label="Manutenções registradas">
      {data.events.map((event) => (
        <MaintenanceItem
          key={event.id}
          plantId={plantId}
          event={event}
          normalVariationPercent={data.normal_variation_percent}
          canWrite={canWrite}
          onDeleted={onDeleted}
        />
      ))}
    </ul>
  )
}

function MaintenanceItem({
  plantId,
  event,
  normalVariationPercent,
  canWrite,
  onDeleted,
}: {
  plantId: string
  event: MaintenanceEvent
  normalVariationPercent: string
  canWrite: boolean
  onDeleted: () => void
}) {
  const [confirming, setConfirming] = useState(false)
  const [deleting, setDeleting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const alive = useAlive()

  async function handleDelete() {
    setDeleting(true)
    setError(null)
    try {
      const response = await deleteMaintenanceEvent(plantId, event.id)
      if (!alive.current) return
      if (response.ok || response.status === 404) {
        onDeleted()
        return
      }
      setError(
        response.status === 403
          ? 'Seu perfil não tem permissão para remover manutenções.'
          : 'Não foi possível remover agora. Tente novamente.',
      )
    } catch {
      if (alive.current) setError('Não foi possível remover agora. Tente novamente.')
    } finally {
      if (alive.current) setDeleting(false)
    }
  }

  return (
    <li className="space-y-2 py-3 first:pt-0 last:pb-0">
      <p className="text-sm font-semibold text-[var(--color-text-primary)]">{maintenanceHeading(event)}</p>
      <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
        {maintenanceEffectSentence(event.effect, normalVariationPercent)}
      </p>
      {error && (
        <p role="alert" className="text-sm text-[var(--color-danger-text)]">
          {error}
        </p>
      )}
      {canWrite &&
        (confirming ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm text-[var(--color-text-primary)]">Remover este registro?</span>
            <button
              type="button"
              className={SECONDARY_BUTTON}
              onClick={handleDelete}
              disabled={deleting}
              aria-busy={deleting}
            >
              {deleting ? 'Removendo...' : 'Sim, remover'}
            </button>
            <button type="button" className={SECONDARY_BUTTON} onClick={() => setConfirming(false)} disabled={deleting}>
              Cancelar
            </button>
          </div>
        ) : (
          <button
            type="button"
            className={SECONDARY_BUTTON}
            onClick={() => setConfirming(true)}
            aria-label={`Remover ${maintenanceHeading(event)}`}
          >
            Remover
          </button>
        ))}
    </li>
  )
}
