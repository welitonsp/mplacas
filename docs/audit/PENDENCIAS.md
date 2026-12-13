# Pendências e próxima ação (atualizado em 12/12/2026, main `5746e2e`, em produção)

## Exigem ação ou decisão do dono

- INT-AUD-2026-12 E-06: concluído. Correção em produção (#397, `a9d6003`) e histórico de 15/08/2024 a 11/12/2026 recalculado em 12/12/2026 pelo `climate-history` com `recalcular_analises`, sem alertas (autorizado pelo dono). Linha de base disponível de 22/08/2025 em diante, incluindo dezembro de 2026.

(O backfill de 30/11 a 10/12 rodou em 12/12: a usina NEPViewer recebeu os 11 dias; as falhas do run foram só da usina Growatt, apagada depois pelo ADR-101.)

## Técnicas, executáveis depois das decisões acima

- INT-AUD-2026-12: F-01, F-09, E-01 e E-02 em produção (`6250949`). F-02 (#382, `1ec41f0`), E-03 (#383, `771c75c`), E-04 (#385, `e469989`) e E-05 (#386, `06f3547`) em produção: todos os P1 tratados. P2 em produção (`f2ca143`): E-10 e F-03 (#388), F-04 e F-06 (#389), F-05, F-07 e F-08 (#391), E-08, E-09 e E-11 (#392), E-07 e E-12 (#393), F-10 (#394) e E-13 (#395). E-06 em produção (#397, `a9d6003`), com recálculo do histórico (acima).

3. DQ-003: tela de cadastro da potência AC comprovada em Minha usina.
4. DQ-002: publicar a correção do cadastro (parser das marcas e data de comissionamento) no próximo deploy do backend.
5. INT-002: tela de datas de operação. Reativações múltiplas auditadas e adiadas até o primeiro caso real; PR diário recalculado sempre sobre a DC gravada no dia; resta a taxonomia de perdas usar a AC com vigência (ver INT_002_ENERGY_INTEGRITY.md).
6. INT-014: previsão da próxima fatura (produção, injeção, consumo, saldo de créditos e valor estimado) na rota `GET /energy/forecast/latest` (ADR-104), em produção desde 12/12/2026 (`5746e2e`). O cartão "Próxima fatura" está no ar na aba Dinheiro desde 12/12/2026 (#404). A tabela que guarda uma previsão por usina e dia (etapa 6, migração `20261213_0059`) foi autorizada pelo dono em 12/12/2026; falta medir o acerto quando houver ciclos guardados e depois o horizonte de 12 meses. Antes da venda, trocar a fonte de clima por uma sem restrição comercial.
7. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.

- Dias recuperados automaticamente (#372) recebem só a coleta; análise e alerta desses dias não são gerados (evita alertas atrasados).

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
