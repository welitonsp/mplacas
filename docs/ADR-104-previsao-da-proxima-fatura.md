# ADR-104 — Previsão da próxima fatura (INT-014)

## Status

Aceito (2026-12-12). Pedido do dono: "Planejar a previsão", "Tem que ser gratuitos",
"Se for gratuito pode sim" e "Tome as decisões conforme as melhores práticas". Plano em
`docs/PLANO_INT_014_PREVISAO.md`. Versão do modelo: `INT_014_FORECAST_V3` (V1 até 23/12/2026, V2 em 24/12/2026).

## Contexto

O backtesting (ADR-103) marca injeção e consumo como `NO_FORECAST_METHOD`. Ninguém dizia
o que vem na próxima fatura nem como o saldo de créditos deve andar. As decisões do plano
ficaram assim: começar só pela próxima fatura (o horizonte de 12 meses vem depois, quando
houver medida de acerto); a tabela para guardar previsões é uma etapa separada, com
migração só aditiva; mostrar kWh e saldo como números principais e o valor em reais como
estimativa marcada, com a tarifa da última fatura.

## Decisão

Endpoint de leitura `GET /energy/forecast/latest?plant_id=…` (escopo `ReadPlant`,
`Cache-Control: no-store`), calculado na hora. Sem DDL, sem escrita, sem job novo.

### O ciclo previsto

- Começa no dia seguinte à última leitura do medidor (fim do ciclo da última fatura
  confirmada) e termina na véspera da leitura esperada: última leitura + mediana dos
  intervalos entre as últimas 7 leituras.
- Corrigido em 23/12/2026: `expected_reading_date` trazia o último dia do ciclo, um dia antes
  da leitura (a fatura fecha o ciclo na véspera). Só a data mudou; dias do ciclo e valores
  previstos são os mesmos, por isso a versão do modelo não mudou. Nas linhas guardadas antes
  do deploy desta correção a data está um dia adiantada; o fim do ciclo sai de `cycle_start` e
  `cycle_days`, que sempre estiveram certos.
- Uma fatura por mês: num refaturamento vale a que entrou por último (F-10).
- Exige 3 faturas confirmadas e rateio de 100 % confirmado na última fatura, sem outro valor
  nos últimos 3 ciclos. Com rateio ou autoconsumo remoto, parte da injeção vira crédito de
  outras unidades e o saldo desta não fecharia: `SHARE_NOT_CONFIRMED`, a mesma regra do
  ADR-089. Se a leitura esperada passou há mais de 15 dias, a previsão
  fica indisponível (`LATEST_BILL_MISSING`): a fatura nova não foi carregada e o ciclo seria
  o errado. Até lá, só avisa (`EXPECTED_READING_PASSED`).

### Produção (três cenários)

Dia a dia, nesta ordem de fonte:

1. dia passado com todos os aparelhos lendo (consolidado ou provisório): valor medido;
2. dia passado sem leitura completa: irradiação observada gravada no banco;
3. dia sem observação: previsão do tempo de 16 dias do Open-Meteo (inclui 7 dias para trás,
   para cobrir o atraso do arquivo histórico);
4. sem previsão: "normal" do período, P25/mediana/P75 da irradiação observada nos mesmos
   dias (±7) dos anos anteriores, com pelo menos 10 amostras;
5. sem normal: P25/mediana/P75 dos últimos 30 dias observados.

Irradiação vira kWh pelo rendimento da usina como no ADR-082: kWh por kWh/m² dos últimos
30 dias inteiramente consolidados (em até 90 dias), mínimo 5. Os cenários usam P25, mediana
e P75 do rendimento. Dia medido é igual nos três.

### Injeção, consumo e créditos

- Injeção = produção × fração enviada (Σ registro do medidor ÷ Σ produção dos últimos 3
  ciclos inteiramente medidos, até 1). Produção e injeção nunca se confundem.
- Consumo puxado da rede, em kWh/dia × dias do ciclo: provável = média das últimas 6 faturas,
  pesada pelos dias (as que houver, com o mínimo de 3 ciclos). Baixo e alto: a menor e a maior
  média diária dessas faturas. Ver "Mudança da regra de consumo" no fim.
- Créditos: disponível = saldo da última fatura + injeção; compensado = mín(consumo,
  disponível); saldo final = disponível − compensado; falta = consumo − compensado.
- Pessimista = pouca produção com consumo alto; otimista = o contrário.

