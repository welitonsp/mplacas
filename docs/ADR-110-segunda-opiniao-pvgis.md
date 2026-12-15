# ADR-110 — Segunda opinião do PVGIS (esperado mensal)

## Status

Aceito (2026-12-15). Item 7 da lista de melhorias pedida pelo dono em 15/12/2026: segunda opinião
pelo PVGIS, com a produção esperada de cada mês pela localização e pelo relevo.

## Contexto

O esperado do dia no Mplacas vem do histórico da própria usina (aproveitamento do sol medido). Se a
usina perde rendimento devagar, ou já nasceu abaixo do que deveria, o histórico se acostuma e não
acusa nada. Falta uma referência de fora, que não aprende com a própria usina.

O PVGIS (Joint Research Centre da Comissão Europeia) calcula, de graça e sem chave, a produção média
de cada mês de um sistema fixo pela localização, inclinação, orientação, potência e sombra do
relevo, com o sol de uma série de anos medida por satélite. A API `PVcalc` aceita só GET, até 30
chamadas por segundo por IP, e responde 529 quando está sobrecarregada.

## Decisão

1. **Chamada.** `GET https://re.jrc.ec.europa.eu/api/v5_3/PVcalc` com `lat`, `lon`, `peakpower`
   (`plants.installed_power_kwp`), `angle` (`array_tilt_degrees`), `aspect`, `loss=14` (padrão do
   PVGIS), `usehorizon=1` e `outputformat=json`. A base de radiação fica a cargo do PVGIS (padrão
   pela localização); a resposta diz qual usou e os anos.
2. **Orientação.** O cadastro guarda azimute de bússola (0 = norte, 90 = leste, 180 = sul,
   270 = oeste). O PVGIS usa 0 = sul, 90 = oeste, −90 = leste, ±180 = norte: `aspect = azimute − 180`.
3. **Sem tabela nova.** O esperado só muda se o cadastro mudar, então fica em memória por uma
   semana, por configuração. Uma tentativa por pedido, 15 s de limite; se falhar, a resposta diz
   que o PVGIS não respondeu. O host entra na allowlist de saída (`re.jrc.ec.europa.eu`); fora
   dela, nada é chamado.
4. **Comparação.** Só meses fechados. Um mês entra com pelo menos 80% dos dias com todos os
   inversores medidos; o esperado do PVGIS é então proporcional aos dias medidos. O resumo soma os
   meses que entraram dentre os últimos 12 fechados: medido ÷ PVGIS. Faixas da frase: a partir de
   95% "dentro do esperado"; de 85% a 95% "um pouco abaixo"; abaixo de 85% "bem abaixo, vale mostrar
   à instaladora".
5. **Onde aparece.** Comando `/pvgis` no Telegram (ano médio, últimos 12 meses, mês a mês e o
   esperado do mês em andamento), uma linha no `/mes` ("Num ano médio, o PVGIS espera X kWh em
   dezembro") e `GET /pvgis/comparison` para o painel, sem cartão por enquanto (mudança visual
   depende do rótulo do dono).

## Consequências

- Um mês de muita nuvem fica abaixo do PVGIS sem defeito nenhum; a mensagem diz isso. O que pesa é
  ficar abaixo vários meses seguidos.
- As 14% de perdas são o padrão do PVGIS, não medidas desta usina. Sujeira, sombra de árvore ou
  construção próxima e cabos longos ficam fora do relevo e aparecem como "abaixo".
- Nada é gravado e nenhum job novo roda; o resumo das 6h07 não chama o PVGIS.
