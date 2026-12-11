# INT-003 — primeira entrega de governança

Base: INT-002, commit b12bcba. Deployment Render confirmado live; sondagem
independente de readiness não disponível na sessão de validação.

| Item | Incremento | Limite |
|---|---|---|
| DQ-001 | Contrato INT_003_V1 e códigos de falha | Ainda não exposto por API |
| DQ-002 | Validação antes de gravar energia diária e validar clima | Outras entradas precisam de inventário |
| DQ-003 | Não finitos, negativos e limite do armazenamento de energia | Não é limite físico por potência instalada |
| DQ-004 | Fonte anterior em nova versão e versionamento de mudança de fonte | Fonte legada permanece nula; sem backfill |
| DQ-005 | Matriz diária do roster esperado; ausente, inválido, duplicado e estados explícitos | Ainda não integrada a todos os motores |

A migration 0057 é aditiva, nullable e não atualiza registros históricos.
Nenhum snapshot ou cálculo existente é recalculado por este incremento.
A matriz é opt-in; não altera consumidores legados. Origem de leitura não
equivale a linhagem completa da transformação. Valores altos mas finitos
exigem regras calibradas por capacidade e vigência, não um teto arbitrário.

Homologação: CI, PostgreSQL upgrade/downgrade/upgrade, alembic check, testes
sintéticos e regressão de snapshots. Não executar 0057 em produção ou mesclar
antes da aprovação. Sem novas dependências ou serviços.


## Segundo incremento

A matriz passa a governar os ciclos energéticos, referências consolidadas,
estimativa por equipamento e diagnóstico de anomalias. Leituras inválidas,
duplicadas e fora da vigência não entram nas somas medidas. Dados legados
permanecem intactos. O PR fotovoltaico recusa entradas inválidas; a coleta
recusa lotes duplicados ou fora do intervalo e totais de medidor inválidos.
O contrato anterior de qualidade reutiliza as validações canônicas.
A fonte da leitura integra o fingerprint dos ciclos sem alterar snapshots.

Limites: não confundir teto de armazenamento com capacidade física.
O limite de rendimento existente é heurístico; calibração histórica por
capacidade ainda pendente. Não houve mudança de versão do modelo de PR nem
reprocessamento de resultados persistidos. Outras agregações, como métricas
por dispositivo e alertas, exigem auditoria adicional antes de declarar
cobertura universal.


## Terceiro incremento

Corrigida a colisão de tipos apontada pelo Mypy sem suprimir o gate.
Filtros SQL canônicos alcançam métricas por dispositivo, digest e alertas,
mantendo consultas agrupadas. Baselines desses caminhos usam leituras
consolidadas. Novos relatórios usam INT_003_V1; snapshots anteriores
continuam imutáveis. A classificação explícita de alertas de telemetria
parcial e a calibração científica por potência histórica continuam
pendentes; o filtro SQL não substitui a matriz completa para esses alertas.

## Quarto incremento — alertas com evidência parcial

Alertas consultam a matriz canônica e separam telemetria parcial de queda física.
O subtotal válido abaixo do esperado gera aviso de qualidade, sem comparação
percentual enganosa, escalonamento físico ou contaminação da sequência de falhas.
A mediana da usina usa somente dias integralmente consolidados. O roster usa
vigência explícita ou primeira observação histórica, sem inferir instalação.
Ausência total de leituras utilizáveis mantém o comportamento anterior de no-op;
calibração por capacidade histórica e inventário de entradas continuam pendentes.

A homologação detectou 10 SELECTs contra o teto de 9. A consulta de roster
passou a combinar vigência e primeira observação em um LEFT JOIN agrupado,
sem afrouxar o teste de desempenho. O teste adicional cobre observação antiga,
equipamento com data explícita sem leitura e equipamento observado só no futuro.

A mediana agregada de rendimento compara apenas dias consolidados com os mesmos
inversores previstos no dia avaliado. Dias com outro conjunto ficam fora da
amostra comparável; histórico insuficiente não vira evidência de queda. Se a
usina ficar abaixo da referência sem queda individual identificada, o alerta
não atribui a diferença a um inversor.


