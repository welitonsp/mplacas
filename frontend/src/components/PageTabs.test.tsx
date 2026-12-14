import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { PageTabs } from './PageTabs'

const tabs = [
  { to: '/dashboard/energia', label: 'Visão geral' },
  { to: '/dashboard/energia/tecnico', label: 'Detalhes técnicos' },
]

describe('PageTabs', () => {
  it('marca só a aba da rota atual, inclusive quando uma aba é prefixo da outra', () => {
    render(
      <MemoryRouter initialEntries={['/dashboard/energia/tecnico']}>
        <PageTabs label="Seções de Energia" tabs={tabs} />
      </MemoryRouter>,
    )
    const nav = screen.getByRole('navigation', { name: 'Seções de Energia' })
    expect(nav).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Detalhes técnicos' })).toHaveAttribute('aria-current', 'page')
    expect(screen.getByRole('link', { name: 'Visão geral' })).not.toHaveAttribute('aria-current')
  })
})
