import { useEffect, useRef, useState } from 'react'
import { Card } from './Card'
import { RetryableError } from './RetryableError'
import { niceAxisMax } from './charts/ColumnSeries'
import { formatFullDate, formatNumber } from '../lib/format'
import { minuteOfDay, type DayCurveDevice, type DayCurveResponse } from '../lib/dashboard/day-curve-contracts'

// Curva do dia (item 3 das melhorias): potência a cada ~5 minutos da usina
// inteira e de cada inversor, lida da NEPViewer na coleta das 6h07 e só
// gravada quando a energia da curva bate com a produção do dia. Primitiva SVG
// pura, como os outros gráficos (skill `chart-standards`). Tudo o que é
// número de domínio (soma da usina, picos, energia) vem pronto do backend;
// aqui só se desenha. Cores com papel fixo (ADR-077): verde = usina; os
// inversores em cinza de referência, um tracejado para cada um.

const DEFAULT_WIDTH = 720
const MIN_WIDTH = 280
const HEIGHT = 260
const TOP = 16
const BOTTOM = 36
const LEFT = 56
const RIGHT = 16
const DASHES = ['6 4', '2 4', '10 4 2 4']

function useMeasuredWidth() {
  const ref = useRef<HTMLElement | null>(null)
  const [width, setWidth] = useState(DEFAULT_WIDTH)
  useEffect(() => {
    const element = ref.current
    if (!element || typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver((entries) => {
      const measured = Math.round(entries[0]?.contentRect.width ?? 0)
      if (measured > 0) setWidth(Math.max(MIN_WIDTH, measured))
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  return { ref, width }
}

/** Potência para leitura: abaixo de 1 kW em W, acima em kW com uma casa. */
export function formatPower(watts: number | null): string {
  if (watts == null) return '—'
  if (watts < 1000) return `${formatNumber(watts, 0)} W`
  return `${formatNumber(watts / 1000, 1)} kW`
}

function deviceLabel(device: DayCurveDevice): string {
  return device.model_name ? `${device.serial_number} (${device.model_name})` : device.serial_number
}

// A curva pode vir com buracos (comunicação ruim): quando ela não cobre a
// produção registrada do dia, o painel diz quanto cobriu, com o % do backend.
function coverageNote(device: DayCurveDevice): string {
  const coverage = Number(device.coverage_percent)
  if (device.coverage_percent == null || (coverage >= 90 && coverage <= 110)) return ''
  return ` A curva soma ${device.coverage_percent}% dos ${formatNumber(device.day_energy_kwh, 1)} kWh registrados no dia, então tem trechos sem leitura.`
}

// Mesmo limite de `MAX_INTERPOLATION_GAP_MINUTES` do backend.
const MAX_GAP_MINUTES = 30

function DayCurveChart({ curve, ariaLabel }: { curve: DayCurveResponse; ariaLabel: string }) {
  const { ref, width: WIDTH } = useMeasuredWidth()
  const total = curve.total.points
  const allTimes = [...total.map(([time]) => time), ...curve.devices.flatMap((d) => d.points.map(([time]) => time))]
  if (allTimes.length < 2) return null
  const minutes = allTimes.map(minuteOfDay)
  const start = Math.floor(Math.min(...minutes) / 60) * 60
  const end = Math.max(start + 60, Math.ceil(Math.max(...minutes) / 60) * 60)
  const highest = Math.max(
    curve.total.peak_w ?? 0,
    ...curve.devices.map((d) => d.peak_w ?? 0),
  )
  const max = niceAxisMax(highest > 0 ? highest : 1000)
  const plotW = WIDTH - LEFT - RIGHT
  const plotH = HEIGHT - TOP - BOTTOM
  const x = (minute: number) => LEFT + ((minute - start) / (end - start)) * plotW
  const y = (watts: number) => TOP + plotH - (watts / max) * plotH
  // Uma lacuna (`null`) ou um intervalo maior que 30 min entre leituras
  // interrompe o traço, como o backend faz no total: buraco não vira geração.
  const path = (points: [string, number | null][]) => {
    let pen = 'M'
    let previous: number | null = null
    return points
      .map(([time, watts]) => {
        if (watts == null) {
          pen = 'M'
          previous = null
          return ''
        }
        const minute = minuteOfDay(time)
        if (previous != null && minute - previous > MAX_GAP_MINUTES) pen = 'M'
        previous = minute
        const segment = `${pen}${x(minute).toFixed(1)},${y(watts).toFixed(1)}`
        pen = 'L'
        return segment
      })
      .join(' ')
  }
  const ticks = [0, 1, 2, 3, 4].map((k) => (max * k) / 4)
  const hourStep = WIDTH < 480 ? 3 : 2
  const hours: number[] = []
  for (let hour = start / 60; hour * 60 <= end; hour += 1) if (hour % hourStep === 0) hours.push(hour)

  return (
    <figure className="m-0" ref={ref}>
      <svg viewBox={`0 0 ${WIDTH} ${HEIGHT}`} role="img" aria-label={ariaLabel} className="h-auto w-full">
        {ticks.map((tick) => (
          <g key={tick}>
            <line x1={LEFT} x2={LEFT + plotW} y1={y(tick)} y2={y(tick)} stroke="var(--color-chart-grid)" />
            <text x={LEFT - 8} y={y(tick) + 4} textAnchor="end" fontSize="12" fill="var(--color-text-secondary)">
              {formatPower(tick)}
            </text>
          </g>
        ))}
        {hours.map((hour) => (
          <text
            key={hour}
            x={x(hour * 60)}
            y={HEIGHT - BOTTOM + 20}
            textAnchor="middle"
            fontSize="12"
            fill="var(--color-text-secondary)"
          >
            {`${hour}h`}
          </text>
        ))}
        {curve.devices.length > 1 &&
          curve.devices.map((device, index) => (
            <path
              key={device.serial_number}
              data-testid="day-curve-device-line"
              d={path(device.points)}
              fill="none"
              stroke="var(--color-chart-reference)"
              strokeWidth="1.5"
              strokeDasharray={DASHES[index % DASHES.length]}
            />
          ))}
        <path
          data-testid="day-curve-total-line"
          d={path(total)}
          fill="none"
          stroke="var(--color-energy-solar)"
          strokeWidth="3"
        />
      </svg>
      <div className="sr-only">
        <table>
          <caption>{ariaLabel}</caption>
          <thead>
            <tr>
              <th scope="col">Horário</th>
              <th scope="col">Usina</th>
            </tr>
          </thead>
          <tbody>
            {total
              .filter(([time]) => minuteOfDay(time) % 30 === 0)
              .map(([time, watts]) => (
                <tr key={time}>
                  <td>{time}</td>
                  <td>{formatPower(watts)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>
    </figure>
  )
}

export function DayCurveSection({
  curve,
  loading,
  error,
  onRetry,
  onSelectDate,
}: {
  curve: DayCurveResponse | null
  loading: boolean
  error: string | null
  onRetry: () => void
  onSelectDate: (date: string) => void
}) {
  if (error) return <RetryableError message={error} onRetry={onRetry} />
  if (!curve) {
    return (
      <Card>
        <p className="text-sm text-[var(--color-text-secondary)]">{loading ? 'Carregando a curva do dia…' : ''}</p>
      </Card>
    )
  }
  if (curve.date === null) {
    return (
      <Card>
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
          A curva do dia aparece depois da próxima coleta das 6h07.
        </p>
      </Card>
    )
  }
  const day = curve.date
  const dates = curve.available_dates.includes(day) ? curve.available_dates : [day, ...curve.available_dates]
  const ariaLabel = `Potência da usina ao longo de ${formatFullDate(day)}`

  return (
    <Card className="sm:p-6">
      <div className="mb-4 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm leading-6 text-[var(--color-text-primary)]" data-testid="day-curve-summary">
          {curve.total.peak_w != null && curve.total.peak_at
            ? `Pico da usina: ${formatPower(curve.total.peak_w)} às ${curve.total.peak_at}.`
            : 'Não há curva gravada para este dia.'}
        </p>
        <div className="flex items-center gap-2">
          <label htmlFor="day-curve-date" className="text-xs font-medium text-gray-600">
            Dia
          </label>
          <select
            id="day-curve-date"
            value={day}
            disabled={loading}
            onChange={(event) => onSelectDate(event.target.value)}
            className="min-h-[44px] rounded-lg border border-gray-300 px-2 py-1.5 text-sm text-gray-900 focus:border-[var(--color-brand-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--color-brand-primary)] focus-visible:ring-2 disabled:opacity-50"
          >
            {dates.map((date) => (
              <option key={date} value={date}>
                {formatFullDate(date)}
              </option>
            ))}
          </select>
        </div>
      </div>
      {curve.missing_devices.length > 0 && curve.devices.length > 0 && (
        <p className="mb-3 text-sm leading-6 text-[var(--color-text-secondary)]" data-testid="day-curve-missing">
          {`Sem curva de ${curve.missing_devices.join(' e ')} neste dia, então a linha da usina soma só ${curve.devices.length === 1 ? 'o outro inversor' : 'os outros inversores'}.`}
        </p>
      )}
      {curve.devices.length > 0 && <DayCurveChart curve={curve} ariaLabel={ariaLabel} />}
      {curve.devices.length > 0 && (
        <ul className="mt-4 space-y-2 text-sm leading-6 text-[var(--color-text-secondary)]">
          {curve.devices.length > 1 && (
            <li>
              <svg width="28" height="8" aria-hidden="true" className="mr-2 inline-block align-middle">
                <line x1="0" x2="28" y1="4" y2="4" stroke="var(--color-energy-solar)" strokeWidth="3" />
              </svg>
              <span className="font-semibold text-[var(--color-text-primary)]">Usina inteira</span>
              {': soma dos inversores.'}
            </li>
          )}
          {curve.devices.map((device, index) => (
            <li key={device.serial_number} data-testid="day-curve-device">
              {curve.devices.length > 1 && (
                <svg width="28" height="8" aria-hidden="true" className="mr-2 inline-block align-middle">
                  <line
                    x1="0"
                    x2="28"
                    y1="4"
                    y2="4"
                    stroke="var(--color-chart-reference)"
                    strokeWidth="1.5"
                    strokeDasharray={DASHES[index % DASHES.length]}
                  />
                </svg>
              )}
              <span className="font-semibold text-[var(--color-text-primary)]">{deviceLabel(device)}</span>
              {`: pico de ${formatPower(device.peak_w)}${device.peak_at ? ` às ${device.peak_at}` : ''}, `}
              {`${formatNumber(device.energy_kwh, 1)} kWh`}
              {device.first_at && device.last_at ? `, gerando das ${device.first_at} às ${device.last_at}.` : '.'}
              {coverageNote(device)}
            </li>
          ))}
        </ul>
      )}
    </Card>
  )
}