## Quinto incremento — evidência temporal de capacidade (DQ-003)

Migration 0058 cria intervalos de evidência por inversor, com limite máximo
AC comprovado (não potência nominal DC), fonte documental, fuso registrado e
fim exclusivo. Sem backfill e sem atribuir a potência atual ao passado.
O endpoint administrativo registra intervalos não sobrepostos e evento de
auditoria; RLS usa o escopo de dispositivo. O repositório de energia verifica
novas gravações utilizáveis contra o teto físico derivado do máximo AC e
da duração do dia local (arredondamento conservador para 0,001 kWh).
Sem intervalo comprovado não existe teto físico aplicável; não se inventa
capacidade. Este é um envelope físico, não previsão de rendimento climático.
Não recalcula snapshots nem reclassifica registros anteriores.

Limites explícitos: ainda não há fluxo de retificação/revogação de evidência
ou exposição de qualidade por API transversal. O teto heurístico do motor
legado permanece separado. É necessária homologação completa, inclusive
RLS e migration 0058. Não aplicar em produção nesta etapa.


## Sexto incremento — roster fora da janela e contrato de leitura

A primeira observação comprovada é carregada mesmo quando anterior à janela
de cálculo; a data de cadastro não é instalação. Ciclos, estimativas e
anomalias usam a evidência compartilhada, e a entrada do cache inclui essa
informação. Leitura administrativa de completude (até 90 dias) expõe a
versão do contrato e a matriz por equipamento/dia sob escopo de leitura
da usina. A API não regrava dados. A coleta de clima usa o código canônico
para fontes inválidas. Repetição idêntica de leitura histórica permanece
idempotente, mesmo quando nova evidência física foi cadastrada depois;
somente novas gravações e alterações são submetidas ao novo teto.

A falha do CI em f03c6ff foi exclusivamente o inventário de exclusão controlada
(ADR-101). A nova tabela integra a contagem e exclusão explícita antes dos
inversores; a fixture sintética comprova a preservação das demais usinas.
Não houve execução do procedimento de exclusão em produção.

A homologação de b0dcf23 encontrou invalidação excessiva de cache quando
uma observação antiga não altera o roster em nenhum dia relevante. A entrada
do ciclo normaliza a primeira observação ao primeiro dia com leitura na janela
(e ignora essa inferência quando a vigência explícita já governa). O teste
original permanece; regressão adicional cobre quando a evidência antiga de
um inversor silencioso realmente muda a completude e exige nova análise.


## Gate de integração e promoção (schema-first)

Em 10/12/2026, o serviço Render mplacas-api estava live no commit
`b12bcba2cc896b8d35204f7d5f86041054b1a213`, plano free, autoDeployTrigger off.
A migration de produção é manual. Os jobs GitHub que usam o banco de
produção, entretanto, fazem checkout da main por padrão. Mesclar código
que exige 0057/0058 sem preparar a execução causaria incompatibilidade.

Estratégia: separar integração de código de promoção operacional. Fixar
os oito workflows que usam diretamente o banco de produção no SHA estável
acima (incluindo o lockfile); manter o cron, os gates, os segredos e a
concorrência originais. No importador de tarifas, PR continua testando o
candidato sem banco. O CI, segurança e regressão visual continuam testando
HEAD. A configuração versionada do Render passa a exigir promoção manual,
alinhada com o estado live observado. O restore drill existente continua
com seu destino descartável e sua política de backup; não é disparado
por este incremento. O workflow migrate continua manual, sem execução
nesta etapa. Não há alteração de planos ou agendas.

Condição de merge: CI integralmente aprovado no HEAD que contém o gate,
sem conflito e com o estado real de auto-deploy do Render ainda off.
O merge não equivale a implantação, conclusão dos DQ ou autorização de DDL.
A versão operacional fica fixada e as novas funções não chegam ao usuário
até promoção explícita. A revisão transversal de entradas/linhagem segue
como pendência; não a mascarar com status de CI.

