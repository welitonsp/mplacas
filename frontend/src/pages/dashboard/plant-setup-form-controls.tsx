import type { ReactNode } from 'react'

// `min-h-[44px]`: os campos tinham 41 px (auditoria visual, item 15).
export const INPUT_CLASS =
  'min-h-[44px] w-full rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-sm text-[var(--color-text-primary)] placeholder-[var(--color-gray-500)] transition-colors duration-150 focus:border-[var(--color-brand-primary)] focus:outline-none focus:ring-1 focus:ring-[var(--color-brand-primary)] disabled:opacity-50 motion-reduce:transition-none'

export const PRIMARY_BUTTON =
  'inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg bg-[var(--color-brand-primary)] px-4 py-2 text-sm font-semibold text-[var(--color-on-brand)] shadow-sm transition-colors duration-200 hover:bg-[var(--color-brand-primary-dark)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)] focus-visible:ring-offset-2 focus-visible:ring-offset-[var(--color-surface)] disabled:cursor-not-allowed disabled:opacity-60 motion-reduce:transition-none'

export const SECONDARY_BUTTON =
  'inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-[var(--color-border)] bg-[var(--color-surface)] px-4 py-2 text-sm font-semibold text-[var(--color-text-primary)] transition-colors duration-200 hover:bg-[var(--color-surface-subtle)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)] disabled:cursor-not-allowed disabled:opacity-60 motion-reduce:transition-none'

export type Feedback = { tone: 'success' | 'error'; message: string } | null

// "Mudou?" sem a armadilha de `Number(null) === 0`: um valor novo 0 (Norte,
// placa deitada) contra "nada salvo" é mudança, e precisa ser enviado.
export function differs(next: string, saved: string | null): boolean {
  return saved == null || Number(next) !== Number(saved)
}

export function toInput(value: string | null): string {
  if (value == null) return ''
  const numeric = Number(value)
  return Number.isFinite(numeric) ? String(numeric).replace('.', ',') : value
}

export async function saveErrorMessage(response: Response): Promise<string> {
  if (response.status === 403) return 'Seu perfil não tem permissão para alterar os dados da usina.'
  if (response.status === 404) return 'Usina não encontrada.'
  if (response.status === 422) {
    // Códigos de regra de negócio vêm como texto em `detail`; erros de esquema
    // vêm como lista e ficam na mensagem genérica.
    const detail = await response
      .clone()
      .json()
      .then((body: unknown) => (body as { detail?: unknown } | null)?.detail)
      .catch(() => undefined)
    if (detail === 'commissioned_on_in_future') return 'O mês de ligação não pode estar no futuro.'
    return 'Algum valor está fora do permitido. Revise os campos e tente de novo.'
  }
  return 'Não foi possível salvar agora. Tente novamente.'
}

export function Field({
  id,
  label,
  help,
  children,
}: {
  id: string
  label: string
  help?: string
  children: ReactNode
}) {
  return (
    <div className="min-w-0">
      <label htmlFor={id} className="mb-1 block text-[13px] font-semibold text-[var(--color-text-primary)]">
        {label}
      </label>
      {children}
      {help && (
        <p id={`${id}-help`} className="mt-1 text-xs leading-5 text-[var(--color-text-secondary)]">
          {help}
        </p>
      )}
    </div>
  )
}

export function FeedbackLine({ feedback }: { feedback: Feedback }) {
  if (!feedback) return null
  const className =
    feedback.tone === 'success'
      ? 'border-[var(--color-success)]/30 bg-[var(--color-success-light)] text-[var(--color-success-text)]'
      : 'border-[var(--color-danger)]/30 bg-[var(--color-danger-light)] text-[var(--color-danger-text)]'
  return (
    <div role={feedback.tone === 'error' ? 'alert' : 'status'} className={`rounded-lg border px-3 py-2 text-sm ${className}`}>
      {feedback.message}
    </div>
  )
}
