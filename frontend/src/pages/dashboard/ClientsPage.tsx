import { FormEvent, useCallback, useEffect, useId, useRef, useState, type CSSProperties } from 'react'
import { Card } from '../../components/Card'
import { KpiStrip } from '../../components/KpiStrip'
import type { KpiTileProps } from '../../components/KpiTile'
import { INPUT_CLASS, PRIMARY_BUTTON, SECONDARY_BUTTON } from '../../components/BrandLoginForm'
import { LoadingAnnouncement } from '../../components/LoadingAnnouncement'
import { PageHeader } from '../../components/PageHeader'
import { RetryableError } from '../../components/RetryableError'
import { SectionTitle } from '../../components/SectionTitle'
import { ClientDetailPanel, StageBadge } from '../../components/ClientDetailPanel'
import { useMe } from '../../contexts/MeContext'
import { useModuleTitle } from '../../hooks/useModuleTitle'
import { createClient, fetchClients, reinviteClient } from '../../lib/api'
import { buildInvitationLink } from '../../lib/dashboard/onboarding-contracts'
import {
  clientErrorMessage,
  parseClientInvitation,
  parseClients,
  STAGE_COPY,
  type ClientInvitation,
  type ClientStage,
  type ClientSummary,
} from '../../lib/dashboard/clients-contracts'

// "Clientes" do dono da plataforma (ADR-093). Convidar = criar o cliente e
// gerar um link de uso único (`/convite#token=...`), que o dono copia e manda
// só ao cliente. O link aparece uma vez, fica só na memória desta tela e não
// pode ser recuperado depois — para reenviar, gera-se outro (o anterior deixa
// de valer).

