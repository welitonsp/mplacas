import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'

// Base da API fixa para o teste. Desde a ADR-102 `env.ts` não valida mais
// variável nenhuma (a base é sempre `/api`); o mock só torna as URLs
// esperadas explícitas neste arquivo.
vi.mock('../env', () => ({
  API_URL: 'https://api.example.test',
}))

const { LoginPage } = await import('./LoginPage')
const { AuthProvider } = await import('../contexts/AuthContext')
const { TokenStore } = await import('../lib/auth')
const { useAuth } = await import('../contexts/AuthContext')
const { apiFetch } = await import('../lib/api')
const { ProtectedRoute } = await import('../components/ProtectedRoute')

const SESSION_ENDED_TEXT = 'Sua sessão foi encerrada. Entre novamente.'

function Where() {
  const l = useLocation()
  return <p data-testid="where">{`${l.pathname}${l.search}${l.hash}`}</p>
}

function renderProtected(entry: string | { pathname: string; state: unknown }) {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/dashboard/*"
            element={
              <ProtectedRoute>
                <Where />
              </ProtectedRoute>
            }
          />
        </Routes>
      </AuthProvider>
    </MemoryRouter>
  )
}

function stubExpiringApi() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      if (String(input).endsWith('/auth/login')) {
        return new Response(JSON.stringify({ access_token: 'a1', refresh_token: 'r1' }), { status: 200 })
      }
      return new Response('{}', { status: 401 }) // dados e /auth/refresh
    }),
  )
}

function renderSessionProbe(onClick: () => void) {
  function Probe() {
    const { isAuthenticated } = useAuth()
    return <button onClick={onClick}>{isAuthenticated ? 'logado' : 'deslogado'}</button>
  }
  return render(
    <MemoryRouter initialEntries={['/login']}>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/dashboard" element={<ProtectedRoute><Probe /></ProtectedRoute>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>
  )
}

async function loginAndClickProbe() {
  await submitLogin()
  fireEvent.click(await screen.findByRole('button', { name: 'logado' }))
}

// Sem cookie de sessão: o refresh do carregamento responde 401 e o login abre.
function stubLogin() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) =>
      String(input).endsWith('/auth/refresh')
        ? new Response('{}', { status: 401 })
        : new Response(JSON.stringify({ access_token: 'a1', refresh_token: 'r1' }), { status: 200 }),
    ),
  )
}

async function submitLogin() {
  await screen.findByLabelText('Usuário')
  fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'demo' } })
  fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'demo-pass' } })
  fireEvent.click(screen.getByRole('button', { name: /entrar/i }))
}

function renderLoginPage() {
  return render(
    <MemoryRouter>
      <AuthProvider>
        <LoginPage />
      </AuthProvider>
    </MemoryRouter>
  )
}

describe('LoginPage — acessibilidade e tokens de design', () => {
  it('mostra a proposta no primeiro acesso, sem números inventados de "prévia"', () => {
    renderLoginPage()

    expect(screen.getByRole('heading', { level: 1, name: 'Entrar no MPlacas' })).toBeInTheDocument()
    expect(screen.getByText('Veja quanto sua usina gera e quanto você economiza.')).toBeInTheDocument()
    expect(screen.queryByText('Prévia do cockpit')).not.toBeInTheDocument()
    expect(screen.queryByText('92%')).not.toBeInTheDocument()
    expect(screen.getByLabelText('Senha')).not.toHaveAttribute('placeholder')
    expect(screen.getByText('Conexão protegida. O acesso é conferido a cada consulta aos seus dados.')).toBeInTheDocument()
  })

  it('sem decoração (ADR-077, decisão 6) e sem jargão de operador no texto', () => {
    const { container } = renderLoginPage()

    expect(container.querySelector('[class*="blur-"]')).toBeNull()
    for (const jargon of [/leitura executiva/i, /cockpit/i, /credenciais operacionais/i, /painel operacional/i]) {
      expect(screen.queryByText(jargon)).not.toBeInTheDocument()
    }
  })

  it('o botão "Entrar" usa os tokens de cor do projeto, não classes bg-blue-*/focus:ring-blue-*', () => {
    renderLoginPage()

    const submitButton = screen.getByRole('button', { name: /entrar/i })
    expect(submitButton.className).not.toMatch(/bg-blue-|ring-blue-/)
    expect(submitButton.className).toMatch(/var\(--color-brand-primary\)/)
    expect(submitButton.className).toMatch(/focus-visible:ring/)
  })

  it('os campos de usuário e senha usam o token de foco do projeto', () => {
    renderLoginPage()

    const username = screen.getByLabelText('Usuário')
    const password = screen.getByLabelText('Senha')

    expect(username.className).not.toMatch(/focus:border-blue-|focus:ring-blue-/)
    expect(password.className).not.toMatch(/focus:border-blue-|focus:ring-blue-/)
    expect(username.className).toMatch(/var\(--color-brand-primary\)/)
  })
})

