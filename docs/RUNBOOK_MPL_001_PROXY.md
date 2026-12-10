# MPL-001 — Runbook de diagnóstico do proxy Pages

## Evidência

No run [46054180691](https://github.com/welitonsp/mplacas/actions/runs/46054180691) (27/11/2026), o upload completou, mas a URL exclusiva retornou HTTP 503 JSON. O status sozinho não distingue erro de configuração local de indisponibilidade do upstream. O segredo e o estado de produção não foram consultados nesta remediação.

## Antes de publicar

1. Pages > mplacas-frontend > Settings > Variables and Secrets > Production: confirmar a existência de MPLACAS_PROXY_SHARED_SECRET como **Secret**, nunca texto simples. Deve possuir no mínimo 32 bytes e corresponder ao valor em Render. Não copiar para logs, issues ou commits.
2. Confirmar a origem pública em frontend/wrangler.toml e a origem do frontend permitida no Render. Não alterar segredos unilateralmente; caso seja necessária rotação, coordenar os dois serviços.
3. O novo preflight consulta somente metadados via API Pages com o token já existente, antes do upload; não valida o valor ou a igualdade do segredo. Se a consulta for negada, verificar o escopo Pages do token no painel.
4. Após aprovação e merge autorizado, conferir o deploy e os smokes de /api/health (200 JSON) e /api/auth/refresh (401 com cookie inválido e Origin permitido). Um marcador X-Mplacas-Proxy-Error: configuration em um 503 indica falha fechada local; 503 sem marcador é inconclusivo e deve ser investigado/repetido dentro do limite do workflow.
5. Não configurar keep-alive, serviços pagos nem reduzir a proteção do proxy. Se a publicação não for homologada, avaliar rollback no painel e não marcar MPL-001 como concluído.

## Testes

`node --test frontend/scripts/check-pages-production.node-test.mjs` (fixtures, sem rede) e `npm test` dentro de frontend. O CI também executa o preflight offline. Não há deploy em branches de trabalho.
