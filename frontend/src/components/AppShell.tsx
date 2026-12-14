import type { ReactNode } from 'react'
import { AppHeader } from './AppHeader'
import { BrandMark } from './BrandMark'

const MAIN_ID = 'conteudo'

// Casca do app (Frente S): header fixo + skip link + container/padding que
// antes vivia solto dentro de `DashboardPage`. O `AppHeader` resolve o nome
// da usina sozinho, via `PlantSelector`/`PlantContext` (ADR-069, Etapa D).
//
// `subnav` (ADR-072, Etapa 1): slot opcional renderizado entre `AppHeader` e
// `<main>` — usado pelo `DashboardLayout` para o `DashboardNav` dos módulos.
// Fica FORA do `<main>` de propósito: o skip-link aponta para `#conteudo`, e
// não deve cair em cima de mais um nível de navegação.
export function AppShell({ children, subnav }: { children: ReactNode; subnav?: ReactNode }) {
  if (!subnav) {
    return (
      <div className="min-h-screen bg-[var(--color-surface-subtle)] text-[var(--color-text-primary)]">
        <a
          href={`#${MAIN_ID}`}
          className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-[var(--color-surface)] focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-gray-900 focus:shadow-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
        >
          Pular para o conteúdo
        </a>

        <AppHeader />

        <main id={MAIN_ID} className="mx-auto max-w-7xl 2xl:max-w-[96rem] px-3 py-5 sm:px-6 sm:py-8 lg:px-8 md:py-10">
          {children}
        </main>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-[var(--color-surface-subtle)] text-[var(--color-text-primary)]">
      <a
        href={`#${MAIN_ID}`}
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-[var(--color-surface)] focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-gray-900 focus:shadow-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
      >
        Pular para o conteúdo
      </a>

      <AppHeader withSidebar />

      {/* Menu lateral (padrão de painel 2026-12): a partir de `lg` é uma faixa
          marinho fixa à esquerda, da altura da tela, com a marca no topo — o
          desenho de painel profissional (Material 3 "navigation drawer",
          Fluent "nav"). No celular o `DashboardNav` continua sendo a barra
          FIXA no rodapé; o `pb-28` do `<main>` reserva o espaço para ela não
          cobrir o fim da página.

          Fica ANTES do `<main>` no DOM e fora dele (o skip-link pula direto
          para o conteúdo). `min-w-0` é obrigatório nos itens que encolhem
          (achado V-7, `e2e/overflow.spec.ts`). */}
      <aside className="min-w-0 lg:fixed lg:inset-y-0 lg:left-0 lg:z-40 lg:flex lg:w-60 lg:flex-col lg:bg-[var(--color-sidebar-bg)] xl:w-64">
        <div className="hidden h-16 shrink-0 items-center px-5 lg:flex">
          <BrandMark className="text-[var(--color-sidebar-text)]" />
        </div>
        <div className="lg:flex-1 lg:overflow-y-auto lg:px-3 lg:pb-6 lg:pt-2">{subnav}</div>
      </aside>

      <div className="lg:pl-60 xl:pl-64">
        <main
          id={MAIN_ID}
          className="mx-auto min-w-0 max-w-7xl px-4 pb-28 pt-6 sm:px-6 sm:pt-8 lg:px-8 lg:pb-12 2xl:max-w-[96rem]"
        >
          {children}
        </main>
      </div>
    </div>
  )
}
