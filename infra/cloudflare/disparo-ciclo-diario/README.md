# Disparo do ciclo diário (Cloudflare Worker)

A agenda do GitHub para o `operational-jobs.yml` (06:07 em Brasília) vem
começando entre 14h e 23h. Este Worker, no plano gratuito da Cloudflare, pede a
execução do ciclo às 06:07 todo dia. Plano aprovado pelo dono em 13/12/2026.

- A agenda do GitHub continua como reserva, mas só roda o ciclo depois das
  07:07 locais. Antes disso ela para no job `guard`, e o resumo sai sempre no
  horário do Worker (ajuste pedido pelo dono em 16/12/2026).
- O job `guard` do `operational-jobs.yml` deixa passar só a primeira rodada
  automática do dia que rodou o ciclo de fato; a segunda termina sem rodar.
- Rodadas manuais com `target_date` nunca são bloqueadas.
- O Worker não tem URL pública; só reage à agenda.
- Custo zero: uma execução por dia, muito abaixo do limite gratuito.

## Passos do dono (só ele vê a chave)

1. No GitHub: Settings > Developer settings > Personal access tokens >
   Fine-grained tokens > Generate new token.
   - Repository access: Only select repositories > `welitonsp/mplacas`.
   - Permissions > Repository permissions > Actions: Read and write.
   - Expiration: 1 ano. Nenhuma outra permissão.
2. Publicar o Worker: rodar o workflow `Deploy Cloudflare Worker (ciclo diário)`
   em Actions, ou, se o token da Cloudflare não tiver a permissão
   `Workers Scripts: Edit`, criar o Worker no painel da Cloudflare com o nome
   `mplacas-disparo-ciclo-diario`, colar `src/index.js` e adicionar o gatilho
   cron `7 9 * * *`.
3. No painel da Cloudflare: Workers & Pages > `mplacas-disparo-ciclo-diario` >
   Settings > Variables and Secrets > Add > tipo Secret, nome
   `GITHUB_DISPATCH_TOKEN`, valor = a chave do passo 1.

Para conferir: no dia seguinte, a aba Actions mostra uma rodada
"ciclo diário" do `operational-jobs` começando por volta de 06:07.

Quando a chave vencer, gerar outra igual e trocar o segredo no passo 3.
