# Pendências e próxima ação (atualizado em 11/12/2026, main `9cf21cd`, em produção)

## Exigem ação ou decisão do dono

0. **Recuperar 30/11 e 10/12 (dados de produção).** Actions → backfill → Run workflow: data inicial e final `2026-11-30`, sem análise (`incluir_pipeline` desmarcado), confirmação `BACKFILL`. Repetir com `2026-12-10`. Depois do deploy da correção de recuperação automática, dias assim passam a ser recuperados sozinhos.
1. **INT-001.** Fornecer o relatório original dos 22 achados ou autorizar uma nova auditoria, identificada como nova.
2. **MPL-004.** Definir o que "cache" cobria.

## Técnicas, executáveis depois das decisões acima

3. DQ-003: tela de cadastro da potência AC comprovada em Minha usina.
4. DQ-002: publicar a correção do cadastro (parser das marcas e data de comissionamento) no próximo deploy do backend.
5. INT-002: tela de datas de operação. Reativações múltiplas auditadas e adiadas até o primeiro caso real; PR diário recalculado sempre sobre a DC gravada no dia; resta a taxonomia de perdas usar a AC com vigência (ver INT_002_ENERGY_INTEGRITY.md).
6. INT-014: não há método de previsão de injeção nem de consumo; criar um é decisão de produto, não backtesting.
7. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.

- Dias recuperados automaticamente (#372) recebem só a coleta; análise e alerta desses dias não são gerados (evita alertas atrasados).

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
