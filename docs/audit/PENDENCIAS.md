# Pendências e próxima ação

1. ~~Confirmar CI pós-merge #354/#327, deployment frontend e equivalência #331~~ — concluído em 11/12/2026 (ver EVIDENCIAS.md). Pendente apenas o próximo deploy manual do backend para levar cryptography 51.0.1/uvloop à produção.
2. Reconciliar MPL-002 proteção main sem contratar serviços.
3. Recuperar lista original dos 22 achados INT-001 ou realizar nova auditoria explicitamente identificada como nova.
4. Reconciliar INT-002 e INT-003: DQ-002 inventário transversal, DQ-004 linhagem integral, DQ-005 cobertura transversal; verificar DQ-001/003 e ciclo operacional.
5. Avaliar INT-014 backtesting após reconciliar prioridades.

Restrições: custo zero, preservar snapshots, sem dados reais, DDL, cron, pins ou deployment backend sem autorização específica. Merge somente com gates aprovados. Não alterar orçamento arbitrariamente.
