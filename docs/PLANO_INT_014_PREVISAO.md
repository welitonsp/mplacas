# Plano — Previsão de injeção, consumo e saldo de créditos (INT-014)

Status: **etapas 1 a 6 implementadas** (ADR-104; etapa 5 em 14/12/2026). O dono pediu "Tome as
decisões conforme as melhores práticas": as decisões abaixo foram tomadas assim. O cartão "Próxima
fatura" (etapa 4) está no ar na aba Dinheiro desde 12/12/2026, aprovado pelo dono. A etapa 6
(tabela `next_bill_forecast_snapshots`) foi autorizada pelo dono em 12/12/2026 ("Sim, pode
criar"). A etapa 5 (horizonte de 12 meses) foi pedida pelo dono em 14/12/2026 ("Todos os 02")
e está no campo `horizon` da mesma rota, ainda sem tela.

## O que falta hoje

- O backtesting (ADR-103) mede o erro da produção estimada e da economia, mas marca injeção e
  consumo como `NO_FORECAST_METHOD`: o MPlacas não tem método que preveja nenhum dos dois.
- O "vale a pena ampliar" (ADR-089) olha os 12 ciclos **passados**. Ninguém diz o que vem na
  próxima fatura nem como o saldo de créditos deve andar nos próximos meses. O saldo da usina
  de referência zerou em out/2026 (ADR-089), então a pergunta prática passou a ser "quanto vou
  pagar de energia da rede".

## O que a previsão mostraria

1. **Próxima fatura (ciclo em andamento).** Até a próxima leitura do medidor:
   - produção do ciclo: o que o inversor já mediu + estimativa dos dias que faltam;
   - energia enviada à rede (injeção do medidor);
   - consumo puxado da rede;
   - saldo de créditos estimado ao fim do ciclo e, se o saldo não cobrir, os kWh e o valor
     aproximado a pagar (tarifa cheia com impostos da última fatura, sem reajuste).
   Sempre com uma faixa (pessimista, provável, otimista), nunca um número só.
2. **Próximos 12 meses, mês a mês.** As mesmas quatro grandezas por ciclo, o saldo acumulado
   e o mês em que ele zera ou volta a crescer. Horizonte sazonal, sem previsão do tempo.

O consumo total da casa (rede + autoconsumo) aparece só como derivado: o MPlacas não tem
medidor de consumo diário, então o que se prevê de fato é o **consumo da rede** de cada ciclo,
que é o que pesa na conta.

## De onde vêm os dados

| Grandeza | Fonte | Como |
|---|---|---|
| Produção dos dias já passados do ciclo | NEPViewer (diário) | Medida; dias sem leitura pelo estimador do ADR-082 |
| Produção dos próximos 16 dias | Previsão do tempo Open-Meteo (gratuita, sem chave) × rendimento da usina | Mesma conta do ADR-082 (kWh por kWh/m², mediana dos dias consolidados anteriores), com a irradiação **prevista** |
| Produção além de 16 dias | Histórico de irradiação Open-Meteo do mesmo período (desde ago/2024) × rendimento | Climatologia: mediana e quantis dos anos anteriores; a linha de base sazonal (ADR-060) confere o rendimento |
| Injeção na rede | Faturas Equatorial (registro do medidor, ADR-078) | Fração enviada = injeção ÷ produção, por mês do ano quando houver dois anos, senão média dos 3 últimos ciclos |
| Consumo da rede | Faturas Equatorial (`imported_kwh`) | Mesmo mês do ano anterior ajustado pela tendência dos últimos 3 ciclos; faixa pela dispersão histórica |
| Saldo de créditos | Última fatura (`credit_balance_kwh`, créditos a vencer) | Saldo + injeção − consumo da rede, ciclo a ciclo; mínimo faturável como aviso (ADR-089) |
| Valor em R$ | Tarifa da última fatura (ADR-080, ADR-087) | Sem reajuste e sem bandeira, como premissa declarada |

## Só fontes gratuitas (resposta do dono, 12/12/2026: "Tem que ser gratuitos")

Todas as fontes acima são gratuitas e já estão no MPlacas, exceto a previsão de 16 dias, que
usa outro endereço do Open-Meteo (`api.open-meteo.com`) a liberar na lista de saída do backend.

Termos do Open-Meteo conferidos em 12/12/2026 (open-meteo.com/en/terms e /en/pricing):

- Sem chave e sem cadastro; não há como gerar cobrança. Quem passa dos limites é bloqueado,
  não cobrado.
- Limites: 600 chamadas por minuto, 5.000 por hora, 10.000 por dia e 300.000 por mês. A
  previsão precisa de uma chamada por usina por dia, muito abaixo disso.
- Dados sob licença CC-BY 4.0: a tela precisa citar o Open-Meteo como fonte.
- **O plano gratuito é só para uso não comercial.** Os termos tratam como comercial um site ou
  app com assinatura ou anúncio. Para a usina do próprio dono, sem venda, está dentro. Quando o
  MPlacas for vendido a clientes, o uso deixa de caber no plano gratuito, e isso vale também
  para a coleta de clima que já existe hoje (`archive-api.open-meteo.com`, ADR-020), não só
  para a previsão.

Consequência para o plano: a previsão de 16 dias entra só enquanto o uso for não comercial.
Sem ela, a "próxima fatura" usa a média histórica do mesmo período e continua funcionando; a
faixa só fica um pouco mais larga. Antes da venda, a fonte de clima inteira precisa ser revista
para uma fonte pública sem restrição comercial (ponto aberto, fora deste plano).

## Etapas de entrega, em ordem

1. **Motor puro da próxima fatura** (`intelligence/forecast.py`): função sem banco que recebe
   produção medida, irradiação prevista, histórico das faturas e devolve as quatro grandezas
   com faixa e motivos de indisponibilidade (menos de 3 faturas, ciclo sem medidor, etc.).
   Testes com dados sintéticos, sem dados reais. ADR novo.
2. **Previsão do tempo de 16 dias**: adaptador Open-Meteo forecast ao lado do de arquivo
   (ADR-020), com a mesma resiliência; liberar o endereço na lista de saída.
   *Depende da decisão 2.*
3. **Rota de leitura** `GET /energy/forecast/latest` (escopo `ReadPlant`, sem escrita),
   calculada na hora a partir do que já está no banco. Sem DDL.
4. **Tela**: card "Próxima fatura" e gráfico dos 12 meses na aba Dinheiro, com as premissas
   à vista e o texto "estimativa". Mudança visual: precisa das capturas e do rótulo
   `visual-change-approved`, que só o dono aplica.
5. **Horizonte de 12 meses** no mesmo motor e na mesma rota (climatologia + consumo sazonal).
6. **Guardar as previsões** em tabela própria, uma vez por dia, para o backtesting (ADR-103)
   passar a medir o erro de injeção e consumo em vez de "indisponível". Exige tabela nova
   (DDL) e um passo no job diário. *Depende da decisão 3.*

As etapas 1 a 4 entregam a "próxima fatura" sem mexer no banco. As etapas 5 e 6 podem vir
depois, separadas.

## Riscos e limites declarados

- Com poucas faturas, o consumo sazonal sai pouco confiável: a faixa fica larga e o motor diz
  isso em vez de esconder.
- Consumo muda por motivo que o sistema não vê (aparelho novo, gente a mais em casa, férias).
  A previsão parte do histórico e avisa que não sabe disso.
- A data da próxima leitura do medidor é estimada pelo ritmo dos ciclos anteriores; leitura
  adiantada ou atrasada muda o ciclo.
- Sem a etapa 6, não há como medir o acerto da previsão depois, porque hoje o MPlacas não
  grava o que esperava na época (ADR-103).

## Decisões do dono

1. ~~Por onde começar~~ Decidida: só a próxima fatura primeiro (etapas 1 a 4). Os 12 meses
   vinham depois de medir o acerto; em 14/12/2026 o dono pediu já ("Todos os 02").
2. ~~Previsão do tempo~~ Respondida: só fontes gratuitas. A previsão de 16 dias do Open-Meteo
   entra enquanto o uso for não comercial (ver "Só fontes gratuitas"); antes da venda a clientes,
   a fonte de clima precisa ser revista.
3. ~~Guardar as previsões~~ Decidida: sim, em PR separado, com migração só aditiva (tabela
   nova, nada alterado ou apagado).
4. ~~Valor em reais~~ Decidida: kWh e saldo de créditos como números principais; o valor em
   reais aparece como estimativa marcada, com a tarifa da última fatura.
