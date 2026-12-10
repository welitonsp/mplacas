# MPL-009 — Modularização incremental

## Etapa 1: interface de jobs e logs públicos

- O ponto de entrada `python -m mplacas.cloud_jobs` permanece compatível.
- `jobs/cli.py` declara os 16 comandos e argumentos sem depender do banco.
- `jobs/public_log.py` concentra sanitização e formatação segura de erros.
- O bootstrap continua antes dos imports que inicializam o engine.
- Os handlers são resolvidos no ponto de entrada; os contratos de execução,
  códigos de saída, defaults de dry-run e nomes legados permanecem.
- Os testes existentes continuam obrigatórios; novos testes cobrem todos os
  comandos, o default seguro de purge e a proteção dos logs.

A extração inicial reduz `cloud_jobs.py` de 1421 para 1215 linhas.
Não conclui a separação de todos os handlers nem a modularização dos demais
arquivos extensos. Etapas futuras devem extrair domínios de execução com
testes de caracterização, sem alterar o comportamento nem ampliar custos.

## Etapa 2: implementação por domínio

Extração de rotinas operacionais para `jobs/providers.py`, `collection.py`,
`pipeline.py`, `maintenance.py`, `notifications.py`, `plants.py`,
`tariffs.py`, `climate.py` e primitivas em `common.py`.
A fachada mantém assinaturas e fornece dependências explicitamente, incluindo
fábrica de sessões, logging e callbacks; os módulos não importam a fachada.
O arquivo principal passa a 507 linhas. Sem alteração de regras,
transações, CLI, defaults destrutivos ou infraestrutura. Outros arquivos grandes
permanecem para etapas separadas de avaliação e refatoração.

## Etapa 3: alertas e contratos de fabricantes

- `production_alert_policy.py`: decisões e contratos puros, sem envio ou leitura SQL.
- `production_alert_render.py`: conteúdo HTML, severidade e fingerprint.
- `providers/schemas.py`: os nove contratos HTTP, com nomes e validadores preservados.
- Fachadas existentes continuam reexportando os mesmos objetos.
- Testes de compatibilidade e regras originais continuam obrigatórios.

`production_alert.py`: 768 → 380 linhas.
`providers/router.py`: 1262 → 1164 linhas.

## Etapa 4: credenciais de fabricantes e apresentação PDF

- Parser de credenciais e representação HTTP extraídos para `providers/connection_http.py`.
- Inspeção de fabricante extraída para `providers/inspection.py`, com cliente e logger injetados.
- PDF separado em formatação, estilos e componentes ReportLab; assembly continua em `pdf_renderer.py`.
- Preservados contratos, gates de fabricante, mensagens de erro e algoritmos de formatação.
- Router: 1164 → 1065 linhas; PDF: 1384 → 912 linhas.
- Testes de identidade de imports, gate de fabricantes e formatação; suíte golden permanece obrigatória.

## Etapa 5: módulos de produção do frontend

- Contratos do dashboard separados em modelos e parsers, com barrel compatível.
- Detalhes do dia selecionado extraídos de ProductionHistoryChart.
- Formulário de instalação e controles comuns extraídos de PlantSetupPage.
- Guarda de aritmética de domínio cobre os módulos extraídos.
- Inventário de tamanho: sem arquivos Python de produção acima de 50.000 bytes
  nem TS/TSX de produção acima de 30.000 bytes neste conjunto de mudanças.
  Arquivos de teste excluídos desse indicador. Esses limites são critérios
  operacionais adotados nesta refatoração, não prova isolada de qualidade.
- Encerramento depende de CI integral e revisão final dos contratos e testes.
