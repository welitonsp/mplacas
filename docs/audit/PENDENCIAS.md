# Pendências e próxima ação (atualizado em 12/12/2026, main `06f3547`, em produção)

## Exigem ação ou decisão do dono

_Nenhuma no momento._ (O backfill de 30/11 a 10/12 rodou em 12/12: a usina NEPViewer recebeu os 11 dias; as falhas do run foram só da usina Growatt, apagada depois pelo ADR-101.)

## Técnicas, executáveis depois das decisões acima

- INT-AUD-2026-12: F-01, F-09, E-01 e E-02 em produção (`6250949`). F-02 (#382, `1ec41f0`), E-03 (#383, `771c75c`), E-04 (#385, `e469989`) e E-05 (#386, `06f3547`) em produção: todos os P1 tratados. P2 em andamento: E-10 e F-03 (#388, `78e5d91`), F-04 e F-06 (#389, `ac05bce`), F-05, F-07 e F-08 (#391, `ece7134`), E-08, E-09 e E-11 (#392, `df2a7f6`), E-07 e E-12 (#393, `8e37395`) e F-10 (#394, `b74fe49`) em `main`; E-13 corrigido no código; todos aguardam deploy do backend; resta E-06 (ver `INT_AUD_2026_12.md`).

3. DQ-003: tela de cadastro da potência AC comprovada em Minha usina.
4. DQ-002: publicar a correção do cadastro (parser das marcas e data de comissionamento) no próximo deploy do backend.
5. INT-002: tela de datas de operação. Reativações múltiplas auditadas e adiadas até o primeiro caso real; PR diário recalculado sempre sobre a DC gravada no dia; resta a taxonomia de perdas usar a AC com vigência (ver INT_002_ENERGY_INTEGRITY.md).
6. INT-014: não há método de previsão de injeção nem de consumo; criar um é decisão de produto, não backtesting.
7. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.

- Dias recuperados automaticamente (#372) recebem só a coleta; análise e alerta desses dias não são gerados (evita alertas atrasados).

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