describe('LoginPage — toggle de senha', () => {
  it('alterna o type do input e o aria-pressed do botão ao clicar', () => {
    renderLoginPage()

    const password = screen.getByLabelText('Senha') as HTMLInputElement
    const toggle = screen.getByRole('button', { name: /mostrar/i })

    expect(password.type).toBe('password')
    expect(toggle).toHaveAttribute('aria-pressed', 'false')

    fireEvent.click(toggle)

    expect(password.type).toBe('text')
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByRole('button', { name: /ocultar/i })).toBe(toggle)
  })
})

describe('LoginPage — redirecionamento declarativo quando já autenticado', () => {
  it('renderiza a rota de dashboard via <Navigate>, sem navigate() imperativo durante o render', () => {
    // `TokenStore.get()` decide `isAuthenticated` inicial no `AuthProvider` —
    // simulamos autenticação prévia gravando um token antes de montar.
    TokenStore.set('fake-token')

    render(
      <MemoryRouter initialEntries={['/login']}>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/dashboard" element={<div>Dashboard</div>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    )

    expect(screen.getByText('Dashboard')).toBeInTheDocument()

    TokenStore.clear()
  })
})

describe('LoginPage — anúncio acessível de carregamento (T10)', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('anuncia "Entrando" por uma live region "polite" separada do botão, e volta a ficar em silêncio ao terminar', async () => {
    let resolveFetch: ((value: Response) => void) | null = null
    vi.stubGlobal(
      'fetch',
      vi.fn((input: RequestInfo | URL) =>
        String(input).endsWith('/auth/login')
          ? new Promise<Response>((resolve) => { resolveFetch = resolve })
          : Promise.resolve(new Response('{}', { status: 401 })))
    )

    const { container } = renderLoginPage()

    const liveRegion = container.querySelector('[aria-live="polite"]') as HTMLElement
    expect(liveRegion).toBeInTheDocument()
    expect(liveRegion).toHaveTextContent('')

    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'operador' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'segredo123' } })

    const button = screen.getByRole('button', { name: /entrar/i })
    expect(button).toHaveAttribute('aria-busy', 'false')
    fireEvent.click(button)

    await waitFor(() => expect(liveRegion).toHaveTextContent('Entrando, aguarde.'))
    expect(screen.getByRole('button', { name: /entrando/i })).toHaveAttribute('aria-busy', 'true')

    // Caminho de erro (credenciais recusadas) mantém a página montada — evita
    // acoplar este teste ao redirecionamento de login bem-sucedido, que é
    // comportamento de outro conjunto de testes.
    // O login só sai depois da checagem de sessão do carregamento (ADR-102,
    // `openSession`); espera o pedido existir antes de respondê-lo.
    await waitFor(() => expect(resolveFetch).not.toBeNull())
    resolveFetch!(new Response(JSON.stringify({ detail: 'unauthorized' }), { status: 401 }))

    await waitFor(() => expect(liveRegion).toHaveTextContent(''))
    expect(screen.getByRole('button', { name: /entrar/i })).toHaveAttribute('aria-busy', 'false')
  })
})

