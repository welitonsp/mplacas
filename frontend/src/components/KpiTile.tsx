import type { ReactNode } from 'react'

// Cartão de indicador (KPI) do padrão de painel 2026-12, regra 3: os números
// que respondem à pergunta da tela ficam numa faixa no topo, cada um com o
// selo de QUALIDADE do dado (Medido, Estimado, Preliminar…) — nunca um número
// sem dizer de onde veio.
//
// Três estados explícitos, como nos sistemas de design de referência
// (Material 3, Fluent): carregando (esqueleto, `aria-busy`), indisponível
// (texto dizendo por quê — nunca um 0 ou um traço mudo) e pronto.

export type KpiTone = 'neutral' | 'success' | 'warning' | 'danger' | 'brand'

const CHIP_CLASS: Record<KpiTone, string> = {
  neutral: 'bg-[var(--color-gray-100)] text-[var(--color-chart-reference)]',
  success: 'bg-[var(--color-success-light)] text-[var(--color-success-text)]',
  warning: 'bg-[var(--color-warning-light)] text-[var(--color-warning-text)]',
  danger: 'bg-[var(--color-danger-light)] text-[var(--color-danger-text)]',
  brand: 'bg-[var(--color-brand-primary-light)] text-[var(--color-brand-primary)]',
}

const VALUE_CLASS: Record<'default' | 'success' | 'brand', string> = {
  default: 'text-[var(--color-text-primary)]',
  success: 'text-[var(--color-success-text)]',
  brand: 'text-[var(--color-brand-primary)]',
}

export type KpiTileProps = {
  label: string
  foot?: ReactNode
} & (
  | { state: 'loading' }
  | { state: 'unavailable'; unavailableText: string }
  | {
      state: 'ready'
      value: string
      unit?: string
      valueTone?: 'default' | 'success' | 'brand'
      chip?: { text: string; tone: KpiTone }
    }
)

export function KpiTile(props: KpiTileProps) {
  const { label, foot } = props
  return (
    <div
      data-testid="kpi-tile"
      aria-busy={props.state === 'loading' || undefined}
      className="relative flex h-full min-w-0 flex-col gap-2 overflow-hidden rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] p-4 shadow-[var(--shadow-card)] sm:p-5"
    >
      {/* "Linha de energia" (critério de 14/12/2026: fácil de entender, com
          toque futurista): faixa fina em degradê do verde solar para o azul da
          marca no topo do cartão. Só decoração — não carrega informação, não
          fica atrás de texto e por isso não mexe no contraste. */}
      <span
        aria-hidden="true"
        data-testid="kpi-energy-line"
        className="pointer-events-none absolute inset-x-0 top-0 h-[3px]"
        style={{ backgroundImage: 'linear-gradient(90deg, var(--color-energy-solar), var(--color-brand-primary))' }}
      />
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <p className="min-w-0 text-[13px] font-medium text-[var(--color-text-secondary)]">{label}</p>
        {props.state === 'ready' && props.chip && (
          <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-semibold ${CHIP_CLASS[props.chip.tone]}`}>
            {props.chip.text}
          </span>
        )}
      </div>

      {props.state === 'loading' && (
        <>
          <span className="sr-only">Carregando</span>
          <span aria-hidden="true" className="h-7 w-28 animate-pulse rounded-lg bg-[var(--color-surface-sunken)] motion-reduce:animate-none" />
          <span aria-hidden="true" className="h-3.5 w-36 max-w-full animate-pulse rounded bg-[var(--color-surface-sunken)] motion-reduce:animate-none" />
        </>
      )}

      {props.state === 'unavailable' && (
        <p className="text-sm font-semibold text-[var(--color-text-secondary)]">{props.unavailableText}</p>
      )}

      {props.state === 'ready' && (
        <p className="flex min-w-0 flex-wrap items-baseline gap-x-1.5">
          <span
            className={`font-display text-2xl font-semibold leading-none tabular-nums lg:text-[28px] ${VALUE_CLASS[props.valueTone ?? 'default']}`}
          >
            {props.value}
          </span>
          {props.unit && <span className="text-sm text-[var(--color-text-secondary)]">{props.unit}</span>}
        </p>
      )}

      {props.state !== 'loading' && foot && (
        <div className="mt-auto text-[13px] leading-5 text-[var(--color-text-secondary)]">{foot}</div>
      )}
    </div>
  )
}
