# Pendências e próxima ação (atualizado em 24/12/2026, main `d682bab`, em produção)

## Exigem ação ou decisão do dono

- INT-AUD-2026-12 E-06: concluído. Correção em produção (#397, `a9d6003`) e histórico de 15/08/2024 a 11/12/2026 recalculado em 12/12/2026 pelo `climate-history` com `recalcular_analises`, sem alertas (autorizado pelo dono). Linha de base disponível de 22/08/2025 em diante, incluindo dezembro de 2026.

(O backfill de 30/11 a 10/12 rodou em 12/12: a usina NEPViewer recebeu os 11 dias; as falhas do run foram só da usina Growatt, apagada depois pelo ADR-101.)

## Técnicas, executáveis depois das decisões acima

- INT-AUD-2026-12: F-01, F-09, E-01 e E-02 em produção (`6250949`). F-02 (#382, `1ec41f0`), E-03 (#383, `771c75c`), E-04 (#385, `e469989`) e E-05 (#386, `06f3547`) em produção: todos os P1 tratados. P2 em produção (`f2ca143`): E-10 e F-03 (#388), F-04 e F-06 (#389), F-05, F-07 e F-08 (#391), E-08, E-09 e E-11 (#392), E-07 e E-12 (#393), F-10 (#394) e E-13 (#395). E-06 em produção (#397, `a9d6003`), com recálculo do histórico (acima).

3. DQ-003 (tela da potência AC comprovada, #371), DQ-002 (correção do cadastro) e INT-002 (tela de datas de operação, #375) estão em produção. INT-002: a taxonomia de perdas passou a usar a AC comprovada (DQ-003) vigente no dia quando ela cobre todos os inversores em operação; sem essa cobertura vale a AC cadastrada, como antes. Reativações múltiplas continuam adiadas até o primeiro caso real.
4. INT-014: previsão da próxima fatura (produção, injeção, consumo, saldo de créditos e valor estimado) na rota `GET /energy/forecast/latest` (ADR-104), em produção desde 12/12/2026 (`5746e2e`). O cartão "Próxima fatura" está no ar na aba Dinheiro desde 12/12/2026 (#404). A tabela que guarda uma previsão por usina e dia (etapa 6, migração `20261213_0059`) foi autorizada pelo dono em 12/12/2026. Horizonte de 12 meses (etapa 5) no campo `horizon` da mesma rota, pedido pelo dono em 14/12/2026, ainda sem tela: mostrar na aba Dinheiro precisa da aprovação visual dele. Falta medir o acerto quando houver ciclos guardados. Antes da venda, trocar a fonte de clima por uma sem restrição comercial.
5. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.
6. Ciclo diário no horário: concluído. O disparo das 06:07 pela Cloudflare roda todos os dias desde 15/12/2026.
7. Histórico da potência DC por inversor (ADR-105): concluído em 14/12/2026 (#414), com a migração `20261214_0060` aplicada em produção.
8. CVE-2026-137940 do pillow: exceção temporária no `pip-audit`, a rever até 31/01/2027 (`docs/SUPPLY_CHAIN_POLICY.md`).
9. Venda adiada pelo dono em 23/12/2026: uso só pessoal. A troca da fonte de clima do item 4 só volta se isso mudar.

- Dias recuperados automaticamente (#372) recebem só a coleta; análise e alerta desses dias não são gerados (evita alertas atrasados).

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
