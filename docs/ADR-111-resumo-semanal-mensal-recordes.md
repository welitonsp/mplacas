# ADR-111 — Resumo semanal e mensal com recordes no Telegram

## Status

Aceito (2026-12-15). Item 8 da lista de melhorias pedida pelo dono em 15/12/2026: resumo da semana
e do mês no Telegram, com recordes.

## Contexto

O resumo diário (ADR-068/109) diz como foi ontem. Não dá para ver nele se a semana ou o mês foram
bons, se a usina bateu um recorde, nem como o mês ficou contra o mesmo mês do ano anterior e contra
o esperado do PVGIS (ADR-110).

## Decisão

1. **Quando.** Junto com o resumo diário das 06:07, no mesmo job (`daily-digest`). O resumo diário
   trata o dia-alvo como ontem: quando ontem foi domingo, sai também o resumo da semana (segunda a
   domingo); quando ontem foi o último dia do mês, sai também o resumo do mês. Sem tabela nova e
   sem agendamento novo.
2. **Que dias contam.** Só dias com todos os inversores ativos medidos e consolidados
   (`load_complete_production`), os mesmos da segunda opinião do PVGIS. O texto diz quantos dias
   do período foram medidos quando falta algum.
3. **Comparações pela média por dia.** Semana contra a semana anterior; mês contra o mês anterior e
   contra o mesmo mês do ano anterior. A média por dia vale entre meses de tamanhos diferentes e
   períodos com algum dia sem leitura. A comparação só aparece quando os dois períodos têm pelo
   menos metade dos dias medidos; abaixo de 0,5 ponto de diferença, "igual".
4. **PVGIS no mensal.** O esperado do mês num ano médio (ADR-110), proporcional aos dias medidos.
   Se o PVGIS não responder, a linha some e o resumo sai igual.
5. **Recordes.** Maior produção num dia, melhor semana inteira (7 dias medidos) e melhor mês
   inteiro (todos os dias medidos), sobre todo o histórico até o fim do período. Período
   incompleto não disputa. Empate fica com o primeiro: igualar não é bater. Nada é recorde no
   primeiro período medido, porque não há o que bater.
6. **Sob pedido.** `/semana` mostra a última semana inteira (até o domingo passado) e `/recordes`
   mostra os três recordes.
7. **Falha isolada.** Se o resumo da semana ou do mês falhar, o diário (que já saiu) não é afetado.
   O log público do job leva só o tipo do erro, nunca números de produção.

## Consequências

- Segunda-feira chega uma mensagem a mais; dia 1, outra. Quando o dia 1 cai numa segunda, chegam as
  duas.
- Uma semana com um dia sem leitura não vira recorde de semana, mesmo que o total seja alto.
- O histórico é lido inteiro a cada resumo; com uma usina, são poucas centenas de linhas por
  inversor por ano.
