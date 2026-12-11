import { type FormEvent, useState } from 'react'
import { updateTechnicalConfiguration, type TechnicalConfigurationUpdatePayload } from '../../lib/api'
import type { ModuleTechnology, PlantSetup } from '../../lib/dashboard/plant-setup-contracts'
import { normalizeMeasurement } from '../../lib/forms/decimal'
import { Card } from '../../components/Card'
import { LoadingAnnouncement } from '../../components/LoadingAnnouncement'
import { SectionTitle } from '../../components/SectionTitle'
import {
  INPUT_CLASS, PRIMARY_BUTTON, type Feedback, differs, toInput, saveErrorMessage, Field, FeedbackLine,
} from './plant-setup-form-controls'

const TECHNOLOGY_OPTIONS: ReadonlyArray<{ value: ModuleTechnology; label: string }> = [
  { value: 'MONOCRYSTALLINE_SILICON', label: 'Monocristalino (o mais comum hoje)' },
  { value: 'POLYCRYSTALLINE_SILICON', label: 'Policristalino' },
  { value: 'THIN_FILM', label: 'Filme fino' },
  { value: 'OTHER', label: 'Outra / não sei' },
]

// Azimute medido a partir do Norte, no sentido horário (0° = Norte, 90° =
// Leste), a mesma convenção de `photovoltaic/poa.py`. No Brasil, o ideal é
// virar as placas para o Norte.
const DIRECTION_OPTIONS: ReadonlyArray<{ degrees: string; label: string }> = [
  { degrees: '0', label: 'Norte (o ideal no Brasil)' },
  { degrees: '45', label: 'Nordeste' },
  { degrees: '90', label: 'Leste' },
  { degrees: '135', label: 'Sudeste' },
  { degrees: '180', label: 'Sul' },
  { degrees: '225', label: 'Sudoeste' },
  { degrees: '270', label: 'Oeste' },
  { degrees: '315', label: 'Noroeste' },
]
const CUSTOM_DIRECTION = 'custom'

