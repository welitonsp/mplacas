# MPL-012 — Warmup limitado e cold start

O achado de 23/09/2026 descrevia autenticação com prazo de 15 s contra
30–60 s de cold start no Render gratuito. A versão atual já usa 60 s em
authFetch, 58 s no proxy e mensagem de inicialização após 6 s no LoginPage.
O GET /health disparado pelo login ainda não tinha prazo ou single-flight.

O MPL-012 limita o warmup a 60 s, compartilha a chamada simultânea por aba,
ignora falhas sem bloquear login, cancela o corpo que não será consumido e
libera o timer ao terminar. Não envia cookies no health check.
Não há polling, cron, retry automático, tráfego artificial ou serviço pago.
A visita ao login é o único gatilho mantido; não se amplia o tráfego da landing.
A autenticação continua independente, com seu próprio prazo e estado de erro.
Um cold start acima do orçamento ainda pode exigir tentativa manual.

Testes: chamadas concorrentes, cancelamento no prazo, nova tentativa humana,
falha de rede e coerência dos prazos cliente/proxy. Sem validação com dados reais.