### Valor em reais (estimativa marcada)

Mesmo modelo de fatura do ADR-078: falta × tarifa cheia com tributos da última fatura +
compensado × Fio B + iluminação pública. Sem bandeira, sem créditos não solares e sem
custo de disponibilidade (aviso `MINIMUM_BILLING_NOT_MODELED` fica para a tela). Se o ano
muda, o Fio B é ajustado pela parcela do art. 27 (`WIRE_B_SHARE_ADJUSTED`); depois de 2028
não há regra e o valor fica indisponível (`WIRE_B_TRANSITION_UNKNOWN`).

### Previsão do tempo (fonte gratuita)

- `api.open-meteo.com/v1/forecast`, só `shortwave_radiation_sum` (MJ/m² ÷ 3,6). Sem chave
  e sem cobrança; plano gratuito só para uso não comercial (termos conferidos em
  12/12/2026). Dados CC BY 4.0: a resposta traz `weather_attribution` para a tela citar o
  Open-Meteo.
- Host acrescentado ao padrão de `MPLACAS_EXTERNAL_HTTP_ALLOWED_HOSTS` e conferido em tempo
  de execução, como o BCB (ADR-079): fora da lista, a previsão usa só o normal do período e
  registra `weather_forecast_egress_blocked` uma vez.
- Uma tentativa, 8 s de limite, cache em memória de 3 h por usina e dia. Falha do provedor
  não derruba a rota: aviso `WEATHER_FORECAST_UNAVAILABLE`.

## Consequências

- Antes da venda a clientes, a fonte de clima inteira (arquivo e previsão) precisa ser
  revista para uma fonte sem restrição comercial.
- O acerto só pode ser medido depois que as previsões forem guardadas (etapa 6 do plano,
  PR separado com migração aditiva).
- `cycle_service.load_window_readings` foi extraído de `load_cycle_inputs` sem mudar o que
  ele lê; a impressão dos insumos do ciclo continua igual.

## Adendo de 12/12/2026: previsões guardadas (etapa 6)

- Tabela nova `next_bill_forecast_snapshots` (migração `20261213_0059`, só acrescenta), uma
  linha por usina e dia, com o resumo do cenário provável (produção, créditos ao fim do ciclo,
  conta estimada) e a resposta inteira da rota em `payload`. RLS forçado com a política por
  usina, como `meter_readings`. Autorizada pelo dono em 12/12/2026 ("Sim, pode criar").
- Linhas nunca reescritas: a primeira gravação do dia vale (`ON CONFLICT DO NOTHING`).
  Previsão indisponível também é guardada, com os motivos, para mostrar desde quando a
  usina tem previsão.
- O job `daily-pipeline` grava a previsão de hoje para cada usina, em sessão própria, depois
  da análise de ontem. Só a rodada agendada grava: um reprocessamento com `--target-date`
  não grava, porque usaria os dados de hoje sob a data de outro dia. Falha neste passo vai
  para o log (`cloud_job_next_bill_forecast_failed`) e não derruba o job.
- Sem workflow nem horário novos. A exclusão de usinas descontinuadas (ADR-101) apaga também
  as previsões guardadas da usina.
- Ainda não há leitura dessas linhas: comparar o previsto com a fatura que chegar fica para
  o backtesting (ADR-103), depois que houver ciclos completos guardados.

## Adendo de 14/12/2026: horizonte de 12 meses (etapa 5)

Pedido do dono em 14/12/2026 ("Todos os 02", respondendo se fazia a previsão de 12 meses e o
histórico da potência). Antes, o plano deixava esta etapa para depois de medir o acerto; o dono
pediu agora. Versão na época: `INT_014_HORIZON_V1` (hoje V2); a próxima fatura continuou `INT_014_FORECAST_V1` e
sai igual.

- Mesma rota, campo novo `horizon` (só acrescenta; o cartão atual ignora). Sem DDL, sem escrita
  nova, sem fonte nova: a linha guardada por dia (etapa 6) passa a levar o horizonte no `payload`.
- 12 ciclos: o primeiro é a própria próxima fatura; os outros 11 seguem com a mesma duração
  (última leitura + mediana dos intervalos) e mês de referência seguido.
- Produção: sem previsão do tempo. Cada dia usa o normal do período (P25/mediana/P75 da
  irradiação dos mesmos dias ±7 nos anos anteriores, mínimo 10 amostras) × P25/mediana/P75 do
  rendimento. Dia sem normal deixa o horizonte indisponível (`CLIMATOLOGY_INSUFFICIENT`), em vez
  de usar os últimos 30 dias, que seriam de outra estação.
