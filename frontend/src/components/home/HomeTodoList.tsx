import { Link } from 'react-router'
import { ChevronRight, ClipboardCheck, FileText, OctagonAlert, Scale, Settings2, type LucideIcon } from 'lucide-react'
import type { HomeTodo } from '../../lib/dashboard/home'
import { DASHBOARD_FINANCIAL_PATH, DASHBOARD_PRODUCTION_PATH, DASHBOARD_SETUP_PATH } from '../../routes'

// Cada tarefa é uma linha de ação inteira clicável (padrão de painel
// 2026-12, regra 6): ícone, o que fazer e o porquê, e a seta de "abrir".
const ROW_CLASS =
  'flex min-h-[44px] w-full items-center gap-3 rounded-xl px-3 py-3 text-left transition-colors duration-150 hover:bg-[var(--color-surface-sunken)] focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-brand-primary)] motion-reduce:transition-none'

const LINK_TARGET: Record<'setup' | 'bills' | 'energy', { to: string; icon: LucideIcon }> = {
  setup: { to: DASHBOARD_SETUP_PATH, icon: Settings2 },
  bills: { to: `${DASHBOARD_FINANCIAL_PATH}#faturas`, icon: FileText },
  // A aba Energia não tem âncora para a lista de ciclos: leva à aba.
  energy: { to: DASHBOARD_PRODUCTION_PATH, icon: Scale },
}

function RowContent({ todo, icon: Icon }: { todo: HomeTodo; icon: LucideIcon }) {
  return (
    <>
      <span
        aria-hidden="true"
        className="flex h-9 w-9 shrink-0 items-center justify-center rounded-[var(--radius-control)] bg-[var(--color-brand-primary-light)] text-[var(--color-brand-primary)]"
      >
        <Icon className="h-[18px] w-[18px]" />
      </span>
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="text-sm font-semibold text-[var(--color-text-primary)]">{todo.title}</span>
        <span className="text-[13px] leading-5 text-[var(--color-text-secondary)]">{todo.detail}</span>
      </span>
      <ChevronRight aria-hidden="true" className="h-4 w-4 shrink-0 text-[var(--color-gray-400)]" />
    </>
  )
}

// "Precisa de você" (ADR-083): só tarefas com ação concreta.
// - "Nada pendente." só quando o cadastro E o histórico mensal (créditos do
//   último ciclo) foram de fato lidos: falha ou espera não viram "zero
//   pendências" (indisponível nunca é zero). Enquanto o histórico carrega, a
//   lista fica só com o título (mesma apresentação de quando o cadastro carrega).
// - Diagnóstico crítico leva à lista completa, visível no próprio Início.
export function HomeTodoList({
  todos,
  setupStatus,
  historyStatus,
  calmNote,
  onOpenDiagnostics,
}: {
  todos: readonly HomeTodo[]
  setupStatus: 'ready' | 'loading' | 'error'
  historyStatus: 'ready' | 'loading' | 'unavailable'
  calmNote: string | null
  onOpenDiagnostics: () => void
}) {
  return (
    <section
      aria-labelledby="home-todo-heading"
      className="flex h-full flex-col gap-3 rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface)] p-5 shadow-[var(--shadow-card)] sm:p-6"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id="home-todo-heading" className="font-display text-lg font-semibold text-[var(--color-text-primary)]">
          Precisa de você
        </h2>
        {todos.length > 0 && (
          <span className="shrink-0 rounded-full bg-[var(--color-warning-light)] px-2 py-0.5 text-xs font-semibold text-[var(--color-warning-text)]">
            {todos.length === 1 ? '1 item' : `${todos.length} itens`}
          </span>
        )}
      </div>

      {todos.length > 0 && (
        <ul className="-mx-3 flex flex-col divide-y divide-[var(--color-border)]">
          {todos.map((todo) => (
            <li key={todo.key}>
              {todo.target === 'diagnostics' ? (
                <button type="button" onClick={onOpenDiagnostics} className={ROW_CLASS}>
                  <RowContent todo={todo} icon={OctagonAlert} />
                </button>
              ) : (
                <Link to={LINK_TARGET[todo.target].to} className={ROW_CLASS}>
                  <RowContent todo={todo} icon={LINK_TARGET[todo.target].icon} />
                </Link>
              )}
            </li>
          ))}
        </ul>
      )}

      {todos.length === 0 && setupStatus === 'ready' && historyStatus === 'ready' && (
        <div className="flex items-center gap-3 rounded-xl bg-[var(--color-success-light)] px-3 py-3">
          <ClipboardCheck aria-hidden="true" className="h-5 w-5 shrink-0 text-[var(--color-success-text)]" />
          <p className="text-sm font-semibold text-[var(--color-text-primary)]">Nada pendente.</p>
        </div>
      )}

      {todos.length === 0 && setupStatus !== 'loading' && historyStatus === 'unavailable' && (
        <p className="text-[13px] leading-5 text-[var(--color-text-secondary)]">
          Não foi possível conferir os créditos do último ciclo agora.
        </p>
      )}

      {setupStatus === 'error' && (
        <p className="text-[13px] leading-5 text-[var(--color-text-secondary)]">
          Não foi possível conferir o cadastro e as faturas pendentes agora. Use Atualizar para tentar de novo.
        </p>
      )}

      {calmNote && <p className="text-[13px] leading-5 text-[var(--color-text-secondary)]">{calmNote}</p>}
    </section>
  )
}
