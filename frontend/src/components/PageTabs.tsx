import { NavLink } from 'react-router'

// Abas da página (padrão de painel 2026-12, regra 5): partes de uma mesma área
// lado a lado no topo, em vez de um link "abrir" no fim da tela. Cada aba é uma
// rota própria (endereço, voltar do navegador e foco do título continuam
// funcionando), por isso é navegação com `aria-current`, não `role="tab"`.
export function PageTabs({ label, tabs }: { label: string; tabs: ReadonlyArray<{ to: string; label: string }> }) {
  return (
    <nav aria-label={label} className="mt-5 border-b border-[var(--color-border)]">
      <ul className="-mb-px flex gap-1 overflow-x-auto">
        {tabs.map((tab) => (
          <li key={tab.to} className="shrink-0">
            <NavLink
              to={tab.to}
              end
              className={({ isActive }) =>
                `inline-flex min-h-[44px] items-center border-b-2 px-3 text-sm font-semibold transition-colors duration-150 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-[var(--color-brand-primary)] motion-reduce:transition-none ${
                  isActive
                    ? 'border-[var(--color-brand-primary)] text-[var(--color-brand-primary)]'
                    : 'border-transparent text-[var(--color-text-secondary)] hover:border-[var(--color-gray-300)] hover:text-[var(--color-text-primary)]'
                }`
              }
            >
              {tab.label}
            </NavLink>
          </li>
        ))}
      </ul>
    </nav>
  )
}
