// Parser do contrato de `GET /day-curve` (item 3 das melhorias): a curva de
// potência do dia, a cada ~5 minutos, de cada inversor e da usina inteira.
//
// Nenhum cálculo de domínio acontece aqui: a soma da usina, os picos e a
// energia de cada curva já vêm prontos do backend (`daycurve/router.py`). O
// parser só valida forma; `minuteOfDay` só converte o rótulo "HH:MM" em
// posição no eixo do gráfico.

export type DayCurvePoint = [time: string, watts: number]
export type DayCurveTotalPoint = [time: string, watts: number | null]

export interface DayCurveDevice {
  serial_number: string
  model_name: string | null
  // Energia somada pela própria curva, em kWh, como texto decimal.
  energy_kwh: string
  // Produção do dia registrada para o inversor e quanto a curva cobre dela
  // (em %, sem casas), ambos calculados no backend; `null` sem produção.
  day_energy_kwh: string | null
  coverage_percent: string | null
  peak_w: number | null
  peak_at: string | null
  first_at: string | null
  last_at: string | null
  points: DayCurvePoint[]
}

export interface DayCurveResponse {
  plant_id: string
  // Dia mostrado (`YYYY-MM-DD`); `null` quando ainda não há nenhuma curva.
  date: string | null
  // Dias com curva, do mais recente para o mais antigo.
  available_dates: string[]
  devices: DayCurveDevice[]
  // Inversores que produziram no dia mas ficaram sem curva: a soma da usina
  // está sem eles.
  missing_devices: string[]
  total: { peak_w: number | null; peak_at: string | null; points: DayCurveTotalPoint[] }
}

const TIME = /^([01]\d|2[0-3]):[0-5]\d$/
const DAY = /^\d{4}-\d{2}-\d{2}$/

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function invalid(key: string): never {
  throw new Error(`Resposta inválida da API: ${key}`)
}

function watts(value: unknown, key: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) invalid(key)
  return value
}

function nullableWatts(value: unknown, key: string): number | null {
  return value === null ? null : watts(value, key)
}

function nullableDecimal(value: unknown, key: string): string | null {
  if (value === null || value === undefined) return null
  if (typeof value !== 'string' || !Number.isFinite(Number(value))) invalid(key)
  return value
}

function nullableTime(value: unknown, key: string): string | null {
  if (value === null) return null
  if (typeof value !== 'string' || !TIME.test(value)) invalid(key)
  return value
}

function requireTime(value: unknown, key: string): string {
  const time = nullableTime(value, key)
  if (time === null) invalid(key)
  return time
}

function points<T>(value: unknown, key: string, read: (raw: unknown) => T): [string, T][] {
  if (!Array.isArray(value)) invalid(key)
  return value.map((raw) => {
    if (!Array.isArray(raw) || raw.length !== 2) invalid(key)
    return [requireTime(raw[0], key), read(raw[1])]
  })
}

function parseDevice(raw: unknown): DayCurveDevice {
  if (!isRecord(raw)) invalid('devices')
  const serial = raw.serial_number
  if (typeof serial !== 'string' || serial.trim() === '') invalid('devices.serial_number')
  const model = raw.model_name
  if (model !== null && model !== undefined && typeof model !== 'string') invalid('devices.model_name')
  const energy = raw.energy_kwh
  if (typeof energy !== 'string' || !Number.isFinite(Number(energy))) invalid('devices.energy_kwh')
  return {
    serial_number: serial,
    model_name: typeof model === 'string' && model.trim() !== '' ? model : null,
    energy_kwh: energy,
    day_energy_kwh: nullableDecimal(raw.day_energy_kwh, 'devices.day_energy_kwh'),
    coverage_percent: nullableDecimal(raw.coverage_percent, 'devices.coverage_percent'),
    peak_w: nullableWatts(raw.peak_w, 'devices.peak_w'),
    peak_at: nullableTime(raw.peak_at, 'devices.peak_at'),
    first_at: nullableTime(raw.first_at, 'devices.first_at'),
    last_at: nullableTime(raw.last_at, 'devices.last_at'),
    points: points(raw.points, 'devices.points', (value) => watts(value, 'devices.points')),
  }
}

export function parseDayCurve(payload: unknown): DayCurveResponse {
  if (!isRecord(payload)) invalid('corpo')
  const plantId = payload.plant_id
  if (typeof plantId !== 'string' || plantId === '') invalid('plant_id')
  const date = payload.date
  if (date !== null && (typeof date !== 'string' || !DAY.test(date))) invalid('date')
  const available = payload.available_dates
  if (!Array.isArray(available) || available.some((d) => typeof d !== 'string' || !DAY.test(d))) {
    invalid('available_dates')
  }
  if (!Array.isArray(payload.devices)) invalid('devices')
  const missing = payload.missing_devices ?? []
  if (!Array.isArray(missing) || missing.some((serial) => typeof serial !== 'string')) invalid('missing_devices')
  const total = payload.total
  if (!isRecord(total)) invalid('total')
  return {
    plant_id: plantId,
    date,
    available_dates: available as string[],
    devices: payload.devices.map(parseDevice),
    missing_devices: missing as string[],
    total: {
      peak_w: nullableWatts(total.peak_w, 'total.peak_w'),
      peak_at: nullableTime(total.peak_at, 'total.peak_at'),
      points: points(total.points, 'total.points', (value) => nullableWatts(value, 'total.points')),
    },
  }
}

/** Minuto do dia de um rótulo "HH:MM" já validado pelo parser. */
export function minuteOfDay(time: string): number {
  const [hours, minutes] = time.split(':')
  return Number(hours) * 60 + Number(minutes)
}
