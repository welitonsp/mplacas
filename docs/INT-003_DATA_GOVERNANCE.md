# INT-003 — primeira entrega de governança

Base: INT-002, commit b12bcba. Deployment Render confirmado live; sondagem
independente de readiness não disponível na sessão de validação.

| Item | Incremento | Limite |
|---|---|---|
| DQ-001 | Contrato INT_003_V1 e códigos de falha | Ainda não exposto por API |
| DQ-002 | Validação antes de gravar energia diária e validar clima | Outras entradas precisam de inventário |
| DQ-003 | Não finitos, negativos e limite do armazenamento de energia | Não é limite físico por potência instalada |
| DQ-004 | Fonte anterior em nova versão e versionamento de mudança de fonte | Fonte legada permanece nula; sem backfill |
| DQ-005 | Matriz diária do roster esperado; ausente, inválido, duplicado e estados explícitos | Ainda não integrada a todos os motores |

A migration 0057 é aditiva, nullable e não atualiza registros históricos.
Nenhum snapshot ou cálculo existente é recalculado por este incremento.
A matriz é opt-in; não altera consumidores legados. Origem de leitura não
equivale a linhagem completa da transformação. Valores altos mas finitos
exigem regras calibradas por capacidade e vigência, não um teto arbitrário.

Homologação: CI, PostgreSQL upgrade/downgrade/upgrade, alembic check, testes
sintéticos e regressão de snapshots. Não executar 0057 em produção ou mesclar
antes da aprovação. Sem novas dependências ou serviços.
