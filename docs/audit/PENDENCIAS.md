# Pendências e próxima ação

1. ~~Confirmar CI pós-merge #354/#327, deployment frontend e equivalência #331~~ — concluído em 11/12/2026 (ver EVIDENCIAS.md). Pendente apenas o próximo deploy manual do backend para levar cryptography 51.0.1/uvloop à produção.
2. ~~MPL-002~~ — concluído em 11/12/2026 (ver EVIDENCIAS.md). Se um check obrigatório for renomeado ou removido, atualizar a regra junto, senão todos os PRs travam.
3. Recuperar lista original dos 22 achados INT-001 ou realizar nova auditoria explicitamente identificada como nova.
4. Reconciliar INT-002 e INT-003: DQ-002 inventário feito em 11/12 (resta auditar cadastro de usina/inversor e SQL manual), DQ-004 linhagem gravada nos relatórios novos desde o #359 (decidir se as exportações devem exibi-la), DQ-005 varredura feita (#360), sem SQL textual sobre energia; resta calibração por capacidade (DQ-003); verificar DQ-001/003 e ciclo operacional.
5. INT-014: backend no #361 (ADR-103). Interface aguardando política de aprovação de mudança visual intencional (MPL-011 não tem bypass e o check é obrigatório na main). Injeção e consumo sem método de previsão: indisponíveis por decisão (não inventar).

Restrições: custo zero, preservar snapshots, sem dados reais, DDL, cron, pins ou deployment backend sem autorização específica. Merge somente com gates aprovados. Não alterar orçamento arbitrariamente.

6. MPL-004: escopo original não recuperado; definir o que "cache" cobria antes de declarar concluído.
7. ~~Registrar o merge SHA do #357~~ — feito.
