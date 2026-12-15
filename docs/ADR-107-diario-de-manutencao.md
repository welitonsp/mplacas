# ADR-107 — Diário de manutenção com antes e depois

## Status

Aceito (2026-12-15). Pedido do dono em 15/12/2026 ("Aprovado registra essas melhorias em check
list e pode começar pelo 1"), item 2 da lista de melhorias: registrar limpezas e visitas
técnicas e mostrar se a produção mudou depois delas.

## Contexto

O dono quer saber se uma limpeza ou uma visita valeu a pena. Comparar a produção em kWh antes e
depois engana: uma semana nublada depois da limpeza parece piora. O sistema já tem, por dia, a
produção consolidada de cada inversor e a irradiação do dia (Open-Meteo), então dá para comparar
o aproveitamento do sol (kWh produzidos ÷ kWh/m² de irradiação), que tira boa parte do efeito do
tempo.

Ainda assim o aproveitamento varia de semana para semana sem ninguém mexer na usina. Medido nos
dados reais da usina de referência (761 dias, 16/08/2024 a 14/12/2026), comparando a mediana dos
7 dias seguintes com a dos 14 anteriores em cada dia possível:

| Percentil da variação absoluta | Todo o período | Desde 07/2025 |
|---|---|---|
| p50 | 6,2% | 5,1% |
| p80 | 12,8% | 12,2% |
| p90 | 17,9% | 15,5% |
| p95 | 25,8% | 18,9% |

Na segunda metade de junho de 2025 a variação chega a +14% a +42%; coincide com a mudança do
inversor fraco por volta de 25/06/2025 (ADR-106).

## Decisão

- Tabela nova `maintenance_events` (migração 0061): usina, dia, tipo (`CLEANING`,
  `TECHNICIAN_VISIT`, `OTHER`), nota curta (até 280 caracteres), origem (`TELEGRAM`, `API`) e
  quando foi registrado. RLS por usina, como as demais tabelas de usina. Entra no expurgo de
  usinas descontinuadas.
- Conta pura em `maintenance/effect.py` (`assess_maintenance_effect`):
  - antes: até 14 dias anteriores ao evento; depois: até 7 dias seguintes. O dia do evento fica
    fora das duas janelas.
  - só contam dias em que todo inversor ativo no dia tem leitura consolidada e a irradiação é
    maior que zero (`maintenance/service.py`, `load_day_yields`).
  - mínimo de 7 dias antes e 5 depois; abaixo disso o resultado é "faltaram dias".
  - compara as medianas. Variação de 15% ou mais é "melhorou"/"piorou"; abaixo disso, "dentro
    do normal", e a mensagem diz que o tempo sozinho costuma mudar até 15%.
  - enquanto a semana depois não terminou, o resultado é "aguardando" com a data em que sai.
- O limite de 15% fica perto do p90 desde 07/2025: uma mudança dessa ordem raramente aparece
  sem causa. Não é teste estatístico; é um corte simples que o dono entende.
- Telegram: `/limpeza`, `/visita`, `/manutencao` registram (sem data vale hoje; aceita
  hoje/ontem/anteontem, dd/mm e dd/mm/aaaa; recusa data futura), `/manutencoes` lista as 5
  últimas com o resultado e `/desfazer` apaga o último registro. Só funciona quando a
  organização tem uma usina escolhida, como `/fatura`.
- Resumo diário: no dia em que a semana depois de uma manutenção termina, entra uma linha com o
  resultado.
- API: `GET /maintenance/events?plant_id=…` (leitura) devolve até 50 eventos com o resultado de
  cada um, para o painel.

## Consequências

- Registrar uma limpeza antiga (por exemplo, de junho de 2025) já mostra o efeito na hora, se
  houver leituras completas em volta.
- Chuva forte logo depois de uma limpeza continua podendo mascarar o efeito; a mensagem diz
  isso ao cair dentro do normal.
- A migração 0061 precisa rodar (workflow `migrate`) antes do deploy da API.
