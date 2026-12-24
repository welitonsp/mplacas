# ADR-108 — Quanto a sujeira tira da produção e quando vale limpar

## Status

Aceito (2026-12-15). Item 5 da lista de melhorias pedida pelo dono em 15/12/2026 ("Aprovado
registra essas melhorias em check list e pode começar pelo 1").

## Contexto

Na região da usina de referência a seca vai de maio a setembro, e as placas acumulam poeira por
semanas. O dono quer saber quanto isso custa e se vale pagar uma limpeza.

O caminho óbvio, a tendência do aproveitamento do sol dentro de cada período seco, não funciona:
o modelo do sol no plano das placas (ADR do item 4) sobe ao longo da seca por efeito da estação,
e a tendência sai positiva ou nula mesmo com sujeira. O sinal que aparece nos dados reais é o
degrau depois de uma chuva forte que lava as placas. Nos dados com sol de satélite:

| Chuva | Dias secos antes | Aproveitamento depois ÷ antes |
|---|---|---|
| 05/04/2025 | 15 | +10,8% |
| 24/06/2025 | 57 | +12,2% |
| 19/09/2025 | 87 | +7,1% |
| 13/10/2025 | 19 | +8,4% |
| 12/06/2026 | 65 | +4,2% |
| 26/08/2026 | 75 | +1,2% |

A variação normal de uma semana para outra em períodos secos chega a cerca de 13% (p90), então
cada degrau sozinho é ruidoso. Só a média de vários degraus dá uma ordem de grandeza.

## Decisão

- Módulo novo `soiling/` com a conta pura em `estimate.py` (`MPLACAS_SOILING_RAIN_STEP_V1`):
  - lavagem: dia com chuva de 5 mm ou mais, ou limpeza registrada no diário de manutenção (a
    limpeza registrada vence a chuva no mesmo dia);
  - degrau medido só quando a lavagem vem depois de 14 dias secos ou mais: mediana do
    aproveitamento dos dias sem chuva (menos de 1 mm) nos 7 dias seguintes contra a dos 7 dias
    anteriores, com pelo menos 4 depois e 5 antes;
  - o ganho vira perda na base da produção limpa (ganho ÷ (100 + ganho));
  - taxa de sujeira por dia seco: reta pela origem (mínimos quadrados) da perda contra os dias de
    sujeira comparados (dias secos menos 8, pela largura das janelas); exige 3 degraus medidos;
  - perda de hoje = taxa × dias secos desde a última lavagem, limitada a 30%;
  - perda em kWh por dia sobre a mediana da produção dos últimos 7 dias; perda acumulada desde a
    última lavagem dia a dia;
  - valor de uma limpeza hoje: produção limpa × soma, nos 30 dias seguintes, da diferença entre a
    perda sem limpar e a perda recomeçando do zero. Mostrado como teto do que vale pagar, sem
    precisar saber o preço da limpeza;
  - reais = kWh × valor do kWh da economia do último relatório mensal.
- Dia sem chuva medida não conta como seco: fica fora das janelas, uma seca com algum dia sem
  chuva medida não entra na taxa, e se faltar chuva em algum dia desde a última lavagem a
  situação é "chuva desconhecida" em vez de uma perda inventada.
- Uma lavagem não é medida se num intervalo de 7 dias antes ou depois dela entrou ou saiu
  inversor ou mudou a potência DC de algum (`device_dc_capacity_changes`): o degrau seria da
  potência nova, não da sujeira.
- A perda acumulada desde a última lavagem usa a produção completa de cada dia, mesmo sem sol
  medido; se faltar a produção de algum dia, ela não é mostrada, para não parecer menor.
- Uma limpeza registrada hoje já conta como a última lavagem no `/sujeira` e na API, embora a
  produção e a chuva só usem os dias completos (até ontem).
- Situações: sem histórico suficiente, sujeira não detectada, chuva recente (até 14 dias secos:
  a chuva está lavando), chuva desconhecida, nenhuma lavagem achada, e estimado.
- `GET /soiling/status?plant_id=` (leitura da usina) devolve a situação, a última lavagem, os
  degraus medidos, a taxa, a perda e os valores.
- Telegram: comando `/sujeira`.
- Resumo diário das 6h07: uma linha de sujeira só aos 30, 60, 90, 120, 150 e 180 dias secos, para
  não repetir o aviso todo dia.
- Sem tabela nova e sem migração: lê `daily_climate_observations`, as leituras diárias e
  `maintenance_events`.

## Resultado nos dados reais (15/12/2026)

Taxa estimada de cerca de 0,09% por dia seco, perto de 3% por mês sem chuva. Em 20/08/2026, com
69 dias secos, a perda estimada era de 8,2% e uma limpeza valeria cerca de R$ 62 nos 30 dias
seguintes, a R$ 0,95 o kWh. Hoje a chuva está lavando as placas (3 dias secos).

## Limitações

- A chuva vem do modelo (Open-Meteo), não de um pluviômetro na usina.
- Com seis degraus e ruído de até 13% por semana, a taxa é uma ordem de grandeza, não uma medida.
  O texto diz que é estimativa e explica como foi medida.
- A conta supõe sujeira acumulando em linha reta; poeira de obra ou de queimada perto da usina
  pode sujar bem mais rápido.
- Limpezas registradas no diário entram como lavagem, mas seu degrau só conta com 14 dias secos
  antes, como o da chuva.

## Atualização (2026-12-24): faixa em vez de valor único

Pedido do dono após a avaliação de 23/12/2026. Um valor único em reais parecia mais certo do que
é: com seis degraus, dois deles (05/04 e 13/10/2025) ficam longe da reta.

- `MPLACAS_SOILING_RAIN_STEP_V2`: a taxa central não muda. A faixa de 80% é a taxa mais ou menos
  t × erro padrão da reta pela origem (graus de liberdade = degraus − 1), sem ficar negativa. A
  perda, a perda acumulada e o valor da limpeza são refeitos com as duas pontas.
- Com os seis degraus da tabela acima: taxa de 0,092% por dia seco, faixa de 0,020% a 0,164%.
- `/sujeira` e o resumo diário mostram "entre X e Y" (ou "até Y", quando a ponta de baixo é zero),
  em reais inteiros. A decisão fica explícita: abaixo da ponta de baixo a limpeza vale a pena,
  acima da de cima não compensa pela produção, e no meio é dúvida.
- `GET /soiling/status` ganha `low`, `high` e `range_confidence_percent`; os campos centrais
  continuam iguais.
- A faixa cobre só o ruído dos degraus. Não cobre erro da chuva do modelo, sujeira que não cresce
  em linha reta nem a mudança da produção nos 30 dias seguintes.