Promoção futura (não autorizada nesta etapa): confirmar backup/restauração,
revisar schema/ACL/RLS em ambiente isolado, autorizar as migrations 0057/0058,
validar a revisão e readiness, testar e publicar o SHA aprovado no Render,
remover os oito pins de forma coordenada em PR dedicado, revisar o contrato
correspondente e confirmar a primeira execução operacional. Até então,
manter o runtime fixado; não reativar auto-deploy. Em caso de incidente,
manter/repor o SHA estável, sem downgrade destrutivo automático.


## Promoção operacional — 10/12/2026 (horário de Goiás)

- Merge #349: `ed322d7ef0848a291e4b3996908840e59d677d2f`; CI da main 48671326773 aprovado.
- Backup e restauração: 48676739142, artefato 16469373823, aprovado antes de DDL.
- Neon: revisão 0056 confirmada; migrations 0057 e 0058 aplicadas via SQL
  transacional equivalente, com lock/statement timeout, revisão conferida,
  RLS ENABLE/FORCE e ACL verificadas em consulta independente. Sem backfill.
- Render: deploy dep-dcdjt50u01pc73an5sd0 live no SHA acima; free e autoDeploy off.
  Consulta inicial de logs após publicação sem erros; não substitui readiness.
- O PR de promoção atualiza os oito pins para o SHA implantado, em vez de
  voltar a um ref móvel main. Isso evita que merges futuros com DDL pendente
  sejam executados pelos jobs antes da promoção explícita. Importador de
  tarifas em PR continua usando o candidato, sem banco. Sem alterar cron,
  segredos, concorrência ou planos. A checagem pontual do PR exige /health,
  /ready e proxy de produção bem-sucedidos, sem credenciais nem dados reais.
  Só mesclar após a aprovação dessa checagem e dos demais workflows. A
  primeira execução operacional agendada ainda deverá ser observada;
  não disparar backfill, coleta duplicada ou purge para simular sucesso.
- DQ-002/004/005: permanecem pendências complementares documentadas; a
  promoção não equivale a encerramento integral da auditoria.

## Incremento complementar — DQ-002/DQ-004 (ingestão climática)

Validar os limites de armazenamento NUMERIC antes de gravar irradiação e
precipitação, com código ABOVE_MAXIMUM; não são limites físicos. A identidade
da fonte é normalizada uma única vez na entrada da coleta e compartilhada
pela persistência e projeção solar. Testes sintéticos cobrem os limites,
idempotência da fonte e rejeição do lote antes de escrita. Sem DDL, backfill,
reprocessamento histórico, dependências novas ou mudança nos pins de produção.
A linhagem de todas as transformações e a cobertura transversal continuam
pendentes. Não confundir este incremento com conclusão integral dos DQ.

## Incremento complementar — DQ-004 (origem da irradiação no ciclo)

O ciclo passa a transportar, junto ao valor selecionado de irradiação, as
fontes que sustentam esse valor, ordenadas deterministicamente. A regra
numérica existente (maior valor válido) não muda. Empates preservam todas as
fontes vencedoras; observações inferiores não contaminam a atribuição.
A identidade integra o fingerprint já existente (sem SELECT adicional),
invalida cache quando a evidência muda mesmo com valor igual, e mantém hit
quando uma fonte não selecionada aparece. Teste sintético de empate, troca
de fonte e valor inferior. Sem alterar cálculo, snapshots, schema, pins ou
contratos de API. Não é ainda linhagem persistida completa dos relatórios.

## Incremento DQ-004 — linhagem de entradas do relatório (11/12/2026)

Cada relatório mensal **novo** grava o bloco `lineage` (versão `DQ_004_V1`):
o SHA-256 das entradas exatas que o cálculo leu, para o ciclo atual e o
anterior (o mesmo digest da chave de cache do painel), a versão do contrato
de qualidade e contadores legíveis por ciclo, sobre a janela de referência
lida (ciclo ± 30 dias, campos `window_*`): leituras por fonte (fonte
ausente conta como `UNKNOWN`, nunca é descartada), dias e fontes de
irradiação, tarifa cheia usada e períodos de operação. Digests só são
comparáveis dentro da mesma versão de linhagem: o digest cobre todos os
campos de `CycleInputs`, e um teste trava esse formato junto da versão. Não há data no
bloco: entradas iguais reconstroem o mesmo payload e o mesmo checksum.

