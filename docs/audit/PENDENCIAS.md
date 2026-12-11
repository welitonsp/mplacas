# Pendências e próxima ação (atualizado em 11/12/2026, main `0f23eb4`)

## Exigem ação ou decisão do dono

1. **Deploy do backend.** Homologado (ver EVIDENCIAS.md). Render → `mplacas-api` → Manual Deploy → *Deploy latest commit* (`0f23eb4`). Depois: conferir `/ready`, `/health` e os logs; em seguida avançar os oito pins dos workflows de produção de `ed322d7` para o SHA publicado, em PR próprio, como no #350.
2. **Política de aprovação de mudança visual intencional (MPL-011).** A regressão visual é obrigatória e não tem bypass; toda tela nova reprova. Bloqueia a interface do INT-014 (#362, só as duas capturas da aba Técnica mudaram) e a tela de cadastro do DQ-003. Proposta: rótulo `visual-change-approved`, aplicado só pelo dono depois de ver as capturas do PR, faz o job publicar a evidência e passar; sem o rótulo, segue reprovando.
3. **INT-001.** Fornecer o relatório original dos 22 achados ou autorizar uma nova auditoria, identificada como nova.
4. **MPL-004.** Definir o que "cache" cobria.

## Técnicas, executáveis depois das decisões acima

5. DQ-003: tela de cadastro da potência AC comprovada em Minha usina (depende do item 2).
6. INT-014: merge da interface #362 (depende do item 2).
7. DQ-002: auditar o cadastro de usina e inversor (esquemas da API).
8. INT-002: reativações múltiplas, mudança histórica de potência, tela de datas de operação.
9. INT-014: não há método de previsão de injeção nem de consumo; criar um é decisão de produto, não backtesting.
10. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
