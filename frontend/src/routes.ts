// Constantes de path dos módulos do painel (ADR-072, Decisão 1; reorganização
// em 4 perguntas, ADR-083). Único lugar que conhece os literais das URLs de
// módulo — `DashboardNav`, `DashboardIndexRedirect` e a árvore de rotas em
// `App.tsx` importam daqui, para nunca divergir do path realmente registrado.

export const DASHBOARD_ROOT_PATH = '/dashboard'

// Segmentos relativos, usados nas rotas filhas aninhadas sob `/dashboard`
// (`<Route path="inicio" .../>` em `App.tsx`) — o `react-router` resolve
// esses paths relativos ao path da rota de layout pai.
//
// Quatro abas, cada uma responde uma pergunta do dono da usina (ADR-083):
// Início ("está tudo bem?"), Energia ("quanto gerou e para onde foi?"),
// Dinheiro ("quanto ganhei?") e Minha usina ("meus dados"). Os detalhes
// técnicos (PR, perdas, inversores) moram dentro de Energia.
const HOME_SEGMENT = 'inicio'
const ENERGY_SEGMENT = 'energia'
const TECHNICAL_SEGMENT = 'energia/tecnico'
const MONEY_SEGMENT = 'dinheiro'
// "Como calculamos" (ADR-086): memória de cálculo, dentro de Dinheiro.
const METHODOLOGY_SEGMENT = 'dinheiro/como-calculamos'
// "Minha usina": onde o cliente informa os dados da própria usina.
const SETUP_SEGMENT = 'minha-usina'
// Abas de "Minha usina" (padrão de painel 2026-12, regra 5): em vez de sete
// formulários empilhados numa rolagem só, cada grupo tem o seu endereço.
const SETUP_INSTALLATION_SEGMENT = 'minha-usina/instalacao'
const SETUP_CONNECTION_SEGMENT = 'minha-usina/conexao'
const SETUP_INVESTMENT_SEGMENT = 'minha-usina/investimento'
// "Clientes" (ADR-093): só o dono da plataforma vê — convida e acompanha clientes.
const CLIENTS_SEGMENT = 'clientes'

export const DASHBOARD_MODULE_SEGMENTS = {
  overview: HOME_SEGMENT,
  production: ENERGY_SEGMENT,
  technical: TECHNICAL_SEGMENT,
  financial: MONEY_SEGMENT,
  methodology: METHODOLOGY_SEGMENT,
  setup: SETUP_SEGMENT,
  setupInstallation: SETUP_INSTALLATION_SEGMENT,
  setupConnection: SETUP_CONNECTION_SEGMENT,
  setupInvestment: SETUP_INVESTMENT_SEGMENT,
  clients: CLIENTS_SEGMENT,
} as const

export const DASHBOARD_OVERVIEW_PATH = `${DASHBOARD_ROOT_PATH}/${HOME_SEGMENT}` as const
export const DASHBOARD_PRODUCTION_PATH = `${DASHBOARD_ROOT_PATH}/${ENERGY_SEGMENT}` as const
export const DASHBOARD_TECHNICAL_PATH = `${DASHBOARD_ROOT_PATH}/${TECHNICAL_SEGMENT}` as const
// Abas da área Energia (padrão de painel 2026-12, regra 5): visão geral e
// detalhes técnicos lado a lado no topo, em vez de um cartão "abrir" no fim.
export const ENERGY_SECTION_TABS = {
  label: 'Seções de Energia',
  items: [
    { to: DASHBOARD_PRODUCTION_PATH, label: 'Visão geral' },
    { to: DASHBOARD_TECHNICAL_PATH, label: 'Detalhes técnicos' },
  ],
} as const

export const DASHBOARD_FINANCIAL_PATH = `${DASHBOARD_ROOT_PATH}/${MONEY_SEGMENT}` as const
export const DASHBOARD_METHODOLOGY_PATH = `${DASHBOARD_ROOT_PATH}/${METHODOLOGY_SEGMENT}` as const
// Abas da área Dinheiro (mesma regra 5): o resumo e "Como calculamos" lado a
// lado no topo, em vez de um cartão "abrir" no fim da aba.
export const MONEY_SECTION_TABS = {
  label: 'Seções de Dinheiro',
  items: [
    { to: DASHBOARD_FINANCIAL_PATH, label: 'Visão geral' },
    { to: DASHBOARD_METHODOLOGY_PATH, label: 'Como calculamos' },
  ],
} as const

export const DASHBOARD_SETUP_PATH = `${DASHBOARD_ROOT_PATH}/${SETUP_SEGMENT}` as const
export const DASHBOARD_SETUP_INSTALLATION_PATH = `${DASHBOARD_ROOT_PATH}/${SETUP_INSTALLATION_SEGMENT}` as const
export const DASHBOARD_SETUP_CONNECTION_PATH = `${DASHBOARD_ROOT_PATH}/${SETUP_CONNECTION_SEGMENT}` as const
export const DASHBOARD_SETUP_INVESTMENT_PATH = `${DASHBOARD_ROOT_PATH}/${SETUP_INVESTMENT_SEGMENT}` as const
// Abas da área Minha usina (mesma regra 5): o resumo do cadastro e os três
// grupos de formulário lado a lado no topo.
export const SETUP_SECTION_TABS = {
  label: 'Seções de Minha usina',
  items: [
    { to: DASHBOARD_SETUP_PATH, label: 'Resumo' },
    { to: DASHBOARD_SETUP_INSTALLATION_PATH, label: 'Instalação' },
    { to: DASHBOARD_SETUP_CONNECTION_PATH, label: 'Conexão e local' },
    { to: DASHBOARD_SETUP_INVESTMENT_PATH, label: 'Investimento' },
  ],
} as const
export const DASHBOARD_CLIENTS_PATH = `${DASHBOARD_ROOT_PATH}/${CLIENTS_SEGMENT}` as const

// Tela pública do convite (ADR-093): o token vem no fragmento `#token=`.
export const INVITATION_PATH = '/convite'

// URLs da organização anterior (5 abas). Continuam funcionando — favorito,
// link no e-mail do relatório mensal, aba aberta — e redirecionam para a aba
// nova equivalente, preservando `?plant=` (ver `LegacyModuleRedirect`).
export const LEGACY_MODULE_REDIRECTS: ReadonlyArray<{ segment: string; to: string }> = [
  { segment: 'visao-geral', to: DASHBOARD_OVERVIEW_PATH },
  { segment: 'producao', to: DASHBOARD_PRODUCTION_PATH },
  { segment: 'financeiro', to: DASHBOARD_FINANCIAL_PATH },
  { segment: 'tecnico', to: DASHBOARD_TECHNICAL_PATH },
]

// Rota de aterrissagem: para onde `DashboardIndexRedirect` (índice de
// `/dashboard` e catch-all `/dashboard/*`) redireciona por padrão.
export const DASHBOARD_DEFAULT_PATH = DASHBOARD_OVERVIEW_PATH