O construtor canônico (`build_monthly_report_for_bill`) passou a ler as
entradas de cada ciclo uma única vez e calcular a partir delas. Antes, o
ciclo atual era lido duas vezes, o que sob READ COMMITTED podia misturar
dois estados do banco. Os números não mudam (teste de equivalência com o
caminho do painel).

Limites: snapshots anteriores não têm linhagem e não são regravados
(ADR-038/081). O digest identifica as entradas, mas não as guarda: provar
o valor de uma leitura antiga exige que ela ainda exista no banco ou em
`daily_energy_versions`. Exportações CSV/PDF/XLSX não mostram o bloco. Sem
DDL, migration, backfill ou mudança de dados em produção.

## Incremento DQ-005 — varredura de consumidores de energia diária (11/12/2026)

Varredura estática de todo módulo que referencia `DailyEnergy`: os
provedores (NEPViewer, Growatt) só produzem leituras; pipeline e runtime só
repassam resultados; retenção e exclusão controlada (ADR-101) apagam linhas
sem calcular. Todo consumidor que **calcula** com energia diária já passa
pelas regras canônicas (`data_quality`, matriz por equipamento/dia ou
`db/quality.py`), com uma exceção, corrigida aqui: a checagem de conflito ao
editar datas de operação contava qualquer leitura não UNAVAILABLE, inclusive
valores inválidos (negativo, NaN, acima do limite). Agora só leituras
utilizáveis contradizem um período proposto (`usable_measurement_predicates`,
sem as datas de vigência, que são o objeto da edição).

Busca adicional por SQL textual (`text(...)`) sobre energia diária: nenhuma
ocorrência em `src/`. A calibração por capacidade histórica segue pendente (DQ-003).

## Incremento DQ-004 — linhagem nas exportações (11/12/2026)

As três exportações do relatório mensal mostram o bloco de linhagem quando o
relatório o tem, a partir de uma única lista de linhas (chave estável, rótulo,
valor gravado):

- CSV: linhas da seção `lineage` (natureza `LINEAGE`), sempre depois de tudo o
  que a exportação já trazia; chaves como `inputs_sha256`,
  `current_cycle.reading_source.<FONTE>`.
- Excel: bloco "Linhagem das entradas (DQ-004)" na aba Metadados (coluna A a
  chave, B o valor inteiro e copiável, C o rótulo em português).
- PDF: tabela "Linhagem" no Anexo de auditoria; o digest de 64 caracteres
  aparece em duas metades na célula, sem alterar o valor.

Relatórios gravados antes do DQ-004 não têm linhagem e exportam exatamente como
antes (teste: o CSV antigo é prefixo byte a byte do novo; Excel e PDF sem o
bloco). Para relatórios novos, o CSV ganha linhas a mais: quem o processa fora
do sistema deve filtrar pela coluna `section`, como já era o contrato. Valores
de ausência ("(sem ciclo anterior)", "(indisponível)", "(nenhuma)") são texto de
apresentação, não dados gravados.

## Incremento DQ-003 — consistência da potência AC comprovada (11/12/2026)

O cadastro de evidência (`POST /plants/{id}/devices/{device}/capacity-evidence`,
ADMIN) passa a recusar com 422 e código legível o valor que contradiz uma
potência já declarada, sem inferir nenhuma:

- `capacity_exceeds_device_ac_rating`: acima de 110% da potência AC nominal do
  próprio inversor;
- `capacity_exceeds_plant_ac_rating`: acima de 110% da potência AC da usina;
- `capacity_implausible_for_installed_dc`: acima de 2 × a potência DC instalada
  (do inversor, ou da usina se o inversor não a declara) — quase sempre watts
  digitados como kW, ou DC e AC trocados.