describe('LoginPage — erro do formulário associado ao campo', () => {
  it('define aria-describedby nos campos apontando para o id da região de alerta', () => {
    renderLoginPage()

    const submitButton = screen.getByRole('button', { name: /entrar/i })
    fireEvent.click(submitButton)

    const alert = screen.getByRole('alert')
    const username = screen.getByLabelText('Usuário')
    const password = screen.getByLabelText('Senha')

    expect(username).toHaveAttribute('aria-describedby', alert.id)
    expect(password).toHaveAttribute('aria-describedby', alert.id)
  })

  // Auditoria v6, A-12. Esta asserção afirmava o oposto — que os campos
  // recebiam `aria-invalid="true"`. A premissa estava errada: todo erro desta
  // tela vem de `login()` (credencial recusada, excesso de tentativas, serviço
  // indisponível) e nenhum deles é de campo. Marcar ambos como inválidos
  // anunciava ao leitor de tela que os dois estavam malformados, mandando o
  // usuário procurar defeito onde não havia — inclusive quando o que falhou
  // foi o serviço, e não o que ele digitou.
  it('não marca campo como inválido quando o erro é global, não de campo', () => {
    renderLoginPage()

    fireEvent.click(screen.getByRole('button', { name: /entrar/i }))

    expect(screen.getByRole('alert')).toBeInTheDocument()
    expect(screen.getByLabelText('Usuário')).not.toHaveAttribute('aria-invalid')
    expect(screen.getByLabelText('Senha')).not.toHaveAttribute('aria-invalid')
  })
})

describe('LoginPage — aviso de sessão encerrada', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    TokenStore.clear()
  })

  it('visitante novo que abriu um link protegido vê só o login, sem "sessão encerrada"', async () => {
    stubLogin()
    renderProtected('/dashboard/dinheiro')

    expect(await screen.findByRole('heading', { level: 1, name: 'Entrar no MPlacas' })).toBeInTheDocument()
    expect(screen.queryByText(SESSION_ENDED_TEXT)).not.toBeInTheDocument()
  })

  it('não exibe o aviso quando não há state', () => {
    renderLoginPage()

    expect(screen.queryByText(SESSION_ENDED_TEXT)).not.toBeInTheDocument()
  })

  it('exibe o aviso quando a sessão desta aba expirou (refresh recusado com 401)', async () => {
    stubExpiringApi()
    renderSessionProbe(() => void apiFetch('/plants'))

    await loginAndClickProbe()

    expect(await screen.findByText(SESSION_ENDED_TEXT)).toBeInTheDocument()
  })

  it('vários 401 simultâneos (refresh recusado) ainda deixam o aviso', async () => {
    stubExpiringApi()
    renderSessionProbe(() => void Promise.all([apiFetch('/a'), apiFetch('/b'), apiFetch('/c')]))

    await loginAndClickProbe()

    expect(await screen.findByText(SESSION_ENDED_TEXT)).toBeInTheDocument()
  })

  it('logout voluntário e depois rota protegida: sem aviso', async () => {
    stubExpiringApi()
    let doLogout: () => void = () => {}
    function Out() {
      const { logout } = useAuth()
      doLogout = logout
      return <p>dentro</p>
    }
    render(
      <MemoryRouter initialEntries={['/login']}>
        <AuthProvider>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/dashboard" element={<ProtectedRoute><Out /></ProtectedRoute>} />
          </Routes>
        </AuthProvider>
      </MemoryRouter>
    )
    await submitLogin()
    await screen.findByText('dentro')
    act(() => doLogout())

    expect(await screen.findByRole('heading', { level: 1, name: 'Entrar no MPlacas' })).toBeInTheDocument()
    expect(screen.queryByText(SESSION_ENDED_TEXT)).not.toBeInTheDocument()
  })

  it('o aviso some depois de um novo login bem-sucedido', async () => {
    stubExpiringApi()
    renderSessionProbe(() => void apiFetch('/a'))
    await loginAndClickProbe()
    await screen.findByText(SESSION_ENDED_TEXT)

    await submitLogin()

    expect(await screen.findByRole('button', { name: 'logado' })).toBeInTheDocument()
    expect(screen.queryByText(SESSION_ENDED_TEXT)).not.toBeInTheDocument()
  })
})

