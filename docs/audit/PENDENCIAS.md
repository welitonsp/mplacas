# Pendências e próxima ação (atualizado em 11/12/2026, main `f5d922b`)

## Exigem ação ou decisão do dono

1. **Deploy do backend — agora mais urgente.** Homologado (ver EVIDENCIAS.md; nenhuma migration nova desde então). O frontend publicado já mostra a seção do INT-014, que recebe erro enquanto o backend em produção for `ed322d7`. Render → `mplacas-api` → Manual Deploy → *Deploy latest commit* (`f5d922b`). Depois: conferir `/ready`, `/health` e os logs; em seguida avançar os oito pins dos workflows de produção de `ed322d7` para o SHA publicado, em PR próprio, como no #350.
2. **INT-001.** Fornecer o relatório original dos 22 achados ou autorizar uma nova auditoria, identificada como nova.
3. **MPL-004.** Definir o que "cache" cobria.

## Técnicas, executáveis depois das decisões acima

4. DQ-003: tela de cadastro da potência AC comprovada em Minha usina.
5. DQ-002: auditar o cadastro de usina e inversor (esquemas da API).
6. INT-002: reativações múltiplas, mudança histórica de potência, tela de datas de operação.
7. INT-014: não há método de previsão de injeção nem de consumo; criar um é decisão de produto, não backtesting.
8. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
