# ADR-103 — Validação retrospectiva das estimativas (backtesting, INT-014)

## Status

Aceito (2026-12-11). Autorizado pelo dono na continuidade da auditoria INT-001
(item INT-014, prioridade da fase 1). Versão do modelo: `INT_014_V1`.

## Contexto

A auditoria INT-001 pediu medir, nos ciclos encerrados, quanto as estimativas do
MPlacas erram contra o que aconteceu. Restrições do dono: não inventar previsões
que não foram registradas; não usar informação futura; chamar de **simulação
retrospectiva** qualquer previsão reconstruída; não confundir geração solar com
energia injetada; usar os filtros canônicos do INT-003 e a linhagem do DQ-004;
não alterar snapshots; não recalibrar o motor automaticamente.

Levantamento do código (main `4d3e100`):

- O MPlacas **não grava previsões**. Os relatórios mensais imutáveis guardam
  valores medidos e calculados do próprio ciclo.
- As tabelas fotovoltaicas (`daily_solar_model_results`, `daily_pv_performance_results`,
  `seasonal_pv_baseline_results`) são recalculadas por upsert (`updated_at`) e não
  preservam "o que se esperava na época".
- A "produção esperada" do painel (ADR-068) é uma régua de dia limpo
  (kWp × POA de céu claro P90 × PR mediano), não uma previsão da geração real.
- Existem dois métodos que **preveem** e podem ser repetidos no passado sem
  olhar o futuro: o estimador de produção do ADR-082 e a projeção de economia do
  painel do investidor (ADR-079).
- Existe um modelo de fatura (ADR-078, `modeled_bill_brl`) que recalcula a
  fatura com as medições do próprio ciclo.
- Não existe método que preveja energia injetada nem consumo.

## Decisão

Endpoint de leitura `GET /energy/backtest/latest?plant_id=…` (escopo `ReadPlant`,
`Cache-Control: no-store`), sem escrita. Cinco séries, sempre nesta ordem:

| Série | Natureza | Método | Real comparado |
|---|---|---|---|
| `production_kwh` | Simulação retrospectiva | Variante **causal** do ADR-082: irradiação observada do dia × mediana kWh/(kWh/m²) dos dias **anteriores** (até 30) totalmente consolidados; mínimo 5 dias | Produção medida pelo inversor (dias totalmente consolidados) |
| `injected_kwh` | Indisponível | — (`NO_FORECAST_METHOD`) | — |
| `consumption_kwh` | Indisponível | — (`NO_FORECAST_METHOD`) | — |
| `savings_brl` | Simulação retrospectiva | Média de partida da projeção do ADR-079, sobre os meses **estritamente anteriores** (12 meses até o mais recente deles) | Economia apurada no relatório imutável (última revisão) |
| `bill_amount_brl` | Conciliação de modelo (não é previsão) | ADR-078: fatura modelada com as medições do ciclo | Valor faturado |

### Regras de tempo (sem informação futura)

- Produção: a previsão do dia *d* só lê dias em `[d − 30, d)`. O próprio dia e os
  posteriores nunca entram. A irradiação usada é a **observada** no dia: a série
  valida o modelo de produção dado o clima, não uma previsão do tempo.
- Economia: a previsão do ciclo *t* só lê meses estritamente anteriores. Um mês
  com dois relatórios conta uma vez (vale o último, como no mapa por mês do
  painel) e nunca prevê a si mesmo.

### Diferenças deliberadas em relação aos métodos originais

- Produção (ADR-082): o estimador original só preenche dias **sem** leitura e
  tira o rendimento dos dias medidos em volta do ciclo, antes e depois. Aqui
  todo dia medido é previsto e o rendimento é causal (só dias anteriores),
  para não usar o futuro. O erro medido é o desse rendimento causal, que tende
  a ser pior que o da estimativa real. O piso pelo medidor (item 2 do ADR-082)
  não é repetido, porque depende da fatura do próprio ciclo.
- Economia (ADR-079): é repetida só a média de partida. Ficam de fora o
  acréscimo tarifário de um mês (<1%) e, nas usinas GD II, a normalização de
  cada mês à parcela do Fio B do ano de referência. O valor realizado vem da
  revisão mais recente de cada relatório, que pode ter sido recalculada depois
  do ciclo *t*: o histórico é o de hoje, não exatamente o que se sabia na época.
- O mês da ligação nunca conta (regra única do ADR-079).

### Qualidade e cobertura

- Medido só em dia totalmente consolidado pela matriz canônica (INT-002/INT-003):
  dia parcial, duplicado, inválido, UNAVAILABLE ou fora da vigência fica de fora,
  nunca é somado.
- Um ciclo entra nas estatísticas de produção quando ao menos 50% dos dias têm
  previsão e medição; abaixo disso aparece com `LOW_DAY_COVERAGE`.
- Cada período informa `evaluated_days`, `cycle_days`, `reference_count` e, para a
  economia, o `lineage_inputs_sha256` do relatório de onde veio o real (DQ-004).
- Natureza do real: `MEASURED` (inversor, fatura) ou `ESTIMATED` (economia).

### Métricas

Erro = previsto − real (positivo = superestima). Sobre os períodos incluídos:
MAE; RMSE; MAPE só com real ≠ 0 (os de real zero são contados e excluídos, nunca
divididos); WAPE = Σ|erro| ÷ Σ|real|; viés médio e viés % = Σerro ÷ Σ|real|.
Tendência: `INSUFFICIENT_DATA` com menos de 3 períodos válidos; `BALANCED` com
|viés %| < 2; senão `OVERESTIMATES` ou `UNDERESTIMATES`. Os dois limiares são
auxílio de leitura, não teste de significância estatística: com poucos ciclos, a
tendência é indicativa. O MAPE fica instável quando o real é muito pequeno (ciclo
quase todo sem leitura); por isso o WAPE vem ao lado e a cobertura de dias aparece
em cada período.

### Metodologia contrafactual da economia (ADR-078)

A economia apurada não é medida, é contrafactual:

- conta sem a usina = consumo total estimado × (tarifa com impostos + bandeira)
  + iluminação pública − créditos não energéticos;
- consumo total estimado = energia importada da rede + autoconsumo, e
  autoconsumo = produção − energia injetada (registro de exportação do medidor);
- economia = conta sem a usina − valor faturado.

Por isso a série de economia compara uma estimativa com outra estimativa do
mesmo motor, e o real é marcado `ESTIMATED`.

## Consequências

- O dono vê, por ciclo, quanto cada método errou e se tende a superestimar ou
  subestimar, sem nenhum número fabricado.
- Nada é recalibrado: o resultado é diagnóstico. Uma recalibração futura exige
  validação estatística independente e ADR próprio.
- Injeção e consumo continuam sem previsão. Criar um método para eles é decisão
  de produto, não backtesting.
- Custo: até 24 ciclos por requisição, uma janela de entradas por ciclo (duas
  consultas cada); o agrupamento por dia é linear nas leituras; o cálculo puro
  roda fora do event loop (`asyncio.to_thread`), então uma requisição longa não
  trava as outras usinas. Sem cache, tabela ou migration. Risco aceito: não há
  limite de frequência específico neste endpoint; uma conta autenticada que o
  chamasse em laço consumiria CPU do plano gratuito. Se isso aparecer nos logs,
  a mitigação é um cache curto por usina ou limite de frequência.
- Linhagem: a série de economia traz o digest DQ-004 do relatório de cada ciclo.
  Produção e fatura são recalculadas das entradas atuais e são rastreáveis pelo
  `bill_id`.