function formatDate(iso: string | null): string {
  if (!iso) return '—'
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function InvitationLink({
  name,
  invitation,
  purpose,
  onClose,
}: {
  name: string
  invitation: ClientInvitation
  purpose: 'INVITE' | 'RESET'
  onClose: () => void
}) {
  const link = buildInvitationLink(window.location.origin, invitation.token)
  const [copied, setCopied] = useState<'ok' | 'fail' | null>(null)
  const headingRef = useRef<HTMLHeadingElement>(null)
  const linkId = useId()

  useEffect(() => {
    headingRef.current?.focus()
  }, [])

  async function copy() {
    try {
      await navigator.clipboard.writeText(link)
      setCopied('ok')
    } catch {
      setCopied('fail')
    }
  }

  return (
    <Card className="border-[var(--color-brand-primary)] sm:p-6">
      <div className="space-y-4">
        <h2 ref={headingRef} tabIndex={-1} className="text-base font-semibold text-[var(--color-text-primary)] focus:outline-none">
          {purpose === 'RESET' ? `Link para ${name} redefinir o acesso` : `Link do convite de ${name}`}
        </h2>
        <p className="text-sm leading-6 text-[var(--color-text-secondary)]">
          Mande este link <strong>só para {invitation.username}</strong> (WhatsApp ou e-mail). Quem abrir primeiro{' '}
          {purpose === 'RESET' ? 'cria a senha nova (a antiga deixa de valer)' : 'cria a senha'}. Ele vale até{' '}
          {formatDate(invitation.expiresAt)} e não aparece de novo depois que você fechar este aviso.
        </p>
        <label htmlFor={linkId} className="sr-only">
          Link do convite
        </label>
        <input
          id={linkId}
          readOnly
          value={link}
          onFocus={(event) => event.currentTarget.select()}
          className={`${INPUT_CLASS} font-mono text-xs`}
        />
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={PRIMARY_BUTTON} onClick={copy}>
            Copiar link
          </button>
          <button type="button" className={SECONDARY_BUTTON} onClick={onClose}>
            Já enviei, fechar
          </button>
          <span role="status" className="text-sm text-[var(--color-text-secondary)]">
            {copied === 'ok' ? 'Link copiado.' : copied === 'fail' ? 'Não deu para copiar: selecione o link e copie.' : ''}
          </span>
        </div>
      </div>
    </Card>
  )
}

function NewClientForm({ onCreated }: { onCreated: (name: string, invitation: ClientInvitation) => void }) {
  const nameId = useId()
  const emailId = useId()
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError(null)
    if (!name.trim()) {
      setError('Informe o nome do cliente.')
      return
    }
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) {
      setError('Informe um e-mail válido para o cliente.')
      return
    }
    setSaving(true)
    try {
      const response = await createClient({ name: name.trim(), admin_username: email.trim() })
      if (!response.ok) {
        setError(await clientErrorMessage(response))
        return
      }
      const invitation = parseClientInvitation(await response.json())
      const created = name.trim()
      setName('')
      setEmail('')
      onCreated(created, invitation)
    } catch {
      setError('Não foi possível concluir agora. Tente novamente.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-4" aria-label="Convidar cliente">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div>
          <label htmlFor={nameId} className="mb-1 block text-[13px] font-semibold text-[var(--color-text-primary)]">
            Nome do cliente
          </label>
          <input
            id={nameId}
            value={name}
            onChange={(e) => setName(e.target.value)}
            disabled={saving}
            placeholder="Ex.: Rogério Silva"
            maxLength={120}
            className={INPUT_CLASS}
          />
        </div>
        <div>
          <label htmlFor={emailId} className="mb-1 block text-[13px] font-semibold text-[var(--color-text-primary)]">
            E-mail do cliente (vira o usuário dele)
          </label>
          <input
            id={emailId}
            type="email"
            autoCapitalize="none"
            spellCheck={false}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            disabled={saving}
            maxLength={80}
            className={INPUT_CLASS}
          />
        </div>
      </div>
      {error && (
        <div role="alert" className="rounded-lg border border-[var(--color-danger)]/30 bg-[var(--color-danger-light)] px-3 py-2 text-sm text-[var(--color-danger-text)]">
          {error}
        </div>
      )}
      <button type="submit" className={PRIMARY_BUTTON} disabled={saving} aria-busy={saving}>
        {saving ? 'Gerando convite...' : 'Gerar convite'}
      </button>
      <LoadingAnnouncement active={saving} message="Gerando o convite, aguarde." />
    </form>
  )
}

// --- Padrão de painel (2026-12): faixa do funil, trilha e lista mestre ------

// Em que passo do funil cada etapa está (0 a 4). Convite vencido continua no
// passo 1 e falha na leitura no passo 3, mas pintados de alerta; desativado
// apaga a trilha.
const FUNNEL_STEP: Record<ClientStage, number> = {
  CONVIDADO: 1,
  CONVITE_VENCIDO: 1,
  ENTROU: 2,
  USINA_CONECTADA: 3,
  RECEBENDO_DADOS: 4,
  COM_FALHA: 3,
  DESATIVADO: 0,
}

const IN_PROGRESS: readonly ClientStage[] = ['CONVIDADO', 'ENTROU', 'USINA_CONECTADA']
const NEEDS_ATTENTION: readonly ClientStage[] = ['CONVITE_VENCIDO', 'COM_FALHA']

// Trilha do funil (Convidado → Entrou → Usina conectada → Recebendo dados):
// quatro segmentos, os já vencidos em degradê do verde de texto para o azul
// da marca — o mesmo degradê da barra de Minha usina, que passa 3:1 sobre o
// trilho (WCAG 1.4.11). É só reforço visual: a etapa está escrita no selo ao
// lado, por isso a trilha fica fora do leitor de tela.
function FunnelTrack({ stage }: { stage: ClientStage }) {
  const step = FUNNEL_STEP[stage]
  const warn = NEEDS_ATTENTION.includes(stage)
  return (
    <div aria-hidden="true" data-testid="funnel-track" data-step={step} className="mt-2 grid grid-cols-4 gap-1">
      {[0, 1, 2, 3].map((index) => {
        const filled = index < step
        const style: CSSProperties | undefined =
          filled && !warn
            ? {
                backgroundImage: 'linear-gradient(90deg, var(--color-success-text), var(--color-brand-primary))',
                backgroundSize: '400% 100%',
                backgroundPosition: `${(index / 3) * 100}% 0`,
              }
            : undefined
        return (
          <span
            key={index}
            style={style}
            className={`h-1.5 rounded-full ${filled && warn ? 'bg-[var(--color-warning-text)]' : 'bg-[var(--color-chart-track)]'}`}
          />
        )
      })}
    </div>
  )
}

// Filtro da lista por etapa (chips, como nos painéis de referência): os grupos
// são os mesmos dos cartões de número lá em cima.
type StageFilter = 'all' | 'attention' | 'progress' | 'ok' | 'off'

const STAGE_FILTERS: ReadonlyArray<{ id: StageFilter; label: string; stages: readonly ClientStage[] | null }> = [
  { id: 'all', label: 'Todos', stages: null },
  { id: 'attention', label: 'Precisam de atenção', stages: NEEDS_ATTENTION },
  { id: 'progress', label: 'Em andamento', stages: IN_PROGRESS },
  { id: 'ok', label: 'Recebendo dados', stages: ['RECEBENDO_DADOS'] },
  { id: 'off', label: 'Desativados', stages: ['DESATIVADO'] },
]

function FilterChips({ value, onChange }: { value: StageFilter; onChange: (value: StageFilter) => void }) {
  return (
    <div role="group" aria-label="Filtrar clientes por etapa" className="mb-4 flex flex-wrap gap-2">
      {STAGE_FILTERS.map((filter) => {
        const active = filter.id === value
        return (
          <button
            key={filter.id}
            type="button"
            aria-pressed={active}
            onClick={() => onChange(filter.id)}
            className={`inline-flex min-h-[44px] items-center rounded-full border px-3.5 text-[13px] font-semibold transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)] focus-visible:ring-offset-2 ${
              active
                ? 'border-[var(--color-brand-primary)] bg-[var(--color-brand-primary-light)] text-[var(--color-brand-primary)]'
                : 'border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-text-secondary)] hover:text-[var(--color-text-primary)]'
            }`}
          >
            {filter.label}
          </button>
        )
      })}
    </div>
  )
}

function ClientsKpis({ clients, error }: { clients: ClientSummary[] | null; error: string | null }) {
  const labels = ['Clientes', 'Recebendo dados', 'Em andamento', 'Precisam de atenção'] as const
  let tiles: KpiTileProps[]
  if (!clients) {
    tiles = labels.map((label) =>
      error ? { label, state: 'unavailable', unavailableText: 'Não deu para buscar agora' } : { label, state: 'loading' },
    )
  } else {
    const count = (stages: readonly ClientStage[]) => clients.filter((client) => stages.includes(client.stage)).length
    const inactive = count(['DESATIVADO'])
    const attention = count(NEEDS_ATTENTION)
    tiles = [
      {
        label: 'Clientes',
        state: 'ready',
        value: String(clients.length),
        unit: clients.length === 1 ? 'cliente' : 'clientes',
        valueTone: 'brand',
        foot: inactive > 0 ? `${inactive} desativado${inactive === 1 ? '' : 's'}` : 'Todos ativos',
      },
      {
        label: 'Recebendo dados',
        state: 'ready',
        value: String(count(['RECEBENDO_DADOS'])),
        valueTone: 'success',
        chip: { text: 'Usina no ar', tone: 'success' },
        foot: 'A usina já manda leituras',
      },
      {
        label: 'Em andamento',
        state: 'ready',
        value: String(count(IN_PROGRESS)),
        chip: { text: 'No caminho', tone: 'brand' },
        foot: 'Convidados ou conectando a usina',
      },
      {
        label: 'Precisam de atenção',
        state: 'ready',
        value: String(attention),
        chip: attention > 0 ? { text: 'Confira', tone: 'warning' } : { text: 'Tudo certo', tone: 'success' },
        foot: 'Convite vencido ou falha na leitura',
      },
    ]
  }
  return <KpiStrip id="clients-kpis-heading" heading="Resumo dos clientes" tiles={tiles} />
}

export function ClientsPage() {
  const headingRef = useModuleTitle('Clientes')
  const { me, loading: meLoading } = useMe()
  const [clients, setClients] = useState<ClientSummary[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [shown, setShown] = useState<{
    name: string
    invitation: ClientInvitation
    purpose: 'INVITE' | 'RESET'
  } | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [reinviting, setReinviting] = useState<string | null>(null)
  const [rowError, setRowError] = useState<string | null>(null)
  const [filter, setFilter] = useState<StageFilter>('all')
  // Ao fechar o aviso do link, o foco volta para o formulário (WCAG 2.4.3).
  const formAreaRef = useRef<HTMLDivElement>(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const response = await fetchClients()
      if (!response.ok) {
        setError(await clientErrorMessage(response))
        return
      }
      setClients(parseClients(await response.json()))
    } catch {
      setError('Erro ao buscar os clientes.')
    }
  }, [])

  useEffect(() => {
    if (me?.isPlatformOperator) void load()
  }, [me, load])

  async function handleReinvite(client: ClientSummary) {
    setRowError(null)
    setReinviting(client.organizationId)
    try {
      const response = await reinviteClient(client.organizationId)
      if (!response.ok) {
        setRowError(await clientErrorMessage(response))
        return
      }
      setShown({ name: client.name, invitation: parseClientInvitation(await response.json()), purpose: 'INVITE' })
      void load()
    } catch {
      setRowError('Não foi possível gerar o novo convite agora.')
    } finally {
      setReinviting(null)
    }
  }

  if (meLoading) {
    return (
      <>
        <PageHeader eyebrow="Plataforma" title="Clientes" description="Carregando..." headingRef={headingRef} />
        <p role="status" className="text-sm text-[var(--color-text-secondary)]">
          Carregando...
        </p>
      </>
    )
  }

  if (!me?.isPlatformOperator) {
    return (
      <>
        <PageHeader eyebrow="Plataforma" title="Clientes" description="Área do dono da plataforma." headingRef={headingRef} />
        <Card>
          <p className="text-sm text-[var(--color-text-secondary)]">Esta área é só para o dono da plataforma.</p>
        </Card>
      </>
    )
  }

  const attention = clients?.filter((client) => NEEDS_ATTENTION.includes(client.stage)) ?? []
  const filterStages = STAGE_FILTERS.find((item) => item.id === filter)?.stages ?? null
  const visible = clients?.filter((client) => !filterStages || filterStages.includes(client.stage)) ?? []

  return (
    <>
      <PageHeader
        eyebrow="Plataforma"
        title="Clientes"
        description="Veja em que passo cada cliente está, abra a ficha ao lado e convide novos donos de usina."
        headingRef={headingRef}
      />
      <div className="space-y-6">
        {shown && (
          <InvitationLink
            name={shown.name}
            invitation={shown.invitation}
            purpose={shown.purpose}
            onClose={() => {
              setShown(null)
              if (!selected) requestAnimationFrame(() => formAreaRef.current?.focus())
            }}
          />
        )}

        {/* Faixa de status (regra 2): só aparece quando há o que conferir, e
            diz quem — o número está no cartão "Precisam de atenção". */}
        {attention.length > 0 && (
          <p
            data-testid="clients-attention"
            className="rounded-[var(--radius-card)] border border-[var(--color-warning)]/40 bg-[var(--color-warning-light)] px-4 py-3 text-sm text-[var(--color-warning-text)]"
          >
            <strong>Confira:</strong>{' '}
            {attention.map((client) => `${client.name} (${STAGE_COPY[client.stage].label.toLowerCase()})`).join(', ')}.
          </p>
        )}

        <ClientsKpis clients={clients} error={error} />

        {/* Mestre-detalhe (regra 4): a lista fica sempre à vista no
            computador; ao lado, a ficha do cliente escolhido ou o convite. No
            celular, a ficha ocupa a tela e tem o botão de voltar. */}
        <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-12 lg:gap-6">
          <section aria-labelledby="clients-heading" className={`lg:col-span-5 ${selected ? 'hidden lg:block' : ''}`}>
            <SectionTitle as="h2" id="clients-heading">
              Seus clientes
            </SectionTitle>
            <Card className="sm:p-6">
              {error && <RetryableError message={error} onRetry={() => void load()} />}
              {rowError && (
                <div role="alert" className="mb-3 rounded-lg border border-[var(--color-danger)]/30 bg-[var(--color-danger-light)] px-3 py-2 text-sm text-[var(--color-danger-text)]">
                  {rowError}
                </div>
              )}
              {!clients && !error && (
                <p role="status" className="text-sm text-[var(--color-text-secondary)]">
                  Buscando clientes...
                </p>
              )}
              {clients && clients.length === 0 && (
                <p className="text-sm text-[var(--color-text-secondary)]">
                  Nenhum cliente ainda. Convide o primeiro no cartão Convidar cliente.
                </p>
              )}
              {clients && clients.length > 0 && <FilterChips value={filter} onChange={setFilter} />}
              {clients && clients.length > 0 && visible.length === 0 && (
                <p className="text-sm text-[var(--color-text-secondary)]">Nenhum cliente nesta etapa agora.</p>
              )}
              {visible.length > 0 && (
                <ul className="-mx-2 space-y-1" aria-label="Clientes">
                  {visible.map((client) => {
                    const canReinvite = client.active && client.users === 0
                    const isOpen = selected === client.organizationId
                    return (
                      <li
                        key={client.organizationId}
                        data-selected={isOpen || undefined}
                        className={`rounded-lg px-2 py-3 ${isOpen ? 'ring-2 ring-inset ring-[var(--color-brand-primary)]' : ''}`}
                      >
                        <div className="flex flex-wrap items-start justify-between gap-2">
                          <div className="min-w-0">
                            <p className="text-sm font-semibold text-[var(--color-text-primary)]">{client.name}</p>
                            <p className="break-words text-[13px] text-[var(--color-text-secondary)]">
                              {client.adminUsername ?? 'sem e-mail'}
                              {client.lastSuccessAt ? ` · última leitura ${formatDate(client.lastSuccessAt)}` : ''}
                            </p>
                          </div>
                          <StageBadge stage={client.stage} />
                        </div>
                        <FunnelTrack stage={client.stage} />
                        <div className="mt-2 flex flex-wrap gap-2">
                          {canReinvite && (
                            <button
                              type="button"
                              className={SECONDARY_BUTTON}
                              onClick={() => handleReinvite(client)}
                              disabled={reinviting !== null}
                              aria-busy={reinviting === client.organizationId}
                              aria-label={`Gerar novo convite para ${client.name}`}
                            >
                              {reinviting === client.organizationId ? 'Gerando...' : 'Novo convite'}
                            </button>
                          )}
                          <button
                            type="button"
                            className={SECONDARY_BUTTON}
                            aria-current={isOpen || undefined}
                            onClick={() => {
                              setShown(null)
                              setSelected(client.organizationId)
                            }}
                            aria-label={`Abrir ficha de ${client.name}`}
                          >
                            Abrir ficha
                          </button>
                        </div>
                      </li>
                    )
                  })}
                </ul>
              )}
            </Card>
          </section>

          <div className="min-w-0 lg:col-span-7">
            {selected ? (
              <ClientDetailPanel
                key={selected}
                organizationId={selected}
                onBack={() => {
                  setSelected(null)
                  setShown(null)
                  // O botão de fechar some com a ficha: o foco vai para o
                  // convite, que toma o lugar dela (WCAG 2.4.3).
                  requestAnimationFrame(() => formAreaRef.current?.focus())
                }}
                onLink={(name, invitation, purpose) => setShown({ name, invitation, purpose })}
                onChanged={() => void load()}
              />
            ) : (
              <section aria-labelledby="new-client-heading">
                <SectionTitle as="h2" id="new-client-heading">
                  Convidar cliente
                </SectionTitle>
                <div
                  ref={formAreaRef}
                  tabIndex={-1}
                  className="rounded-[var(--radius-card)] focus:outline-none focus-visible:ring-2 focus-visible:ring-[var(--color-brand-primary)]"
                >
                  <Card className="sm:p-6">
                    <NewClientForm
                      onCreated={(name, invitation) => {
                        setShown({ name, invitation, purpose: 'INVITE' })
                        void load()
                      }}
                    />
                  </Card>
                </div>
              </section>
            )}
          </div>
        </div>
      </div>
    </>
  )
}