- Fração enviada: a do mesmo mês do ano anterior, se aquele ciclo foi inteiramente medido
  (`SAME_MONTH_LAST_YEAR`); senão, a dos últimos 3 ciclos medidos (`RECENT_CYCLES`, aviso
  `EXPORT_FRACTION_NOT_SEASONAL`). Para isso o serviço analisa os 12 últimos ciclos; a próxima
  fatura continua vendo a produção medida só dos 6 mais recentes.
- Consumo da rede: a mesma regra da próxima fatura, igual nos 12 ciclos (V2).
- Créditos: o saldo final de cada cenário vira o saldo inicial do ciclo seguinte. Totais por
  cenário: produção, injeção, consumo, falta, conta somada, saldo final, menor saldo (e mês) e o
  primeiro mês em que falta crédito.
- Reais: tarifa da última fatura sem reajuste; Fio B ajustado pela parcela do ano de cada
  leitura; depois de 2028 o ciclo fica sem valor e o total também (`BILL_ESTIMATE_INCOMPLETE`).
  Consumo provável abaixo de 100 kWh num ciclo dá `MINIMUM_BILLING_MAY_APPLY` (mesmo limite do
  ADR-089).
- Premissas fixas na resposta (`assumptions`): normal do período sem previsão do tempo, tarifa
  sem reajuste, sem perda das placas com o tempo, sem vencimento de créditos (60 meses), sem
  custo de disponibilidade.
- Tela: nenhuma nesta etapa. Mostrar os 12 meses na aba Dinheiro é mudança visual e precisa da
  aprovação do dono e do rótulo `visual-change-approved`.
- Custo: o serviço lê o dobro de ciclos (12 em vez de 6) por chamada; a conta do horizonte é só
  CPU, fora do laço de eventos.

## Mudança da regra de consumo (23/12/2026, V2)

A fatura de dez/2026 foi prevista em R$ 91,76 e veio em R$ 64,13. A produção bateu; o consumo da
rede foi previsto em 319 kWh e veio 187. Só trocar esse número leva a previsão a R$ 63,96. A regra
V1 multiplicava dez/2025 por uma tendência de +10,5 %, criada por dois ciclos fora do normal
(set/2025, 99 kWh; out/2026, 338 kWh).

As regras refeitas nas faturas da usina de referência, cada uma só com o que se sabia na época:

| Regra | Próxima fatura: erro médio, 12 últimas | 12 meses: erro por ciclo |
|---|---|---|
| V1: ano anterior × tendência | 79 kWh (46 acima, em média) | 133 kWh |
| Mesmo mês do ano anterior | 73 kWh | 76 kWh |
| Média das 12 últimas | 38 kWh | 44 kWh |
| **V2: média das 6 últimas** | **40 kWh** | **40 kWh** |

- A faixa entre a menor e a maior das 6 conteve o consumo real em 9 das 12 últimas faturas.
- Limites: uma só usina, amostra pequena e regra escolhida sobre os mesmos dados. O consumo varia
  muito de um mês para outro e não mostrou repetição anual que ajude a prever. Rever se passar a
  mostrar.
- `SEASONAL_WITH_TREND`, `SEASONAL` e o aviso `CONSUMPTION_NOT_SEASONAL` deixam de existir; as
  linhas já guardadas continuam com a versão V1 e não são refeitas.

## Atualização (2026-12-24): próxima leitura impressa na fatura

A fatura traz a data da próxima leitura. O leitor passa a guardá-la em
`utility_bills.next_reading_date` (migração `20261224_0064`, coluna opcional, sem backfill) e a
próxima fatura usa essa data no lugar da mediana dos intervalos (`INT_014_FORECAST_V3`).

- Sem data impressa vale a mediana, como antes. Fatura já confirmada recebe a data ao reenviar o
  mesmo PDF (`billing/completion.py`); nada do que já foi conferido muda.
- Data a menos de 15 ou a mais de 60 dias da leitura atual é tratada como mal lida: fica vazia e
  a fatura não é recusada.
- Os 11 ciclos seguintes do horizonte continuam pela mediana: a data impressa vale só para a
  próxima leitura.
- Conferido na fatura real de dez/2026: próxima leitura em 18/01/2027.
- Ordem em produção: primeiro a migração, depois o deploy da API.
