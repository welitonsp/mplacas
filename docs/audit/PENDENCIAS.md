# Pendências e próxima ação (atualizado em 11/12/2026, main `9cf21cd`, em produção)

## Exigem ação ou decisão do dono

1. **INT-001.** Fornecer o relatório original dos 22 achados ou autorizar uma nova auditoria, identificada como nova.
2. **MPL-004.** Definir o que "cache" cobria.

## Técnicas, executáveis depois das decisões acima

3. DQ-003: tela implementada; frontend publica no merge, endpoint já em produção (`9cf21cd`). Homologar em produção após o deploy do frontend.
4. DQ-002: publicar a correção do cadastro (parser das marcas e data de comissionamento) no próximo deploy do backend.
5. INT-002: reativações múltiplas, mudança histórica de potência, tela de datas de operação.
6. INT-014: não há método de previsão de injeção nem de consumo; criar um é decisão de produto, não backtesting.
7. Se um check obrigatório da proteção da main for renomeado ou removido, atualizar a regra junto.

Restrições permanentes: custo zero, preservar snapshots, sem dados reais, DDL, cron ou pins sem autorização específica; merge só com gates aprovados; não alterar orçamento arbitrariamente.
