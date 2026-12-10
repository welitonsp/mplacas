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