describe('LoginPage — servidor hibernando (plano grátis, ADR-076)', () => {
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('acorda a API (/health) assim que a tela abre', async () => {
    const fetchMock = vi.fn(async () => new Response('{}', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)

    renderLoginPage()

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
      'https://api.example.test/health',
      expect.objectContaining({
        method: 'GET',
        credentials: 'omit',
        signal: expect.any(AbortSignal),
      }),
    ))
  })

  it('explica a espera quando a entrada demora, e some ao terminar', async () => {
    vi.useFakeTimers()
    let resolveLogin: (response: Response) => void = () => undefined
    vi.stubGlobal('fetch', vi.fn((url: string) =>
      url.endsWith('/health') || url.endsWith('/auth/refresh')
        ? Promise.resolve(new Response('{}', { status: url.endsWith('/health') ? 200 : 401 }))
        : new Promise<Response>((resolve) => {
            resolveLogin = resolve
          }),
    ))

    renderLoginPage()
    fireEvent.change(screen.getByLabelText('Usuário'), { target: { value: 'alguem' } })
    fireEvent.change(screen.getByLabelText('Senha'), { target: { value: 'senha' } })
    fireEvent.click(screen.getByRole('button', { name: /entrar/i }))

    expect(screen.queryByText(/está iniciando/)).not.toBeInTheDocument()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6_000)
    })
    expect(screen.getByText(/está iniciando/)).toBeInTheDocument()

    await act(async () => {
      resolveLogin(new Response(null, { status: 401 }))
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(screen.queryByText(/está iniciando/)).not.toBeInTheDocument()
  })
})

describe('LoginPage — volta para a página aberta', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    TokenStore.clear()
  })

  it('link profundo -> login -> cai no link profundo, com search e hash', async () => {
    stubLogin()
    renderProtected('/dashboard/dinheiro?ciclo=2026-10#detalhe')

    await submitLogin()

    expect(await screen.findByTestId('where')).toHaveTextContent('/dashboard/dinheiro?ciclo=2026-10#detalhe')
  })

  it.each([
    ['//evil.com'],
    ['/\\evil'],
    ['https://evil.com/dashboard'],
    ['/login'],
    ['/dashboardx'],
    ['/dashboard/..\\evil'],
    ['/dashboard/../login'],
    ['/dashboard/./x'],
  ])('from malicioso %s -> /dashboard', async (pathname) => {
    stubLogin()
    renderProtected({ pathname: '/login', state: { from: { pathname, search: '', hash: '' } } })

    await submitLogin()

    expect(await screen.findByTestId('where')).toHaveTextContent(/^\/dashboard$/)
  })
})

// Revisão do 8eb5128: o cookie é um só para todas as abas. Outra aba entrou
// como outra pessoa (ou saiu): esta larga o token, vai ao login sem o aviso de
// "sessão encerrada" e, ao entrar de novo, volta à página onde estava.
describe('LoginPage — sessão trocada em outra aba', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    TokenStore.clear()
  })

  it('aviso de outra aba: limpa a sessão local e vai ao login guardando a rota', async () => {
    stubLogin()
    TokenStore.set('token-de-A')
    renderProtected('/dashboard/dinheiro?ciclo=2026-10')
    expect(await screen.findByTestId('where')).toHaveTextContent('/dashboard/dinheiro?ciclo=2026-10')

    const otherTab = new BroadcastChannel('mplacas-session')
    otherTab.postMessage({ type: 'changed' })

    expect(await screen.findByRole('heading', { level: 1, name: 'Entrar no MPlacas' })).toBeInTheDocument()
    expect(TokenStore.get()).toBeNull()
    expect(screen.queryByText(SESSION_ENDED_TEXT)).not.toBeInTheDocument()
    otherTab.close()

    await submitLogin()
    expect(await screen.findByTestId('where')).toHaveTextContent('/dashboard/dinheiro?ciclo=2026-10')
  })
})
