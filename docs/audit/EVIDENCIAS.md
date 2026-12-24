# Evidências GitHub verificadas em 11/12/2026

| PR | Estado | Merge SHA |
|---|---|---|
| [#327](https://github.com/welitonsp/mplacas/pull/327) | Mesclado | 3930071f52aa6e31be1e301d55ae50f21cb6106e |
| [#331](https://github.com/welitonsp/mplacas/pull/331) | Fechado sem merge como substituído pelo #354; equivalência verificada ([comentário](https://github.com/welitonsp/mplacas/pull/331#issuecomment-7621488956)) | — |
| [#348](https://github.com/welitonsp/mplacas/pull/348) | Mesclado | b12bcba2cc896b8d35204f7d5f86041054b1a213 |
| [#349](https://github.com/welitonsp/mplacas/pull/349) | Mesclado | ed322d7ef0848a291e4b3996908840e59d677d2f |
| [#350](https://github.com/welitonsp/mplacas/pull/350) | Mesclado | a01fd461ad5a9be78400fd5bd32c53ae6c83fac3 |
| [#351](https://github.com/welitonsp/mplacas/pull/351) | Mesclado | 2b924f4806d7b5feca788717d0ab56ad7418e088 |
| [#352](https://github.com/welitonsp/mplacas/pull/352) | Mesclado | a83a3327c06caedc6515311a40e7b8455c6e0911 |
| [#353](https://github.com/welitonsp/mplacas/pull/353) | Mesclado | aaeaccff0e94ff0cb09932c441ec359146523455 |
| [#354](https://github.com/welitonsp/mplacas/pull/354) | Mesclado | 7ca50ddc19622412442024716d28750b93362eba |
| [#355](https://github.com/welitonsp/mplacas/pull/355) | Mesclado | a1d4c7adb0fed19604f6bd12cf87fc438d68903c |
| [#356](https://github.com/welitonsp/mplacas/pull/356) | Mesclado (docs de auditoria) | f7926caea2a1f5aa98243cd752082c75c858a2ad |
| [#357](https://github.com/welitonsp/mplacas/pull/357) | DQ-002 não finitos; 1899 passed, 14 skipped local; reviewer APROVADO COM RESSALVAS, ressalvas atendidas; CI da main [aprovado](https://github.com/welitonsp/mplacas/actions/runs/48796740097) | 8560d528d1f3ac888054b55019372b54b15d0fc2 |
| [#358](https://github.com/welitonsp/mplacas/pull/358) | Mesclado (MPL-002, docs) | d4a5564e34fd98c191d50ecee90c1763a7e1ab70 |
| [#359](https://github.com/welitonsp/mplacas/pull/359) | DQ-004 linhagem do relatório; 1918 passed, 14 skipped local; gate de cobertura aprovado; reviewer APROVADO COM RESSALVAS, ressalvas importantes atendidas | 0e1ca4cdf90265a5e952f2633bf1de124763f6c3 |
| [#360](https://github.com/welitonsp/mplacas/pull/360) | DQ-005 conflito de datas de operação só com leituras utilizáveis; 1923 passed, 14 skipped local | 4d3e1001228f96f0182904325e5b54f711c80be4 |
| [#361](https://github.com/welitonsp/mplacas/pull/361) | INT-014 backend do backtesting; 1944 passed, 14 skipped local; gate de cobertura aprovado; reviewer APROVADO COM RESSALVAS, ressalvas atendidas | 4ec596f56d90e84d8f29b740d7ae5fc9c86cf9a5 |
| [#362](https://github.com/welitonsp/mplacas/pull/362) | INT-014 interface (rascunho); aguarda política de aprovação visual | — |
| [#363](https://github.com/welitonsp/mplacas/pull/363) | DQ-004 linhagem nas exportações; reviewer APROVADO COM RESSALVAS, atendidas | 333ecf7417eedbb9b9c580a331c86b6ee6241dbf |
| [#364](https://github.com/welitonsp/mplacas/pull/364) | DQ-003 consistência da potência AC comprovada; 1952 passed, 14 skipped local | 0f23eb4bb5264714dd07d6205bfbe49a13c33db3 |

#349 reportou 1852 testes, 14 skipped, 5 warnings, cobertura 88%, Mypy 266 arquivos e PostgreSQL isolado aprovado. Métricas históricas, não gates atuais. #350 reportou schema 0058, backup/restore e Render ed322d7 live, oito pins atualizados; primeiro ciclo agendado ainda a observar. Não houve revalidação operacional nesta revisão.

## Homologação pós-merge #354/#327 (11/12/2026)

| Verificação | Resultado | Evidência |
|---|---|---|
| CI da main após #354 (`7ca50dd`) | Aprovado | [CI](https://github.com/welitonsp/mplacas/actions/runs/48789101919), [Security](https://github.com/welitonsp/mplacas/actions/runs/48789101897) |
| Deploy frontend após #354 | Aprovado, smokes `/api/health` e refresh pelo proxy | [Deploy Frontend](https://github.com/welitonsp/mplacas/actions/runs/48789101909), deploy `https://d1911fa5.mplacas-frontend.pages.dev` |
| Produção servindo o build homologado | `App-D0R3conD.js` (mesmo hash do build do CI); `/dashboard` sem sessão redireciona a `/login`; `/api/health` = `{"status":"ok","service":"mplacas","version":"0.5.0"}` | Verificação em navegador, sem credenciais |
| CI da main após #327 (`3930071`) | Aprovado | [CI](https://github.com/welitonsp/mplacas/actions/runs/48789802357), [Security](https://github.com/welitonsp/mplacas/actions/runs/48789802543) |
| Backend após #327 | Não promovido (`render.yaml` `autoDeployTrigger: "off"`); cryptography 51.0.1 e uvloop 0.24.0 só entram no próximo deploy manual | `render.yaml` |
| Equivalência #331 → main | `frontend/package.json` idêntico; `package-lock.json` com 0 diferenças de `version`/`integrity` | [comentário no #331](https://github.com/welitonsp/mplacas/pull/331#issuecomment-7621488956) |

Orçamento de bundle após #354: 22 categorias (react-router + App + api fundidas, teto = soma exata dos três anteriores, decisão do dono); total gzip 239,80 → 236,69 kB. Detalhes no [comentário do #354](https://github.com/welitonsp/mplacas/pull/354#issuecomment-7621477074).

## MPL-002 — proteção da main (11/12/2026)

`GET /repos/welitonsp/mplacas/branches/main/protection`: `enforce_admins=true`, `allow_force_pushes=false`, `allow_deletions=false`, `required_pull_request_reviews=null`, `strict=false`, checks obrigatórios do app GitHub Actions (15368): quality, frontend, postgres-integration, container, shell-lint, secret-scan, codeql, dependency-lock-drift, visual-regression. Ficaram de fora, por não rodarem em todo PR ou por não serem gate de correção: `tarifas` (só com mudança no importador ANEEL), `CodeQL` (app de code scanning, nem sempre presente) e `captura-visual` (só gera imagens; falha com queda de rede do runner). A regra foi criada pelo dono na interface do GitHub; a API desta sessão não tem permissão de escrita em configurações. Nenhum workflow faz push direto na `main`.

## Homologação para deploy do backend (11/12/2026)

| Verificação | Resultado |
|---|---|
| main | `0f23eb4`; [CI](https://github.com/welitonsp/mplacas/actions/runs/48833871690) e [Security](https://github.com/welitonsp/mplacas/actions/runs/48833871615) aprovados, inclusive o job `container` (imagem com cryptography 51.0.1 e uvloop 0.24.0, inicialização contra PostgreSQL) |
| Migrations | `git diff ed322d7 0f23eb4 -- migrations` vazio: nenhuma DDL pendente; head 0058 já aplicado em produção (#350) |
| Inicialização | `CMD python -m mplacas.server`; sem `alembic upgrade` na partida nem `preDeployCommand` |
| Produção antes do deploy | `/ready`: `status ready`, `database_ready true`, `configuration_valid true`, `production_auth_ready true` |
| Render | `mplacas-api` (`srv-db6ntsgn74is7389mlp0`): plano `free`, `autoDeployTrigger off`, live `ed322d7` (`dep-dcdjt50u01pc73an5sd0`) |
| Disparo do deploy | Negado ao agente pelo controle de permissões da sessão; não contornado. Ação manual do dono |

## MPL-011 — política de mudança visual intencional (11/12/2026)

| Verificação | Resultado |
|---|---|
| Decisão | `frontend/scripts/visual-decision.mjs`: 15 testes `node --test` (sem diferença, diferença sem/com rótulo, falha mista, captura instável, erro fora dos testes, pulo diferente da referência, contagem divergente, comparação falha sem teste identificado, relatório ausente, código de saída da linha de comando) |
| Contrato | `tests/test_visual_regression_contract.py`: 3 testes (gatilhos, job obrigatório nunca pulado, aprovação só no evento `labeled` do próprio rótulo e para o commit comparado, remoção do rótulo com escrita só no job dedicado) |
| Relatório | JSON do Playwright 1.65 gerado e lido de ponta a ponta em execução local sem navegador |
| Revisão independente | 1ª rodada REPROVADA (falha fora dos testes passava; rótulo antigo valia em reabertura/outro rótulo); corrigido e revisado de novo |
| Clone raso | segundo pai do merge lido por `git cat-file` (verificado; `HEAD^2` falha em clone raso) |
| CI do PR #366, 1ª execução | `visual-regression` reprovou sem diferença visual: a regra "nenhum teste pulado" pegou o pulo intencional do teste de rolagem no desktop. Regra trocada por "mesmos pulados que a referência" (mesmo harness sobre o build base) |
| CI do #362 sob a política | Diferença real (aba Técnica 1440×1794 → 1440×4220) classificada como "não é diferença": o registro de chamadas do Playwright cita `with timeout 15000ms` mesmo em comparação concluída. Correção: classificar só o resumo antes de `Call log:`, sem códigos ANSI; mensagem real do CI virou caso de teste |

## Recálculo do histórico do E-06 (12/12/2026, 19h30)

| Verificação | Resultado |
|---|---|
| Autorização | Dono, no chat, para o último ano e depois para todo o histórico |
| Execuções | `climate-history` 49031301453 (12/12/2025 a 11/12/2026) e 49032569378 (15/08/2024 a 11/12/2026), ambas com sucesso, runtime `a9d6003` |
| Clima | 850 dias do Open-Meteo regravados; sol projetado na versão V2 |
| PR | 438 dias com PR V2; 49 dias sem PR (sem energia ou sem POA); linhas V1 preservadas |
| Linha de base | 377 dias, de 22/08/2025 a 11/12/2026: antes disso o primeiro ano de referência não está completo |
| Perdas | Classificação regravada em todos os dias do intervalo |
| Alertas | Nenhum: o workflow não tem segredos do Telegram e não chama o envio |

## Migração 0059 e deploy do backend em produção (12/12/2026, 23h55)

| Verificação | Resultado |
|---|---|
| Autorização | Dono, no chat, 12/12/2026 23h36: "Sim, pode criar" (tabela das previsões da fatura) |
| PR | #405 (INT-014, etapa 6), squash `72441aa`; 13 verificações verdes; revisão do Codex sem achados |
| Migração | Workflow `migrate`, execução 49058641229, sucesso (`cloud_job_migration_completed`); só cria `next_bill_forecast_snapshots` (`20261213_0059`), nada existente muda |
| Ordem | Migração antes do deploy; o serviço web não lê nem grava a tabela nova |
| Deploy | `dep-dcf0hdmtlv9c73bvu6g0`, commit `72441aa` (main), status `live` |
| Inicialização | Log do Render: `Application startup complete` 02:54:27 UTC; nenhum log de erro nem aviso desde o deploy |
| Pins | Seis workflows de produção e o contrato avançados de `5746e2e` para `72441aa`: o `daily-pipeline` passa a gravar a previsão do dia |

## Publicação do frontend após #404 (12/12/2026, 23h30)

| Verificação | Resultado |
|---|---|
| PR | #404 (cartão "Próxima fatura", INT-014 etapa 4), squash `bd7d85b` |
| Aprovação visual | Dono, por escrito, para o commit `00b7e25`; rótulo `visual-change-approved` aplicado em nome dele; regressão visual aprovada depois do rótulo |
| Publicação | Workflow deploy-frontend, execução 49056770398, sucesso; verificações do site aprovadas |
| Backend | Sem mudança: sem deploy no Render nem avanço de pins |

## Deploy do backend em produção (12/12/2026, 20h30)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dcetgqtg1s2s738mmnng`, autorizado pelo dono, commit `5746e2e` (main), status `live` |
| Inicialização | Log do Render: `Application startup complete` 23:28:28 UTC; nenhum log de erro nem resposta 5xx desde o deploy |
| Conteúdo novo | #402 (INT-014, ADR-104): previsão da próxima fatura em `GET /energy/forecast/latest`, previsão do tempo de 16 dias do Open-Meteo (host `api.open-meteo.com` no padrão da allowlist; o Render não define a variável) |
| Migrations | `git diff a9d6003 5746e2e -- migrations` vazio: nenhuma DDL |
| CI do PR | 12 verificações verdes; dois achados do Codex corrigidos no próprio PR (um ciclo por mês no refaturamento; créditos só com rateio de 100 % confirmado) |
| Pins | Seis workflows de produção e o contrato avançados de `a9d6003` para `5746e2e` |

## Deploy do backend em produção (12/12/2026, 19h00)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dces3unf3r2c73ercu3g`, autorizado pelo dono, commit `a9d6003` (main), status `live`; anterior `f2ca143` desativado |
| Inicialização | Log do Render: `Application startup complete` 21:52:39 UTC; nenhum log de erro nem resposta 5xx desde o deploy |
| Conteúdo novo | #397 (E-06): modelo solar `MPLACAS_POA_DAILY_ERBS_ISOTROPIC_V2`, comando `recalculate-analyses` e opção `recalcular_analises` no `climate-history` |
| Migrations | `git diff f2ca143 a9d6003 -- migrations` vazio: nenhuma DDL |
| CI do PR | 13 verificações verdes; achado do Codex (runtime fixado sem o comando novo) respondido: é este avanço de pins |
| Pins | Seis workflows de produção e o contrato avançados de `f2ca143` para `a9d6003` |

## Deploy do backend em produção (12/12/2026, 16h00)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dcepj3mgekts73ckloig`, disparado a pedido do dono, commit `f2ca143` (main), status `live`; anterior `06f3547` desativado |
| Conteúdo novo | #388 (E-10, F-03), #389 (F-04, F-06), #391 (F-05, F-07, F-08), #392 (E-08, E-09, E-11), #393 (E-07, E-12), #394 (F-10), #395 (E-13); também #371 (DQ-003), #375 (INT-002) e #390 (MPL-011, documentação) |
| Migrations | `git diff 06f3547 f2ca143 -- migrations` vazio: nenhuma DDL. O fator térmico do E-13 vai em `assumptions_json` |
| CI da main | CI, Security analysis e Deploy Frontend verdes em `f2ca143` |
| Inicialização | Log do Render: `Application startup complete` 19:00:16 UTC |
| Logs | Nenhum log de erro nem resposta 5xx desde o deploy |
| Pins | Seis workflows de produção e o contrato avançados de `06f3547` para `f2ca143` |

## Deploy do backend em produção (12/12/2026, 14h08)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dcenujek1f9s73auitt0`, disparado a pedido do dono, commit `06f3547` (main), status `live`; anterior `771c75c` desativado |
| Conteúdo novo | #384 (pins e homologação), #385 (E-04: DC da usina para inversor único e motivo `DEVICE_CAPACITY_MISSING`), #386 (E-05: queda explicada por baixa irradiação limitada a ATTENTION e fora da sequência) |
| Migrations | `git diff 771c75c 06f3547 -- migrations` vazio: nenhuma DDL |
| CI da main | CI e Security analysis verdes em `06f3547`; Deploy Frontend verde em `e469989` (#385); #386 não muda o frontend |
| Inicialização | Log do Render: `Application startup complete` 17:08:17 UTC |
| Logs | Nenhum log de erro nem resposta 5xx desde o deploy |
| Pins | Seis workflows de produção e o contrato avançados de `771c75c` para `06f3547` |

## Deploy do backend em produção (12/12/2026, 13h07)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dcen20ugekts73cde6o0`, disparado a pedido do dono, commit `771c75c` (main), status `live`; anterior `2dffd66` desativado |
| Conteúdo novo | #382 (F-02: regra única `savings_quality` para ROI e painel do investidor), #383 (E-03: recálculo da janela móvel de 7 dias) |
| Migrations | `git diff 2dffd66 771c75c -- migrations` vazio: nenhuma DDL |
| CI da main | CI e Security analysis verdes em `771c75c`; Deploy Frontend verde em `1ec41f0` (#382); #383 não muda o frontend |
| Inicialização | Log do Render: `Application startup complete` 16:07:13 UTC; instância anterior encerrada sem erro (`Application shutdown complete`) |
| Logs | Nenhum log de erro nem resposta 5xx desde o deploy |
| Pins | Seis workflows de produção e o contrato avançados de `2dffd66` para `771c75c` |

## Deploy do backend em produção (12/12/2026, 12h11)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dcem8aifngtc73difreg`, disparado a pedido do dono, commit `2dffd66` (main), status `live`; anterior `6250949` desativado |
| Conteúdo novo | #379 (pins e homologação), #380 (remoção do código da Growatt, ADR-101 passo 4) |
| Migrations | `git diff 6250949 2dffd66` sem arquivo de migration: nenhuma DDL |
| CI da main | CI, Security analysis e Deploy Frontend verdes em `2dffd66` |
| Inicialização | Log do Render: `Application startup complete` 15:12:25 UTC; instância anterior encerrada sem erro |
| Logs | Nenhum log de erro desde o deploy (só avisos do pip no build) |
| Pins | Seis workflows de produção e o contrato avançados de `6250949` para `2dffd66` (`meter-readings` e `provider-claims-report` saíram no #380) |

## Deploy do backend em produção (11/12/2026, 21h21)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dce96r5bedkc73en2vr0`, manual pelo dono, commit `6250949` (main), status `live`; anterior `9cf21cd` desativado |
| Conteúdo novo | #370 (DQ-002), #372 (recuperação de coleta), #373 (INT-002 potência histórica), #374 (MPL-004), #376 (docs), #377 (F-01/F-09), #378 (E-01/E-02) |
| Migrations | `git diff 9cf21cd 6250949` sem arquivo de migration: nenhuma DDL (versões novas da baseline/taxonomia/expectativa usam colunas existentes) |
| Inicialização | Log do Render: `Application startup complete` 00:21:51 UTC; instância anterior encerrada sem erro |
| `/health` | `status ok`, versão 0.5.0 |
| Logs | Nenhum log de erro e nenhuma resposta 5xx desde o deploy (consulta às 00:22 UTC) |
| Pins | Oito workflows de produção e o contrato avançados de `9cf21cd` para `6250949` |
| Pendente de observação | Primeira rodada diária após o deploy: semente da baseline V2 (log `seasonal_baseline_bootstrap`) e recuperação de dias faltantes (#372) |

## Deploy do backend em produção (11/12/2026, 16h27)

| Verificação | Resultado |
|---|---|
| Deploy | `dep-dce4saafngtc73b9k8t0`, manual pelo dono, commit `9cf21cd` (main), status `live`; anterior `ed322d7` desativado |
| Migrations | `git diff ed322d7 9cf21cd` sem alteração em migrations: nenhuma DDL |
| `/health` | 200, `status ok`, versão 0.5.0 |
| `/ready` | 200, `status ready`, `configuration_valid true`, `database_ready true`, ambiente `production` |
| INT-014 | `GET /energy/backtest/latest` responde 401 sem credencial (rota inexistente responde 404); presente em `/openapi.json` |
| Logs | Nenhum log de aplicação warning/error e nenhuma resposta 5xx desde o deploy |
| Pins | Oito workflows de produção e o contrato avançados de `ed322d7` para `9cf21cd` |

## MPL-004 — auditoria de cache (11/12/2026)

Escopo original recuperado no histórico do Git: commit `295f5a5` / PR #335 ("MPL-004 — complete cache invalidation", 10/12/2026), invalidação do cache do painel executivo por impressão digital das entradas completas do ciclo atual e do anterior, com oito casos de regressão.

| Verificação | Resultado |
|---|---|
| Entradas da impressão digital | `CycleInputs`: fatura, leituras (energia e status), irradiação e origem, tarifa efetiva, períodos de operação. Entradas posteriores ao #335: linhagem DQ-004 reutiliza a mesma impressão digital; evidência DQ-003 atua na gravação das leituras, não no cálculo do painel |
| Memória | LRU em processo, 128 entradas |
| Concorrência | Sem `await` entre consulta e gravação do cache; processo único no Render |
| Isolamento | Chave inclui usina e fatura; faturas lidas com escopo de autorização antes do cache |
| Desatualização | Impressão digital recalculada a cada requisição (custa leituras, evita dado velho) |
| HTTP | **Endurecido:** respostas sem `Cache-Control` passam a sair com `no-store` (antes só relatórios, backtesting, clientes e provedores). Risco anterior baixo (requisições com `Authorization`, sem validadores) |
| Navegador | Só preferências em `localStorage` (usina selecionada, período, tema, sinal de sessão); nenhum dado da API; usina selecionada apagada ao sair |
| Serviços pagos | Nenhum (sem Redis) |


## Deploy do backend após #407 (13/12/2026, 00h10)

- #407 (INT-002: taxonomia de perdas usa a AC comprovada vigente no dia) mesclado como `4d86af5`, com CI verde e revisão do Codex sem achados. Sem DDL.
- Deploy no Render `dep-dcf0o0t6e07s73b5hih0` no ar às 03h08 UTC; "Application startup complete" às 03h08min34s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `72441aa` para `4d86af5`.

## Deploy do backend após #413 (14/12/2026, 15h27)

- #413 (INT-014 etapa 5: horizonte de 12 meses na previsão) mesclado como `38853d9`, com CI verde (inclusive a regressão visual) e revisão do Codex sem achados. Sem DDL e sem tela nova.
- Deploy no Render `dep-dcg39l6k1f9s73ch9h4g` no ar às 18h27 UTC; "Application startup complete" às 18h27min15s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `4d86af5` para `38853d9`.

## Migração e deploy após #414 (14/12/2026, 15h40)

- Dono aprovou a tabela nova em 14/12/2026 ("Sim, pode criar"). #414 (ADR-105: histórico da potência DC por inversor) mesclado como `227e2ad`, com CI verde e revisão do Codex sem achados.
- Migração aditiva `20261214_0060` (tabela `device_dc_capacity_changes`, RLS por inversor) aplicada em produção pelo workflow `migrate` (execução 49362751707, "Alembic upgrade head" com sucesso), antes do deploy. Nada apagado ou reescrito; sem preenchimento do passado.
- Deploy no Render `dep-dcg3fsfavr4c73afg7o0` no ar às 18h40 UTC, sem erros nem avisos nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `38853d9` para `227e2ad`.

## Deploy após #427 (15/12/2026, 21h45)

- Dono aprovou os exemplos de antes e depois em 14/12/2026 ("Aprovar e publicar"). #427 (padrão único das mensagens do Telegram) mesclado como `0e1df63`, com CI verde. Sem DDL.
- Deploy no Render `dep-dcg8r1bl550s73e8ngtg` no ar às 00h45 UTC; "Application startup complete" às 00h45min42s UTC, sem erros nos logs. Leva também os PRs #416 a #425, que eram só de frontend, CI ou documentação.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `227e2ad` para `0e1df63`.

## Deploy após #426 (15/12/2026, 09h39)

- Dono aplicou o rótulo `visual-change-approved` no #426 e confirmou por escrito ("PRONTO"). #426 (esperado de cada dia pelo sol do dia e rendimento recente) mesclado como `ae6028f`, com CI verde, incluindo `visual-regression`. Sem DDL.
- Deploy no Render `dep-dcgj9k8u01pc73e0c6u0` no ar às 12h39 UTC; "Application startup complete" às 12h39min30s UTC, sem erros nos logs. Frontend publicado pelo `Deploy Frontend` (execução 49541799931), com sucesso.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `0e1df63` para `ae6028f`.

## Deploy após #431 (15/12/2026, 10h53)

- Dono aprovou as 8 melhorias em 15/12/2026 ("Aprovado registra essas melhorias em check list e pode começar pelo 1") e deixou branch, PR, merge e deploy sem pedir. #431 (comparação entre os dois inversores em dias de sol parecido, ADR-106) mesclado como `4885871`, com CI verde, incluindo `visual-regression` (sem mudança de tela). Sem DDL.
- Deploy no Render `dep-dcgkc3vavr4c73c5iqb0` no ar às 13h53 UTC; "Application startup complete" às 13h53min07s UTC, sem erros nos logs. Leva também o #430, que era só de frontend.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `ae6028f` para `4885871`.

## Deploy após #434 (15/12/2026, 11h21)

- Item 2 das melhorias aprovadas pelo dono em 15/12/2026, com branch, PR, merge e deploy liberados sem pedir. #434 (diário de manutenção com antes e depois, ADR-107) mesclado como `12b3593`, com CI verde, incluindo `visual-regression` (sem mudança de tela).
- DDL: migração `20261215_0061` (tabela `maintenance_events`, RLS ligado e forçado, 1 política) aplicada pelo workflow `migrate` (execução 49561477614) antes do deploy. Conferido no Neon: `alembic_version` = `20261215_0061`, `relrowsecurity` e `relforcerowsecurity` verdadeiros.
- Deploy no Render `dep-dcgkpfa9lscs73d5lnl0` no ar às 14h21 UTC; "Application startup complete" às 14h21min42s UTC, sem erros nos logs. Leva também o #433, que era só de frontend (publicado pelo `Deploy Frontend`).
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `4885871` para `12b3593`.

## Deploy após #437 (15/12/2026, 11h59)

- Item 3 das melhorias aprovadas pelo dono em 15/12/2026, com branch, PR, merge e deploy liberados sem pedir. #437 (sonda só de leitura da curva do dia na NEPViewer: comando `probe-day-curve` e workflow manual `nep-day-curve-probe`) mesclado como `608706a`, com CI verde. Sem DDL e sem mudança de tela. Leva também o #436 (marcadores de manutenção no gráfico), que era só de frontend e foi publicado pelo `Deploy Frontend`.
- Deploy no Render `dep-dcglb8ss728c73ddg4qg` no ar às 14h59 UTC; "Application startup complete" às 14h59min31s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `12b3593` para `608706a`, incluindo o workflow novo da sonda.

## Deploy após #439 (15/12/2026, 12h29)

- Item 3 das melhorias aprovadas pelo dono em 15/12/2026, com branch, PR, merge e deploy liberados sem pedir. #439 (curva do dia de 5 minutos por inversor: tabela `device_day_curves`, coleta conferida contra a produção do dia e `GET /day-curve`) mesclado como `2a3c1a9`, com CI verde. Sem mudança de tela.
- DDL: migração `20261215_0062` (tabela `device_day_curves`, RLS ligado e forçado, 1 política) aplicada pelo workflow `migrate` (execução 49576130988) antes do deploy. Conferido no Neon: `alembic_version` = `20261215_0062`, `relrowsecurity` e `relforcerowsecurity` verdadeiros.
- Deploy no Render `dep-dcglp6om7kps7396ttp0` no ar às 15h29 UTC; "Application startup complete" às 15h29min23s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `608706a` para `2a3c1a9`.

## Deploy após #469 (24/12/2026, 09h55)

- Publica #468 (faixa de 80% na estimativa de sujeira, `MPLACAS_SOILING_RAIN_STEP_V2`, ADR-108) e #469 (próxima leitura impressa na fatura, `INT_014_FORECAST_V3`, ADR-104). CI da main verde.
- Migração `20261224_0064` (coluna opcional `utility_bills.next_reading_date`) autorizada pelo dono e aplicada pelo workflow `migrate` (execução 51589239366) antes do deploy; `alembic_version` conferida no banco.
- Deploy no Render `dep-dcmhcaf40ujc73avaigg` no ar às 12h56 UTC, sem erros nos logs. `/ready` com `database_ready: true`.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `d850097` para `d682bab`.

## Deploy após #460 (24/12/2026, 09h12)

- Publica #466 (consumo previsto pela média das 6 últimas faturas, `INT_014_FORECAST_V2`, ADR-104). #464, #409 e #460 só mexem em site, workflow e bibliotecas do frontend. CI da main verde. Sem DDL.
- Deploy no Render `dep-dcmgobqvcj2c739eujgg` no ar às 12h13 UTC, sem erros nos logs. `/ready` com `database_ready: true`.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `4689854` para `d850097`.

## Deploy após #463 (23/12/2026, 07h38)

- Publica #461 (pypdf 7.2.0) e #462 (data da próxima leitura, ADR-104); #463 só mexe em workflow, configuração e teste. CI da main verde. Sem DDL.
- Deploy no Render `dep-dclq93a9lscs73cnes0g` no ar às 10h38 UTC; "Application startup complete" às 10h38min53s UTC, sem erros nos logs. `/ready` com `database_ready: true` e `/api/health` 200 pelo proxy.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `266606f` para `4689854`.

## Deploy após #456 (16/12/2026, 10h47)

- Diário de manutenção também pelo painel (ADR-112): `POST`/`DELETE /maintenance/events` para administradores da usina, com auditoria, e a seção "Diário de manutenção" na página Produção, com o resultado antes e depois de cada registro. Mesclado como `266606f`, com CI verde e o rótulo `visual-change-approved` aplicado pelo mantenedor.
- Sem DDL: usa a tabela `maintenance_events` do ADR-107, com `source = "API"`.
- Deploy no Render `dep-dch9cbuq1p3s738imdd0` no ar às 13h47 UTC; "Application startup complete" às 13h47min08s UTC, sem erros nos logs. Frontend publicado pelo workflow "Deploy Frontend" com sucesso.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `2d82002` para `266606f`.

## Deploy após #454 (15/12/2026, 17h47)

- Item 8 das melhorias: resumo semanal e mensal com recordes no Telegram (ADR-111). Junto com o resumo das 6h07, sai o resumo da semana na segunda e o do mês no dia 1, com média por dia contra o período anterior e contra o mesmo mês do ano anterior, o esperado do PVGIS proporcional e os recordes de dia, semana e mês; comandos `/semana` e `/recordes`. Mesclado como `2d82002`, com CI verde.
- Sem DDL e sem job novo: roda no passo `daily-digest` que já existe; uma falha no resumo do período registra só o tipo do erro e não derruba o diário.
- Deploy no Render `dep-dcgqealbedkc73c77od0` no ar às 20h47 UTC; "Application startup complete" às 20h47min23s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `14696d9` para `2d82002`, para o resumo das 6h07 trazer o semanal e o mensal.

## Deploy após #452 (15/12/2026, 16h31)

- Item 7 das melhorias: segunda opinião do PVGIS (ADR-110). `PVcalc` do PVGIS (gratuito, sem chave) com localização, potência, inclinação, orientação e relevo, 14% de perdas; comando `/pvgis`, linha no `/mes` e `GET /pvgis/comparison`. Host `re.jrc.ec.europa.eu` entra na allowlist de saída. Mesclado como `14696d9`, com CI verde; a revisão automática não rodou por limite de uso.
- Sem DDL e sem job novo: o esperado do PVGIS fica em memória por uma semana.
- Deploy no Render `dep-dcgpap0n74is73fhrikg` no ar às 19h31 UTC; "Application startup complete" às 19h31min52s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `5299089` para `14696d9`.

## Deploy após #450 (15/12/2026, 16h12)

- Item 6 das melhorias: previsão de produção (ADR-109). Sol previsto pela Open-Meteo × aproveitamento mediano dos últimos 30 dias completos, com faixa pelos decis; linha "Previsão para hoje" no resumo das 6h07 e comandos `/hoje` (leitura ao vivo da NEPViewer e previsão do dia), `/amanha` e `/mes`. Mesclado como `5299089`, com CI verde; a revisão automática não rodou por limite de uso.
- Sem DDL: lê tabelas que já existem.
- Deploy no Render `dep-dcgp1pgn74is73fh3mr0` no ar às 19h12 UTC; "Application startup complete" às 19h12min26s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `fba46cc` para `5299089`, para o resumo das 6h07 trazer a previsão.

## Deploy após #448 (15/12/2026, 15h50)

- Item 5 das melhorias: estimativa de quanto a sujeira tira da produção e de quanto vale uma limpeza (ADR-108). Taxa medida pelo degrau no aproveitamento do sol depois de cada chuva forte após 14 dias secos ou mais; comando `/sujeira`, linha no resumo diário aos 30, 60, 90… dias secos e `GET /soiling/status`. Mesclado como `fba46cc`, com CI verde; os quatro achados da revisão automática corrigidos antes do merge (limpeza de hoje, chuva desconhecida, troca de potência perto da lavagem, produção sem sol medido). A última rodada da revisão automática não rodou por limite de uso.
- Sem DDL: lê tabelas que já existem.
- Deploy no Render `dep-dcgon7cipgvc738a7s1g` no ar às 18h50 UTC; "Application startup complete" às 18h50min08s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `517505e` para `fba46cc`.

## Deploy após #446 (15/12/2026, 14h53)

- Item 4 das melhorias: o sol do dia passa a vir do satélite (API gratuita de radiação por satélite do Open-Meteo, GOES nas Américas) sempre que ele cobre o dia; nuvem, chuva e temperatura seguem do arquivo, e se o satélite falhar o dia fica com o arquivo. Nova coluna opcional `daily_climate_observations.irradiation_source` (migração `20261215_0063`, só `add_column`). Mesclado como `517505e`, com CI verde e revisão automática sem achados.
- Migração aplicada pelo workflow `migrate` (execução 49607352571) antes do deploy.
- Deploy no Render `dep-dcgnsf0m7kps739ct1b0` no ar às 17h52 UTC; "Application startup complete" às 17h52min47s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `c6bdd10` para `517505e`.

## Deploy após #444 (15/12/2026, 13h09)

- Ajustes do item 3 pedidos pela revisão automática do #439: o dia que a fila de coleta recupera depois de uma falha também grava a curva (na transação do worker, num savepoint), e a energia da curva deixa de contar intervalos sem leitura maiores que 30 min. Mesclado como `c6bdd10`, com CI verde. Sem DDL.
- Deploy no Render `dep-dcgmc1vavr4c73cb80h0` no ar às 16h09 UTC; "Application startup complete" às 16h09min27s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `7971c69` para `c6bdd10`.

## Deploy após #442 (15/12/2026, 12h49)

- Continuação do item 3. O backfill de 15/11 a 14/12/2026 (workflow `backfill`, execução 49577945163, só coleta) gravou 50 de 60 curvas: 10 foram recusadas por não fechar com a produção do dia (9 dias de um inversor com a curva somando 66% a 75%, 1 dia do outro com 134%). #442 alarga a faixa de aceite para 50% a 200% (a unidade continua sem ambiguidade) e faz `GET /day-curve` informar a cobertura de cada curva e os inversores sem curva no dia. Mesclado como `7971c69`, com CI verde. Sem DDL.
- Deploy no Render `dep-dcgm2p6gekts73ff36l0` no ar às 15h49 UTC; "Application startup complete" às 15h49min41s UTC, sem erros nos logs.
- Pins dos jobs de produção e `_STABLE_PRODUCTION_REF` avançados de `2a3c1a9` para `7971c69`.