export function InstallationForm({ setup, onSaved }: { setup: PlantSetup; onSaved: () => void }) {
  const initialDirection =
    setup.arrayAzimuthDegrees == null
      ? ''
      : (DIRECTION_OPTIONS.find((option) => Number(option.degrees) === Number(setup.arrayAzimuthDegrees))
          ?.degrees ?? CUSTOM_DIRECTION)
  const [month, setMonth] = useState(setup.commissionedOn ? setup.commissionedOn.slice(0, 7) : '')
  const [dcKwp, setDcKwp] = useState(toInput(setup.dcCapacityKwp))
  const [acKw, setAcKw] = useState(toInput(setup.acCapacityKw))
  const [technology, setTechnology] = useState<string>(setup.moduleTechnology ?? '')
  const [tilt, setTilt] = useState(toInput(setup.arrayTiltDegrees))
  const [direction, setDirection] = useState(initialDirection)
  const [customAzimuth, setCustomAzimuth] = useState(
    initialDirection === CUSTOM_DIRECTION ? toInput(setup.arrayAzimuthDegrees) : '',
  )
  const [saving, setSaving] = useState(false)
  const [feedback, setFeedback] = useState<Feedback>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setFeedback(null)
    const payload: TechnicalConfigurationUpdatePayload = {}

    if (month) {
      if (!/^\d{4}-\d{2}$/.test(month)) {
        setFeedback({ tone: 'error', message: 'Informe o mês de ligação no formato mês/ano.' })
        return
      }
      const now = new Date()
      const current = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`
      if (month > current) {
        setFeedback({ tone: 'error', message: 'O mês de ligação não pode estar no futuro.' })
        return
      }
      // Só envia se mudou de mês: preserva um dia já gravado (ex.: dia 15).
      if (month !== (setup.commissionedOn ?? '').slice(0, 7)) payload.commissioned_on = `${month}-01`
    }

    const numberFields: Array<[string, string, keyof TechnicalConfigurationUpdatePayload, string | null]> = [
      ['Potência das placas', dcKwp, 'dc_capacity_kwp', setup.dcCapacityKwp],
      ['Potência do inversor', acKw, 'ac_capacity_kw', setup.acCapacityKw],
      ['Inclinação', tilt, 'array_tilt_degrees', setup.arrayTiltDegrees],
    ]
    for (const [label, raw, key, original] of numberFields) {
      const value = normalizeMeasurement(raw)
      if (value === undefined) {
        setFeedback({ tone: 'error', message: `${label}: use só números, por exemplo 4,4.` })
        return
      }
      if (value !== null && differs(value, original)) payload[key] = value
    }

    let azimuth: string | null | undefined = null
    if (direction === CUSTOM_DIRECTION) azimuth = normalizeMeasurement(customAzimuth)
    else if (direction !== '') azimuth = direction
    if (azimuth === undefined || (azimuth !== null && (Number(azimuth) < 0 || Number(azimuth) >= 360))) {
      setFeedback({ tone: 'error', message: 'Direção em graus: use um número de 0 a 359 (0 = Norte, 90 = Leste).' })
      return
    }
    if (azimuth !== null && differs(azimuth, setup.arrayAzimuthDegrees)) {
      payload.array_azimuth_degrees = azimuth
    }
    if (technology !== '' && technology !== setup.moduleTechnology) payload.module_technology = technology

    if (Object.keys(payload).length === 0) {
      setFeedback({ tone: 'success', message: 'Nada mudou desde o último salvamento.' })
      return
    }

    setSaving(true)
    try {
      const response = await updateTechnicalConfiguration(setup.plantId, payload)
      if (!response.ok) {
        setFeedback({ tone: 'error', message: await saveErrorMessage(response) })
        return
      }
      setFeedback({ tone: 'success', message: 'Dados da instalação salvos.' })
      onSaved()
    } catch {
      setFeedback({ tone: 'error', message: 'Não foi possível salvar agora. Tente novamente.' })
    } finally {
      setSaving(false)
    }
  }

  return (
    <section id="instalacao" aria-labelledby="instalacao-heading" className="scroll-mt-24">
      <SectionTitle as="h2" id="instalacao-heading">
        Instalação
      </SectionTitle>
      <Card className="sm:p-6">
        <form onSubmit={handleSubmit} noValidate className="space-y-5" aria-label="Dados da instalação">
          <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
            <Field
              id="setup-commissioned"
              label="Mês em que a usina foi ligada"
              help="O mês da primeira geração ou da liberação pela distribuidora."
            >
              <input
                id="setup-commissioned"
                type="month"
                value={month}
                onChange={(e) => setMonth(e.target.value)}
                disabled={saving}
                placeholder="2025-09"
                aria-describedby="setup-commissioned-help"
                className={INPUT_CLASS}
              />
            </Field>
            <Field
              id="setup-dc"
              label="Potência das placas (kWp)"
              help="Soma de todas as placas. Ex.: 8 placas de 550 W = 4,4 kWp."
            >
              <input
                id="setup-dc"
                type="text"
                inputMode="decimal"
                value={dcKwp}
                onChange={(e) => setDcKwp(e.target.value)}
                disabled={saving}
                placeholder="Ex.: 4,4"
                aria-describedby="setup-dc-help"
                className={INPUT_CLASS}
              />
            </Field>
            <Field
              id="setup-ac"
              label="Potência do inversor (kW, opcional)"
              help="Está na etiqueta ou no manual do inversor."
            >
              <input
                id="setup-ac"
                type="text"
                inputMode="decimal"
                value={acKw}
                onChange={(e) => setAcKw(e.target.value)}
                disabled={saving}
                placeholder="Ex.: 3"
                aria-describedby="setup-ac-help"
                className={INPUT_CLASS}
              />
            </Field>
            <Field id="setup-tech" label="Tecnologia das placas" help="Se não souber, escolha monocristalino.">
              <select
                id="setup-tech"
                value={technology}
                onChange={(e) => setTechnology(e.target.value)}
                disabled={saving}
                aria-describedby="setup-tech-help"
                className={INPUT_CLASS}
              >
                <option value="">Selecione</option>
                {TECHNOLOGY_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </Field>
            <Field
              id="setup-tilt"
              label="Inclinação das placas (graus)"
              help="Telhado comum fica entre 10° e 20°. Placa deitada = 0°."
            >
              <input
                id="setup-tilt"
                type="text"
                inputMode="decimal"
                value={tilt}
                onChange={(e) => setTilt(e.target.value)}
                disabled={saving}
                placeholder="Ex.: 15"
                aria-describedby="setup-tilt-help"
                className={INPUT_CLASS}
              />
            </Field>
            <Field
              id="setup-direction"
              label="Para onde as placas estão viradas"
              help="A direção para a qual a face da placa aponta."
            >
              <select
                id="setup-direction"
                value={direction}
                onChange={(e) => setDirection(e.target.value)}
                disabled={saving}
                aria-describedby="setup-direction-help"
                className={INPUT_CLASS}
              >
                <option value="">Selecione</option>
                {DIRECTION_OPTIONS.map((option) => (
                  <option key={option.degrees} value={option.degrees}>
                    {option.label}
                  </option>
                ))}
                <option value={CUSTOM_DIRECTION}>Outro ângulo (graus)</option>
              </select>
            </Field>
            {direction === CUSTOM_DIRECTION && (
              <Field
                id="setup-azimuth"
                label="Ângulo da direção (graus)"
                help="0 = Norte, 90 = Leste, 180 = Sul, 270 = Oeste."
              >
                <input
                  id="setup-azimuth"
                  type="text"
                  inputMode="decimal"
                  value={customAzimuth}
                  onChange={(e) => setCustomAzimuth(e.target.value)}
                  disabled={saving}
                  aria-describedby="setup-azimuth-help"
                  className={INPUT_CLASS}
                />
              </Field>
            )}
          </div>
          <FeedbackLine feedback={feedback} />
          <button type="submit" className={PRIMARY_BUTTON} disabled={saving} aria-busy={saving}>
            {saving ? 'Salvando...' : 'Salvar instalação'}
          </button>
          <LoadingAnnouncement active={saving} message="Salvando dados da instalação, aguarde." />
        </form>
      </Card>
    </section>
  )
}
