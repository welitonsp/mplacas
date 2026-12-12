# Checklist mestre — 11/12/2026

Legenda: histórico = informado em auditoria anterior, não revalidado; parcial = evidência de entrega incremental; **revalidado 11/12** = código e testes presentes na main `f7926ca` e passando (145 testes focados + CI da main), sem prova operacional além da indicada. Escopo original dos itens MPL não foi recuperado; a revalidação confere o que o título descreve.

| ID | Objeto recuperado | Status |
|---|---|---|
| MPL-001 | Deployment 502/503 | Revalidado 11/12 — smokes do deploy frontend (`/api/health` 200 JSON, refresh pelo proxy) aprovados; `docs/RUNBOOK_MPL_001_PROXY.md` |
| MPL-002 | Proteção administrativa main | **Concluído 11/12/2026** — proteção da `main` criada pelo dono e conferida pela API: 9 checks obrigatórios (quality, frontend, postgres-integration, container, shell-lint, secret-scan, codeql, dependency-lock-drift, visual-regression; GitHub Actions), vale para administradores, sem push forçado nem exclusão, sem exigência de aprovação (mantenedor único). Gratuito (repositório público) |
| MPL-003 | Rate limiting | Revalidado 11/12 — limite de login por IP com lockout (`auth/session_service.py:435`; `test_auth_sessions.py:106`, `test_auth_cookie_session.py:708,741`) |
| MPL-004 | Cache | Escopo recuperado em 11/12/2026: invalidação completa do cache do painel (#335, `295f5a5`, 10/12). Revalidado contra a main: impressão digital cobre todas as entradas do ciclo e do histórico; evidência DQ-003 é aplicada na gravação (fora do cache); LRU limitado a 128; autorização antes do cache. Endurecimento: `Cache-Control: no-store` padrão em toda a API (PR MPL-004) |
| MPL-005 | Refresh token e cookies | Revalidado 11/12 — refresh só por cookie HttpOnly (`auth/router.py:260-278`); produção responde 401 ao refresh sem cookie |
| MPL-006 | Sessões | Revalidado 11/12 — `sid` da família no access token (`core/jwt.py:84,150`) |
| MPL-007 | Argon2 | Revalidado 11/12 — Argon2 (`auth/password.py:9`) |
| MPL-008 | Saturação autenticação | Revalidado 11/12 — `BoundedSemaphore(4)` (`auth/password.py:20`); 503 retentável testado (`test_auth_cookie_session.py:1018`) |
| MPL-009 | Modularização | Revalidado 11/12 — `test_cloud_jobs_modules.py`, `contract-module-boundaries.test.ts` |
| MPL-010 | Cobertura de testes | Revalidado 11/12 — gate `scripts/check_risk_coverage.py` no CI (`ci.yml:87`), job `quality` verde |
| MPL-011 | Regressão visual | Revalidado 11/12 — workflow `visual-regression` verde nos PRs #354, #327, #356. Política de mudança intencional aprovada pelo dono (rótulo `visual-change-approved`, só pelo dono, vale só no evento de aplicação e para o commit visto, aprova só diferença medida) |
| MPL-012 | Cold start | Revalidado 11/12 — aquecimento da API testado (`test_frontend_auth_contract.py:172`) |
| MPL-013 | Segurança dependências | Revalidado 11/12 — `npm audit` 0 (job frontend) e `pip-audit` sem vulnerabilidade conhecida |

| INT/DQ | Status |
|---|---|
| INT-001 | Relatório original indisponível, registrado formalmente (busca em 11/12/2026). Substituído pela auditoria nova INT-AUD-2026-12 (23 achados — 21 iniciais + F-10 e E-13 das revisões dos #377 e #378 —, 7 P1), em `INT_AUD_2026_12.md` |
| INT-002 | Parcial; #348 |
| INT-003 | Parcial; #349–352 |
| DQ-001 | Entrega incremental #349; revalidar |
| DQ-002 | Implementado, aguardando deploy: inventário de 10 entradas, não finitos em fatura/ANEEL/BCB (#357) e cadastro de usina/inversor auditado (parser das marcas e data de comissionamento corrigidos; ver INT-003_DATA_GOVERNANCE.md) |
| DQ-003 | Parcial: cadastro administrativo por API com validação de unidade e consistência (#364); calibração só com evidência comprovada (o banco de produção não foi consultado para confirmar se há alguma). Tela de cadastro a construir |
| DQ-004 | Concluído no código: relatórios novos gravam a linhagem (#359) e as exportações PDF/Excel/CSV a exibem (#363). Snapshots anteriores seguem sem linhagem por imutabilidade (decisão). Operacional pendente: deploy do backend |
| DQ-005 | Parcial avançado; varredura de todos os consumidores de energia diária feita, única exceção corrigida no #360. Sem SQL textual sobre energia diária em `src/`. Resta a calibração por capacidade histórica (DQ-003) |
| INT-014 | Concluído e em produção (`9cf21cd`, 11/12/2026): `GET /energy/backtest/latest` (#361, ADR-103, `INT_014_V1`) e seção "Precisão das estimativas" na aba Técnica (#362, `f5d922b`, capturas aprovadas pela política MPL-011) |


## Consolidação final — 11/12/2026 (main `0f23eb4`)

Classificação: **Concluído** = código na main, testes e CI aprovados e já em produção;
**Concluído no código** = na main com CI aprovado, mas ainda não publicado no backend
(produção roda `9cf21cd` desde 11/12/2026); **Parcial**; **Bloqueado** = depende de decisão ou acesso
do dono; **Pendente**. Nada que esteja só na main é dado como concluído operacionalmente.

| Item | Classificação | Entrega | Evidência objetiva |
|---|---|---|---|
| MPL-001 Deployment 502/503 | Concluído | histórico | Smokes do deploy frontend 11/12 (`/api/health` 200 JSON, refresh pelo proxy); `/ready` de produção com `database_ready: true` |
| MPL-002 Proteção da main | Concluído | regra criada pelo dono; #358 (`d4a5564`) | API `branches/main/protection`: 9 checks obrigatórios, `enforce_admins`, sem push forçado; PR #358 bloqueado até o CI passar |
| MPL-003, 005–013 | Concluído | histórico | Código e testes revalidados (145 testes focados, CI da main); ver linhas acima |
| MPL-004 Cache | Implementado, aguardando deploy | #335 (`295f5a5`) + PR MPL-004 | Escopo recuperado; revalidado; `no-store` padrão. Navegador guarda só preferências, nenhum dado da API |
| INT-001 Lista de 22 achados | Encerrado como indisponível | — | Original não localizado (commits, PRs, branches, projeto, conversas). Auditoria nova INT-AUD-2026-12 em andamento: correções por PR, prioridade P1 |
| INT-002 Integridade energética | Parcial | #348 e incrementos (`docs/INT_002_ENERGY_INTEGRITY.md`) | Em produção desde `ed322d7`. Restam reativações múltiplas, mudança histórica de potência e tela de datas de operação |
| INT-003 / DQ-001 | Parcial | #349 | Contrato `INT_003_V1` e leitura de completude; não revalidado nesta sessão |
| DQ-002 Inventário de entradas | Implementado, aguardando deploy | #357 (`8560d52`) | Inventário de 10 entradas (AUDITORIA_INTELIGENCIA.md); não finitos fechados em fatura/ANEEL/BCB; #357 em produção desde `9cf21cd`; auditoria do cadastro em PR próprio (aguarda deploy). Risco residual: NaN não barrado pelo CHECK do banco, só pela aplicação |
| DQ-003 Capacidade AC | Parcial | #364 (`0f23eb4`) | Cadastro ADMIN por API com validação de unidade/consistência (422 com código); tela bloqueada pela política visual; produção não consultada sobre evidências existentes. Em produção desde `9cf21cd` |
| DQ-004 Linhagem | Concluído no código | #359 (`0e1ca4c`), #363 (`333ecf7`) | Relatórios novos gravam `DQ_004_V1`; PDF/Excel/CSV exibem; antigos byte a byte iguais. Em produção desde `9cf21cd` |
| DQ-005 Cobertura transversal | Concluído no código | #360 (`4d3e100`) | Varredura de todos os consumidores; única exceção corrigida; sem SQL textual sobre energia. Calibração depende de dados do DQ-003. Em produção desde `9cf21cd` |
| INT-014 Backtesting | Em produção | backend #361 (`4ec596f`); interface #362 (`f5d922b`) | `GET /energy/backtest/latest` com 21 testes e ADR-103; injeção/consumo indisponíveis por não haver método (não inventado). Backend `9cf21cd` no Render (deploy manual do dono); rota confirmada em produção (401 sem credencial × 404 em rota inexistente; presente no OpenAPI) |
| Dependências (#354, #327, #331) | Concluído no código | #354 (`7ca50dd`, frontend publicado), #327 (`3930071`) | Frontend em produção; cryptography 51.0.1 e uvloop aguardam deploy do backend |
| Deploy do backend | Bloqueado | — | Homologado (CI/segurança verdes, sem migration pendente, `/ready` ok, plano free); disparo pela sessão negado pelo controle de permissões. Ação manual do dono |
