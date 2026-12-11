# Checklist mestre — 11/12/2026

Legenda: histórico = informado em auditoria anterior, não revalidado; parcial = evidência de entrega incremental; **revalidado 11/12** = código e testes presentes na main `f7926ca` e passando (145 testes focados + CI da main), sem prova operacional além da indicada. Escopo original dos itens MPL não foi recuperado; a revalidação confere o que o título descreve.

| ID | Objeto recuperado | Status |
|---|---|---|
| MPL-001 | Deployment 502/503 | Revalidado 11/12 — smokes do deploy frontend (`/api/health` 200 JSON, refresh pelo proxy) aprovados; `docs/RUNBOOK_MPL_001_PROXY.md` |
| MPL-002 | Proteção administrativa main | **Concluído 11/12/2026** — proteção da `main` criada pelo dono e conferida pela API: 9 checks obrigatórios (quality, frontend, postgres-integration, container, shell-lint, secret-scan, codeql, dependency-lock-drift, visual-regression; GitHub Actions), vale para administradores, sem push forçado nem exclusão, sem exigência de aprovação (mantenedor único). Gratuito (repositório público) |
| MPL-003 | Rate limiting | Revalidado 11/12 — limite de login por IP com lockout (`auth/session_service.py:435`; `test_auth_sessions.py:106`, `test_auth_cookie_session.py:708,741`) |
| MPL-004 | Cache | Não revalidado — escopo original não recuperado. Existem cache de ciclo por fingerprint (`intelligence/cycle_service.py`) e `Cache-Control: no-store` em relatórios (`reports/router.py:112`) |
| MPL-005 | Refresh token e cookies | Revalidado 11/12 — refresh só por cookie HttpOnly (`auth/router.py:260-278`); produção responde 401 ao refresh sem cookie |
| MPL-006 | Sessões | Revalidado 11/12 — `sid` da família no access token (`core/jwt.py:84,150`) |
| MPL-007 | Argon2 | Revalidado 11/12 — Argon2 (`auth/password.py:9`) |
| MPL-008 | Saturação autenticação | Revalidado 11/12 — `BoundedSemaphore(4)` (`auth/password.py:20`); 503 retentável testado (`test_auth_cookie_session.py:1018`) |
| MPL-009 | Modularização | Revalidado 11/12 — `test_cloud_jobs_modules.py`, `contract-module-boundaries.test.ts` |
| MPL-010 | Cobertura de testes | Revalidado 11/12 — gate `scripts/check_risk_coverage.py` no CI (`ci.yml:87`), job `quality` verde |
| MPL-011 | Regressão visual | Revalidado 11/12 — workflow `visual-regression` verde nos PRs #354, #327, #356 |
| MPL-012 | Cold start | Revalidado 11/12 — aquecimento da API testado (`test_frontend_auth_contract.py:172`) |
| MPL-013 | Segurança dependências | Revalidado 11/12 — `npm audit` 0 (job frontend) e `pip-audit` sem vulnerabilidade conhecida |

| INT/DQ | Status |
|---|---|
| INT-001 | Auditoria histórica; 22 achados não recuperados integralmente |
| INT-002 | Parcial; #348 |
| INT-003 | Parcial; #349–352 |
| DQ-001 | Entrega incremental #349; revalidar |
| DQ-002 | Parcial; inventário de 10 entradas feito (AUDITORIA_INTELIGENCIA.md); não finitos fechados em fatura/ANEEL/BCB (#357) |
| DQ-003 | Parcial: cadastro administrativo por API com validação de unidade e consistência (#364); calibração só com evidência comprovada (o banco de produção não foi consultado para confirmar se há alguma). Tela de cadastro aguardando política visual (MPL-011) |
| DQ-004 | Concluído no código: relatórios novos gravam a linhagem (#359) e as exportações PDF/Excel/CSV a exibem (#363). Snapshots anteriores seguem sem linhagem por imutabilidade (decisão). Operacional pendente: deploy do backend |
| DQ-005 | Parcial avançado; varredura de todos os consumidores de energia diária feita, única exceção corrigida no #360. Sem SQL textual sobre energia diária em `src/`. Resta a calibração por capacidade histórica (DQ-003) |
| INT-014 | Parcial: backend `GET /energy/backtest/latest` (#361, ADR-103, `INT_014_V1`). Interface pronta em branch, bloqueada pela política de aprovação de mudança visual (MPL-011) |
