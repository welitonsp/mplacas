# ADR-109 — Previsão de produção para hoje, amanhã e o mês

## Status

Aceito (2026-12-15). Item 6 da lista de melhorias pedida pelo dono em 15/12/2026: previsão de
amanhã no resumo das 6h07 e os comandos /hoje, /mes e /amanha no Telegram.

## Contexto

O dono quer saber, sem abrir o painel, quanto a usina deve gerar no dia e se o mês vai fechar bem.
As fontes têm de ser gratuitas. A previsão do tempo da Open-Meteo já é usada na previsão da
próxima fatura (INT-014) e cobre 16 dias com sol, nuvens e chuva por dia.

A usina não guarda produção ao longo do dia: `daily_energy` e a curva do dia só existem para dias
completos. O "até agora" de hoje só vem da NEPViewer, na hora.

## Decisão

1. **Conta do dia.** Produção prevista = sol previsto no plano horizontal (kWh/m²) × aproveitamento
   do sol da usina (kWh produzidos por kWh/m²), pela mediana dos dias completos dos últimos 30 dias
   (mínimo de 10). A faixa usa o 1º e o 9º decil desses aproveitamentos: mostra quanto a usina
   varia com o mesmo sol, não o erro da previsão do tempo. Sem modelo novo e sem tabela nova.
2. **Precisão.** Nos dados reais (jul/2025 a dez/2026), usando o sol medido no lugar do previsto,
   a conta erra 6,7% no dia típico (mediana), 9,1% em média, e a faixa acerta 77% dos dias. O erro
   da previsão do tempo soma por cima; as mensagens dizem isso em uma frase.
3. **Resumo das 6h07.** O resumo de ontem chega na manhã seguinte, então a linha é a previsão do
   dia em que ele chega ("Previsão para hoje"). Sem previsão do tempo, a linha some e o resumo sai
   como antes. O job recebe o buscador da previsão por injeção; os testes não acessam a rede.
4. **/amanha.** Previsão de amanhã com faixa, sol, nuvens e chuva.
5. **/hoje.** Energia de hoje e potência agora somadas nos inversores pela NEPViewer
   (`get_overview`), com limite de 12 s para a leitura toda, mais a previsão do dia inteiro. Se um
   inversor falhar, não mostra total parcial. Se a última leitura é de outro dia, diz que os
   inversores ainda não mandaram leitura hoje.
6. **/mes.** Total do mês até ontem em dias completos, média por dia, quanto deve fechar (previsão
   do tempo nos dias que ela cobre, média do mês nos outros e nos dias passados sem produção
   completa) e o mesmo mês do ano anterior quando todos os dias têm produção.
7. **Saída de rede.** A Open-Meteo só é chamada se o host estiver na allowlist de saída, uma
   tentativa, 10 s, com cache de 30 min por local e dia. Nada de login, número de série ou valor de
   produção vai para o log.

## Limitações

- O sol medido guardado é o arquivo da Open-Meteo e o previsto é o modelo de previsão dela; a
  diferença sistemática entre os dois não foi medida.
- O aproveitamento dos últimos 30 dias já carrega a sujeira atual; uma limpeza ou chuva forte muda
  o nível e a previsão leva alguns dias para acompanhar.
- O horário da última leitura da NEPViewer é mostrado como veio, sem conversão de fuso.
