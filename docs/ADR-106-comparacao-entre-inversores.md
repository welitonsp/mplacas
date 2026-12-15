# ADR-106 — Comparação entre os inversores da mesma usina

## Status

Aceito (2026-12-15). Pedido do dono em 15/12/2026 ("Aprovado registra essas melhorias em check
list e pode começar pelo 1"), item 1 da lista de melhorias: comparar os dois inversores entre si
e avisar quando a razão de produção entre eles mudar. Revoga, só nesse ponto, a Restrição 2 do
ADR-074 ("rendimento de um inversor só se compara com a mediana dele mesmo").

## Contexto

A usina de referência tem dois inversores com a mesma potência DC cadastrada (2,34 kWp). Até
26/09/2024 eles geravam o mesmo; desde 27/09/2024 um deles gera de 55% a 95% do outro. Cada
inversor comparado só com o próprio histórico não mostra isso: o fraco é "normal" para ele
mesmo há mais de um ano.

Os dados reais (16/08/2024 a 14/12/2026) mostram que a razão entre os dois depende do tempo:
desde 25/06/2025 o fraco faz ~55–60% do outro em dia claro e ~85–95% em dia nublado (parece
parar num teto de 10–12,5 kWh por dia). Uma regra ingênua, "semana contra mês anterior",
dispararia a cada semana ensolarada.

## Decisão

- Módulo novo `devices/comparison.py`, o único lugar com a conta. Puro
  (`assess_inverter_comparison`) mais a leitura do banco (`gather_inverter_comparison`).
- Produção de cada dia por kWp (DC vigente no dia, ADR-105), só leituras consolidadas e
  válidas. Se nenhum inversor tem DC, compara em kWh; se só alguns têm, não compara
  (`MISSING_DC_CAPACITY`).
- Referência: o inversor de maior produção média por kWp na janela. Os outros são comparados
  com ele.
- Janela recente de 7 dias; histórico dos 60 dias antes dela. Dias em que a referência fez
  menos de 0,5 kWh/kWp ficam fora.
- Para cada dia recente, o "normal" é a mediana da razão nos dias do histórico em que a
  referência produziu até 15% a mais ou a menos que no dia (sol parecido). Precisa de 3 dias
  parecidos por dia recente e de 5 dias recentes com "normal".
- Razão recente = soma do inversor / soma da referência; razão normal = média dos "normais"
  pesada pela referência. Ambas com uma casa decimal. Mudança = recente − normal: −12 pontos
  ou menos é piora (`WORSENED`), +12 ou mais é melhora (`IMPROVED`), o resto é `STABLE`.
- `GET /devices/daily-status` ganha o bloco `inverter_comparison`, sempre presente, com
  `unavailable_reason` quando não dá para comparar (`SINGLE_DEVICE`, `MISSING_DC_CAPACITY`,
  `INSUFFICIENT_HISTORY`). O frontend só mostra.
- Resumo diário do Telegram: uma linha com a razão. Uma piora nova deixa a mensagem em atenção
  e sugere olhar o inversor ou falar com a instaladora. Se a comparação de uma semana antes já
  mostrava a mesma piora, a linha só informa, para o aviso não se repetir por dois meses.

## Calibração

Rodado dia a dia nos dados reais: com limite de 12 pontos, a regra pega a queda de 27/09/2024
três dias depois (74% contra 102%) e a melhora de 25/06/2025 (73% contra 40–49%), e não dá
nenhum aviso de julho/2025 a dezembro/2026. Com 10 pontos houve um aviso falso
(06/10/2026). Em 14/12/2026: 66% nos últimos 7 dias, 68% em dias de sol parecido.

## Consequências

- O alerta de produção (`alerts/production_alert.py`) não muda: continua avaliando cada
  inversor contra a própria mediana.
- Lista de inversores continua na ordem do número de série; a comparação não vira ranking.
- Limite conhecido: a razão "normal" aprende com os últimos 60 dias. Uma piora que dure mais
  que isso vira o novo normal e o resumo para de destacá-la.
