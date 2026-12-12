# Pendências e próxima ação (atualizado em 12/12/2026, main `a9d6003`, em produção)

## Exigem ação ou decisão do dono

- INT-AUD-2026-12 E-06: correção em produção (#397, `a9d6003`). O dono autorizou recalcular cerca de um ano de histórico (12/12/2025 a 11/12/2026) pelo workflow `climate-history` com `recalcular_analises`, sem alertas; regrava a linha de base e as perdas desses dias. Dias anteriores a 12/12/2025, se tiverem dados, ficam na versão antiga até nova decisão.

(O backfill de 30/11 a 10/12 rodou em 12/12: a usina NEPViewer recebeu os 11 dias; as falhas do run foram só da usina Growatt, apagada depois pelo ADR-101.)

## Técnicas, executáveis depois das decisões acima

- INT-AUD-2026-12: F-01, F-09, E-01 e E-02 em produção (`6250949`). F-02 (#382, `1ec41f0`), E-03 (#383, `771c75c`), E-04 (#385, `e469989`) e E-05 (#386, `06f3547`) em produção: todos os P1 tratados. P2 em produção (`f2ca143`): E-10 e F-03 (#388), F-04 e F-06 (#389), F-05, F-07 e F-08 (#391), E-08, E-09 e E-11 (#392), E-07 e E-12 (#393), F-10 (#394) e E-13 (#395). E-06 em produção (#397, `a9d6003`), com recálculo do histórico (acima).

3. DQ-003: tela de cadastro da potência AC comprovada em Minha usina.
4. DQ-002: publicar a correção do cadastro (parser das marcas e data de comissionamento) no próximo deploy do backend.
5. INT-002: tela de datas de operação. Reativações múltiplas auditadas e adiadas até o primeiro caso real; PR diário recalculado sempre sobre a DC gravada no dia; resta a taxonomia de perdas usar a AC com vigência (ver INT_002_ENERGY_INTEGRITY.md).
6. INT-014: não há método de previsão de injeção nem de consumo; criar um é decisão de produto, não backtesting.
7. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.

- Dias recuperados automaticamente (#372) recebem só a coleta; análise e alerta desses dias não são gerados (evita alertas atrasados).

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