Potência ausente não é inventada: a checagem correspondente simplesmente não
se aplica. DC (módulos) e AC (inversor) nunca são tratados como a mesma
grandeza; a DC só limita a ordem de grandeza plausível. Sem evidência
cadastrada, continua não existindo teto físico (calibração condicionada a dado
comprovado). Sobreposição de períodos continua 409.

## Incremento DQ-002 — auditoria do cadastro de usina e inversor (11/12/2026)

Varredura dos caminhos que gravam a configuração técnica: `PATCH
/plants/{id}/technical-configuration` (tela Minha usina), criação de usina
confirmada a partir do app da marca e preenchimento automático (`autofill`).

| Verificação | Resultado |
|---|---|
| NaN, ±infinito, negativos, zero, excesso de casas (API) | Já rejeitados pelos esquemas (`gt=0`, `max_digits`, `decimal_places`; Pydantic recusa não finitos). Conferido com testes de borda |
| Unidades | API em kWp (DC) e kW (AC), nomes de campo explícitos; parser das marcas recebe a unidade fixa de cada fonte (W na Growatt, kW na OpenAPI) |
| **Parser das marcas** | **Defeito corrigido.** Lia só o primeiro trecho numérico: `"5.5e3"` kW virava 5,5; `"1.234,5"` virava 1,234; `"1e400"` virava 1. Agora lê o número inteiro (com expoente) e devolve `None` para formato ambíguo (milhar, dois números) |
| **Data de comissionamento** | **Defeito corrigido.** A tela bloqueava mês futuro, a API não. Define o regime da Lei 14.300 (art. 27) e os meses do investidor: agora `422 commissioned_on_in_future`, comparado ao dia local da usina, antes de qualquer alteração |
| AC × DC na usina e no inversor | **Sem limite, por decisão.** A potência nominal AC do inversor pode legitimamente superar a DC (inversor comprado para ampliação). A regra `MAX_AC_OVER_DC` do #364 continua só na evidência de saída máxima, que não pode exceder o que as placas entregam. Inversor folgado só deixa de atribuir perda por corte |
| Duplicidade | `devices` único por (`provider`, `serial_number`); payload rejeita `device_id` repetido |
| Isolamento | Escrita exige ADMIN; inversor buscado com `plant_id` da usina; testes de outro inquilino e de inversor alheio já existentes |
| Persistência | `CHECK (> 0)` em usina e inversor. Risco residual: no PostgreSQL `'NaN'::numeric > 0` é verdadeiro; todos os caminhos de escrita barram NaN na aplicação. Endurecer exigiria DDL em produção sem necessidade atual |
| Registros existentes | Regras novas valem só na gravação; nada é reprocessado |

## Incremento DQ-003 — tela de potência AC comprovada (11/12/2026)

Seção "Potência AC comprovada" em Minha usina, sobre os endpoints do #364.

- Por inversor: potências declaradas lado a lado, DC (placas ligadas a ele, kWp) e AC (nominal do inversor, kW), e o histórico cronológico das evidências.
- Registro (só ADMIN; perfil de leitura vê o histórico): potência AC máxima em kW, documento que comprova, primeiro e último dia de vigência. A tela fala em último dia (inclusive) e envia `valid_until` = dia seguinte (exclusivo no backend), conversão num único ponto (`capacity-evidence-contracts.ts`).
- Integridade: nenhum valor pré-preenchido a partir da potência nominal atual; nada é estendido a períodos passados; não há edição nem exclusão (o histórico só cresce).
- Validação: local (valor > 0, até 3 casas, documento obrigatório, último dia não antes do primeiro, sobreposição com evidência existente) e do servidor, autoritativa: 409 sobreposição; 422 com código (`capacity_exceeds_device_ac_rating`, `capacity_exceeds_plant_ac_rating`, `capacity_implausible_for_installed_dc`) traduzido; 403 e 404.
- Desempenho: seção carregada sob demanda (pedaço próprio, 3,71 kB; teto 4,50 kB). Sem ela no módulo, Minha usina caiu de 10,40 kB (acima do teto de 10,00 kB) para 8,18 kB.

